from __future__ import annotations

import argparse
import ipaddress
import json
import math
import queue
import re
import signal
import socket
import tempfile
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np

from .audio import TARGET_SAMPLE_RATE, write_pcm16_wav
from .bleed_gate import BleedGate
from .crosstalk import (
    SegmentEnergy,
    SegmentEnergyTracker,
    TranscriptDeduplicator,
    is_audio_bleed,
)
from .hallucinations import remove_hallucinations
from .voiceprint import VoiceprintFilter
from .table_mic import TABLE_COLOR, TABLE_NAME, TableMic
from .anchoring import StableLine
from .summary import shorten, shorten_live
from .engines import create_engine
from .paths import PROJECT_ROOT, load_json, project_path
from .raw_wasapi import RawWasapiCapture


WEB_ROOT = PROJECT_ROOT / "web" / "live"
DEFAULT_ENGINE = "whisper-small-q5"
DEFAULT_COLORS = (
    "#2563eb",  # blauw
    "#d97706",  # oranje
    "#7c3aed",  # paars
    "#059669",  # groen
    "#dc2626",  # rood
    "#0891b2",  # turquoise
    "#db2777",  # roze
    "#65a30d",  # limoen
)
# One DJI Mic 3 receiver gives at most 4 separate USB channels (Q mode).
MAX_CHANNELS = 8
SPEAKER_NAMES_FILE = "config/speakers.local.json"
TABLET_SETTINGS_FILE = "config/tablet.local.json"
APP_STARTED = str(time.time())


def rms_to_dbfs(rms: float) -> float:
    return 20.0 * math.log10(max(float(rms), 1e-7))


def resample_to_16k(samples: np.ndarray, source_rate: int) -> np.ndarray:
    """Resample mono float audio to 16 kHz with a small windowed-sinc filter."""
    source = np.asarray(samples, dtype=np.float32).reshape(-1)
    if source_rate == TARGET_SAMPLE_RATE:
        return source.copy()
    if source_rate <= 0:
        raise ValueError("Ongeldige samplefrequentie")

    ratio = TARGET_SAMPLE_RATE / source_rate
    cutoff = min(0.95 * ratio, 0.95)
    half = 31
    positions = np.arange(-half, half + 1, dtype=np.float64)
    kernel = cutoff * np.sinc(cutoff * positions) * np.hamming(positions.size)
    kernel /= kernel.sum()
    filtered = np.convolve(source, kernel.astype(np.float32), mode="same")

    target_length = max(1, round(source.size * ratio))
    source_positions = np.arange(source.size, dtype=np.float64)
    target_positions = np.linspace(0, max(0, source.size - 1), target_length)
    return np.interp(target_positions, source_positions, filtered).astype(np.float32)


def float_to_pcm16(samples: np.ndarray) -> bytes:
    clipped = np.clip(np.asarray(samples), -1.0, 0.9999695)
    return (clipped * 32768.0).astype("<i2").tobytes()


def dutch_cleanup(text: str) -> str:
    """Apply only conservative presentation fixes; keep the raw model text too."""
    replacements = {
        r"\byeah\b": "ja",
        r"\byep\b": "ja",
        r"\bokay\b": "oké",
    }
    cleaned = text.strip()
    # Whisper occasionally completes near-silence as a subtitle copyright line
    # learned from television training captions. Only discard the complete,
    # highly specific line so ordinary mentions of a broadcaster remain intact.
    if re.fullmatch(
        # Also without "(C)": "TV GELDERLAND 2021." on its own is the same artefact.
        r"\s*(?:(?:\(\s*c\s*\)|©)\s*(?:tv\s+)?|tv\s+)[\wÀ-ÿ .'-]{2,50}\s+(?:19|20)\d{2}\s*[.!]?\s*",
        cleaned,
        flags=re.IGNORECASE,
    ):
        return ""
    # Credits, "bedankt voor het kijken", sound labels and stuck loops.
    cleaned = remove_hallucinations(cleaned)
    if not cleaned:
        return ""
    for pattern, replacement in replacements.items():
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    if cleaned:
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


@dataclass
class CompletedUtterance:
    channel: int
    samples: np.ndarray
    duration_seconds: float
    completed_at: float
    energy: SegmentEnergy | None = None
    serial: int = 0

    @property
    def started_at(self) -> float:
        return self.completed_at - self.duration_seconds


class ChannelSegmenter:
    def __init__(
        self,
        channel: int,
        sample_rate: int,
        noise_margin_db: float = 12.0,
        minimum_voice_dbfs: float = -35.0,
        silence_ms: int = 600,
        calibration_ms: int = 3000,
        start_hold_ms: int = 120,
        hysteresis_db: float = 6.0,
        min_speech_ms: int = 250,
        pre_roll_ms: int = 500,
        max_seconds: float = 20.0,
    ) -> None:
        self.channel = channel
        self.sample_rate = sample_rate
        self.noise_margin_db = noise_margin_db
        self.minimum_voice_dbfs = minimum_voice_dbfs
        self.hysteresis_db = hysteresis_db
        self.calibration_frames_target = int(sample_rate * calibration_ms / 1000)
        self.start_hold_frames_target = int(sample_rate * start_hold_ms / 1000)
        self.silence_frames_target = int(sample_rate * silence_ms / 1000)
        self.min_speech_frames = int(sample_rate * min_speech_ms / 1000)
        self.pre_roll_frames_target = int(sample_rate * pre_roll_ms / 1000)
        self.max_frames = int(sample_rate * max_seconds)
        self.pre_roll: deque[np.ndarray] = deque()
        self.pre_roll_frames = 0
        self.active_blocks: list[np.ndarray] = []
        self.active_frames = 0
        self.voiced_frames = 0
        self.silent_frames = 0
        self.start_hold_frames = 0
        self.active = False
        self.calibrated = False
        self.calibration_frames = 0
        self.calibration_values: list[float] = []
        self.noise_floor_db = -70.0
        self.start_threshold_db = -55.0
        self.stop_threshold_db = -61.0
        # Lowest allowed start threshold. A table mic hears people from afar
        # and may go lower than a clip-on mic.
        self.floor_db = -55.0

    def configure(
        self,
        noise_margin_db: float,
        minimum_voice_dbfs: float,
        silence_ms: int,
    ) -> None:
        self.noise_margin_db = max(6.0, min(24.0, float(noise_margin_db)))
        self.minimum_voice_dbfs = max(
            self.floor_db, min(-20.0, float(minimum_voice_dbfs))
        )
        self.silence_frames_target = int(
            self.sample_rate * max(200, min(2000, int(silence_ms))) / 1000
        )
        self._update_thresholds()

    def _update_thresholds(self) -> None:
        adaptive_threshold = self.noise_floor_db + self.noise_margin_db
        self.start_threshold_db = max(
            self.floor_db,
            min(-20.0, max(adaptive_threshold, self.minimum_voice_dbfs)),
        )
        self.stop_threshold_db = self.start_threshold_db - self.hysteresis_db

    @property
    def calibration_progress(self) -> float:
        if self.calibrated:
            return 1.0
        return min(1.0, self.calibration_frames / self.calibration_frames_target)

    def reset_calibration(self) -> None:
        self._reset_active()
        self.pre_roll.clear()
        self.pre_roll_frames = 0
        self.calibrated = False
        self.calibration_frames = 0
        self.calibration_values = []
        self.noise_floor_db = -70.0
        self._update_thresholds()

    def _remember(self, block: np.ndarray) -> None:
        self.pre_roll.append(block.copy())
        self.pre_roll_frames += block.size
        while self.pre_roll and self.pre_roll_frames > self.pre_roll_frames_target:
            removed = self.pre_roll.popleft()
            self.pre_roll_frames -= removed.size

    def _reset_active(self) -> None:
        self.active_blocks = []
        self.active_frames = 0
        self.voiced_frames = 0
        self.silent_frames = 0
        self.start_hold_frames = 0
        self.active = False

    def process(self, block: np.ndarray, rms: float) -> CompletedUtterance | None:
        mono = np.asarray(block, dtype=np.float32).reshape(-1)
        dbfs = rms_to_dbfs(rms)
        self._remember(mono)

        if not self.calibrated:
            self.calibration_values.append(dbfs)
            self.calibration_frames += mono.size
            if self.calibration_frames >= self.calibration_frames_target:
                values = np.asarray(self.calibration_values, dtype=np.float64)
                self.noise_floor_db = float(
                    np.clip(np.percentile(values, 30), -90.0, -35.0)
                )
                self.calibrated = True
                self._update_thresholds()
            return None

        if not self.active:
            if dbfs < self.start_threshold_db - self.hysteresis_db:
                self.noise_floor_db = 0.995 * self.noise_floor_db + 0.005 * dbfs
                self._update_thresholds()
            if dbfs < self.start_threshold_db:
                self.start_hold_frames = 0
                return None
            self.start_hold_frames += mono.size
            if self.start_hold_frames < self.start_hold_frames_target:
                return None
            self.active = True
            self.active_blocks = [item.copy() for item in self.pre_roll]
            self.active_frames = sum(item.size for item in self.active_blocks)
            self.voiced_frames = self.start_hold_frames
            self.silent_frames = 0
            self.start_hold_frames = 0
            return None

        self.active_blocks.append(mono.copy())
        self.active_frames += mono.size
        if dbfs >= self.stop_threshold_db:
            self.voiced_frames += mono.size
            self.silent_frames = 0
        else:
            self.silent_frames += mono.size

        complete = (
            self.silent_frames >= self.silence_frames_target
            or self.active_frames >= self.max_frames
        )
        if not complete:
            return None

        if self.silent_frames < self.silence_frames_target:
            return self._split_long_segment()

        samples = np.concatenate(self.active_blocks) if self.active_blocks else mono
        voiced_enough = self.voiced_frames >= self.min_speech_frames
        duration = samples.size / self.sample_rate
        self._reset_active()
        self.pre_roll.clear()
        self.pre_roll_frames = 0
        if not voiced_enough:
            return None
        return CompletedUtterance(self.channel, samples, duration, time.time())

    def _split_long_segment(self) -> CompletedUtterance:
        """Someone talks on without a pause: cut at the quietest recent block."""
        window = max(1, int(2.0 * self.sample_rate))
        frames, cut = 0, len(self.active_blocks)
        quietest = None
        for index in range(len(self.active_blocks) - 1, 0, -1):
            frames += self.active_blocks[index].size
            if frames > window:
                break
            block = self.active_blocks[index]
            level = float(np.mean(np.square(block))) if block.size else 0.0
            if quietest is None or level < quietest:
                quietest, cut = level, index
        head = self.active_blocks[: cut + 1]
        tail = self.active_blocks[cut + 1 :]
        samples = np.concatenate(head)
        self.active_blocks = [block.copy() for block in tail]
        self.active_frames = sum(block.size for block in self.active_blocks)
        self.voiced_frames = self.active_frames
        self.silent_frames = 0
        return CompletedUtterance(
            self.channel, samples, samples.size / self.sample_rate, time.time()
        )


class DjiLiveService:
    def __init__(
        self,
        device: str | int | None,
        engine_name: str = DEFAULT_ENGINE,
        auto_start: bool = True,
        demo: dict[str, Any] | None = None,
        warm_model: bool = True,
        partial_engine_name: str | None = None,
        max_channels: int = MAX_CHANNELS,
        speaker_names: list[str] | None = None,
        receivers: int = 1,
        extra_mics: list[str] | None = None,
        table_mic: str | None = None,
    ) -> None:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError("sounddevice ontbreekt; installeer requirements.txt") from exc

        self.sd = sd
        self.capture_backend = "RAW WASAPI"
        self.requested_device = device
        self.engine_name = engine_name
        self.demo = demo
        # More than one device: e.g. two DJI receivers for 6-8 mics, or extra USB mics.
        self.receivers = max(1, min(4, int(receivers)))
        self.extra_mics = list(extra_mics or [])
        # Optional table microphone (always the last channel). None = no table.
        self.table_mic_spec = (table_mic or "").strip() or None
        self.table: TableMic | None = None
        self.table_mic_error: str | None = None
        # Speech threshold of the table mic (adjustable in Instellingen).
        self.table_min_dbfs = -65.0
        self.devices: list[dict[str, Any]] = []
        self.max_channels = max(1, min(MAX_CHANNELS, int(max_channels)))
        if demo is not None:
            self._init_demo_device(demo)
        else:
            self.device_index, self.device_info, self.host_api = self._find_device(device)
        self.sample_rate = int(round(float(self.device_info["default_samplerate"])))
        self.input_channels = min(MAX_CHANNELS, int(self.device_info["max_input_channels"]))
        self.channels = min(self.max_channels, self.input_channels)
        if self.input_channels < 2:
            raise RuntimeError(
                "De DJI-ontvanger biedt geen twee kanalen. Zet hem op Stereo en verbind via USB."
            )
        if demo is None:
            self.sd.check_input_settings(
                device=self.device_index,
                channels=self.input_channels,
                samplerate=self.sample_rate,
                dtype="float32",
            )

        self.lock = threading.RLock()
        self.audio_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=160)
        self.inference_queue: queue.Queue[CompletedUtterance] = queue.Queue(maxsize=32)
        self.stop_event = threading.Event()
        self.stream = None
        self.running = False
        self.model_status = "laden"
        self.model_error: str | None = None
        self.messages: list[dict[str, Any]] = []
        self.next_message_id = 1
        self.levels = [0.0 for _ in range(self.channels)]
        self.peaks = [0.0 for _ in range(self.channels)]
        self.input_levels = [0.0 for _ in range(self.input_channels)]
        self.input_peaks = [0.0 for _ in range(self.input_channels)]
        self.channel_active = [False for _ in range(self.channels)]
        self.noise_margin_db = 12.0
        self.minimum_voice_dbfs = -35.0
        self.silence_ms = 600
        self.correlation_ema: float | None = None
        self.correlation_samples = 0
        self.dropped_blocks = 0
        self.crosstalk_enabled = True
        self.crosstalk_margin_db = 6.0
        self.crosstalk_dropped_audio = 0
        self.crosstalk_dropped_text = 0
        self.energy_trackers: list[SegmentEnergyTracker] = []
        self.deduplicator = TranscriptDeduplicator()
        # Voice fingerprints: per mic, text only when the voice fits its owner.
        # Does nothing for a mic until someone enrolled on it.
        self.voiceprints = VoiceprintFilter(self.sample_rate)
        self.voice_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voiceprint")
        # Live words: grey text of the sentence that is still being spoken.
        self.live_words = True
        # Samenvattingsmodus: the tablet shows a shorter version of each sentence.
        self.summary_mode = load_tablet_settings().get("summary_mode", False) is True
        self.partial_min_seconds = 0.8
        self.partial_step_seconds = 0.7
        self.partial_engine = None
        # Locked live words per sentence: (channel index, segment serial) -> line.
        self.stable_lines: dict[tuple[int, int], StableLine] = {}
        self.partial_engine_name: str | None = None
        self.partials: dict[int, dict[str, Any]] = {}
        self.partial_frames: dict[int, int] = {}
        self.segment_serial: dict[int, int] = {}
        self.pending_serials: set[tuple[int, int]] = set()
        self.last_stream_status = ""
        self.audio_error: str | None = None
        self.demo_recorder = None
        self.demo_record_path: Path | None = None
        self.demo_record_started: float | None = None
        # Self-healing: the watchdog brings the microphone back by itself after
        # a USB hiccup, unless someone pressed Stop on purpose.
        self.want_running = bool(auto_start)
        self.last_block_at = time.monotonic()
        self.last_reconnect_try = 0.0
        self.audio_reconnects = 0
        self.audio_recovering = False
        # Per channel: last moment the signal was not digital silence. A DJI
        # transmitter that is off or out of range gives (near) zero samples.
        self.last_signal_at: list[float] = []
        if demo is not None:
            # The demo mixes channels in software, so one channel can never leak
            # into the other: the crosstalk filter would only throw away real
            # speech when the (louder) recordings overlap the PC mic.
            self.crosstalk_enabled = False
            if demo.get("mic"):
                # A webcam or desk mic is much quieter than a clip-on DJI mic.
                self.minimum_voice_dbfs = -55.0
        self.speakers: list[dict[str, str]] = []
        self.saved_names = load_speaker_names()
        if speaker_names:
            # Names given at start-up win over the saved ones, position by position.
            for index, name in enumerate(speaker_names[:MAX_CHANNELS]):
                if name.strip():
                    while len(self.saved_names) <= index:
                        self.saved_names.append("")
                    self.saved_names[index] = name.strip()[:40]
            save_speaker_names(self.saved_names)
        self._sync_speakers()
        self.segmenters = [
            ChannelSegmenter(
                channel=index,
                sample_rate=self.sample_rate,
                noise_margin_db=self.noise_margin_db,
                minimum_voice_dbfs=self.minimum_voice_dbfs,
                silence_ms=self.silence_ms,
            )
            for index in range(self.channels)
        ]

        config = load_json("config/models.json")
        if engine_name not in config["engines"]:
            raise ValueError(f"Onbekend model: {engine_name}")
        self.engine = self._create_engine(engine_name, config, warm_model)
        if partial_engine_name and partial_engine_name != engine_name:
            # A small, fast model only for the grey live words, on its own thread,
            # so live words never wait for a finished sentence (and vice versa).
            # The big model still writes the final black sentence.
            from .engines.whisper_server_engine import WhisperServerEngine

            self.partial_engine = WhisperServerEngine(
                partial_engine_name, config["engines"][partial_engine_name], beam_size=1
            )
            self.partial_engine_name = partial_engine_name
            self.partial_min_seconds = 0.5
            self.partial_step_seconds = 0.35
        self.model_status = "gereed"

        self.audio_thread = threading.Thread(
            target=self._audio_loop, name="dji-audio", daemon=True
        )
        self.inference_thread = threading.Thread(
            target=self._inference_loop, name="dji-inference", daemon=True
        )
        self.audio_thread.start()
        self.inference_thread.start()
        if self.partial_engine is not None:
            self.partial_thread = threading.Thread(
                target=self._partial_loop, name="dji-live-words", daemon=True
            )
            self.partial_thread.start()
        self.watchdog_thread = threading.Thread(
            target=self._watchdog_loop, name="dji-watchdog", daemon=True
        )
        self.watchdog_thread.start()
        if auto_start:
            try:
                self.start_capture()
            except Exception:
                # Receiver not plugged in yet: the watchdog keeps trying.
                pass

    def _sync_speakers(self) -> None:
        """One name and colour per processed channel; keeps names already set."""
        while len(self.speakers) < self.channels:
            index = len(self.speakers)
            saved = self.saved_names[index] if index < len(self.saved_names) else ""
            self.speakers.append(
                {
                    "name": saved or f"Spreker {index + 1}",
                    "color": DEFAULT_COLORS[index % len(DEFAULT_COLORS)],
                }
            )
        del self.speakers[self.channels:]
        table = getattr(self, "table", None)
        if table is not None and table.channel < len(self.speakers):
            self.speakers[table.channel] = {"name": TABLE_NAME, "color": TABLE_COLOR}

    def _init_demo_device(self, demo: dict[str, Any]) -> None:
        from .demo_capture import find_mic

        rate = 48_000
        channels = 2
        parts = []
        if demo.get("speakers") and not demo.get("mic"):
            channels = max(2, min(MAX_CHANNELS, int(demo["speakers"])))
        if demo.get("mic"):
            index, mic_name, rate = find_mic(demo.get("mic_device"))
            demo["mic_index"] = index
            demo["mic_name"] = mic_name
            parts.append(f"pc-microfoon '{mic_name}' als spreker 1")
        if demo.get("folder"):
            if demo.get("mic"):
                parts.append("opnamen als spreker 2")
            elif channels > 2:
                parts.append(f"gesprek met {channels} sprekers uit opnamen")
            else:
                parts.append("opnamen als spreker 1 en 2")
        self.capture_backend = "Demo"
        self.device_index = -1
        self.device_info = {
            "name": "Demo (" + ", ".join(parts) + ")",
            "default_samplerate": rate,
            "max_input_channels": channels,
        }
        self.host_api = "Demo"

    @staticmethod
    def _create_engine(engine_name: str, config: dict[str, Any], warm_model: bool):
        """Keep whisper.cpp loaded between sentences when whisper-server is present."""
        entry = config["engines"][engine_name]
        if warm_model and entry.get("kind") == "whisper.cpp":
            from .engines.whisper_server_engine import WhisperServerEngine, server_binary_for

            if server_binary_for(entry).is_file():
                return WhisperServerEngine(engine_name, entry)
            print("whisper-server ontbreekt; het model wordt per zin opnieuw geladen.")
        return create_engine(engine_name, config)

    def _find_device(self, requested: str | int | None):
        devices = list(self.sd.query_devices())
        host_apis = list(self.sd.query_hostapis())
        if isinstance(requested, str) and requested.isdigit():
            requested = int(requested)
        if isinstance(requested, int):
            info = dict(devices[requested])
            return requested, info, host_apis[int(info["hostapi"])]["name"]

        candidates = []
        needle = str(requested or "Wireless Mic Rx").lower()
        for index, raw in enumerate(devices):
            info = dict(raw)
            if int(info.get("max_input_channels", 0)) < 2:
                continue
            if needle not in str(info.get("name", "")).lower():
                continue
            api_name = str(host_apis[int(info["hostapi"])]["name"])
            preference = 3 if "WASAPI" in api_name else 2 if "DirectSound" in api_name else 1
            candidates.append((preference, index, info, api_name))
        if not candidates:
            raise RuntimeError(
                "DJI Mic 3 niet gevonden. Controleer USB en voer python -m src.capture --list-devices uit."
            )
        _score, index, info, api_name = max(candidates, key=lambda item: item[0])
        return index, info, api_name

    def _callback(self, indata, _frames, _time_info, status) -> None:
        if status:
            self.last_stream_status = str(status)
        self.last_block_at = time.monotonic()
        try:
            self.audio_queue.put_nowait(indata.copy())
        except queue.Full:
            self.dropped_blocks += 1

    def _raw_callback(self, block: np.ndarray) -> None:
        self.last_block_at = time.monotonic()
        if self.demo_recorder is not None:
            self._record_demo(block)
        try:
            self.audio_queue.put_nowait(block)
        except queue.Full:
            self.dropped_blocks += 1

    def _raw_error(self, message: str) -> None:
        with self.lock:
            self.audio_error = message
            self.running = False

    def start_capture(self) -> None:
        with self.lock:
            if self.running:
                return
            try:
                if self.demo is not None and int(self.demo.get("devices") or 1) > 1:
                    capture = self._demo_multi_capture()
                elif self.demo is not None:
                    from .demo_capture import DemoCapture

                    folder = self.demo.get("folder")
                    capture = DemoCapture(
                        on_block=self._raw_callback,
                        on_error=self._raw_error,
                        clips_folder=Path(folder) if folder else None,
                        use_mic=bool(self.demo.get("mic")),
                        sample_rate=self.sample_rate,
                        mic_device=self.demo.get("mic_index"),
                        overlap=bool(self.demo.get("overlap")),
                        speakers=self.input_channels,
                    )
                elif self.receivers > 1 or self.extra_mics or self.table_mic_spec:
                    capture = self._hardware_multi_capture()
                else:
                    capture = RawWasapiCapture(
                        on_block=self._raw_callback,
                        on_error=self._raw_error,
                        device_name="Wireless Mic Rx",
                    )
                metadata = capture.start()
                self.stream = capture
                self._setup_table(capture, metadata)
                devices = getattr(capture, "devices", None)
                self.devices = devices() if callable(devices) else []
                if (
                    metadata.sample_rate != self.sample_rate
                    or metadata.channels != self.input_channels
                ):
                    self.sample_rate = metadata.sample_rate
                    self.input_channels = metadata.channels
                    self.channels = min(self.max_channels, self.input_channels)
                    self.segmenters = [
                        ChannelSegmenter(
                            channel=index,
                            sample_rate=self.sample_rate,
                            noise_margin_db=self.noise_margin_db,
                            minimum_voice_dbfs=self.minimum_voice_dbfs,
                            silence_ms=self.silence_ms,
                        )
                        for index in range(self.channels)
                    ]
                    self.levels = [0.0 for _ in range(self.channels)]
                    self.peaks = [0.0 for _ in range(self.channels)]
                    self.input_levels = [0.0 for _ in range(self.input_channels)]
                    self.input_peaks = [0.0 for _ in range(self.input_channels)]
                    self.channel_active = [False for _ in range(self.channels)]
                self._sync_speakers()
                self.running = True
                self.want_running = True
                self.audio_error = None
                self.last_stream_status = ""
                self.last_block_at = time.monotonic()
            except Exception as exc:
                self.stream = None
                self.running = False
                self.audio_error = (
                    f"{type(exc).__name__}: {exc}. "
                    "Klik op ‘Microfoon opnieuw verbinden’."
                )
                raise

    def stop_capture(self) -> None:
        with self.lock:
            if self.stream is not None:
                self.stream.stop()
                self.stream = None
            self.running = False
            self.channel_active = [False for _ in self.channel_active]

    def _hardware_multi_capture(self):
        """Every DJI receiver plus any extra USB mics, as one multi-channel input."""
        from .demo_capture import find_mic, number_identical_mics
        from .multi_capture import MultiCapture, SoundDeviceCapture, parse_extra_mic

        factories = []
        for nth in range(self.receivers):
            factories.append((
                f"DJI-ontvanger {nth + 1}",
                lambda on_block, on_error, nth=nth: RawWasapiCapture(
                    on_block=on_block, on_error=on_error,
                    device_name="Wireless Mic Rx", match_index=nth,
                ),
                0.0,
            ))
        for spec in number_identical_mics(self.extra_mics):
            name, gain = parse_extra_mic(spec)
            index, found_name, _rate = find_mic(name)
            factories.append((
                found_name,
                lambda on_block, on_error, index=index: SoundDeviceCapture(
                    on_block=on_block, on_error=on_error, device=index,
                ),
                gain,
            ))
        self._table_source_name = None
        if self.table_mic_spec:
            # Optional: a missing table mic never stops the app.
            try:
                name, gain = parse_extra_mic(self.table_mic_spec)
                index, found_name, _rate = find_mic(name)
                factories.append((
                    found_name,
                    lambda on_block, on_error, index=index: SoundDeviceCapture(
                        on_block=on_block, on_error=on_error, device=index,
                    ),
                    gain,
                ))
                self._table_source_name = found_name
                self.table_mic_error = None
            except Exception as exc:
                self.table_mic_error = f"Tafelmicrofoon niet gevonden ({self.table_mic_spec}): {exc}"
        return MultiCapture(factories, on_block=self._raw_callback, on_error=self._raw_error)

    def _setup_table(self, capture, metadata) -> None:
        """The table mic, when present, is the last channel of the input."""
        has_table = bool(getattr(self, "_table_source_name", None)) and self.demo is None
        if getattr(self, "demo_table", False):
            has_table = True
        if not has_table:
            self.table = None
            return
        channel = min(self.max_channels, metadata.channels) - 1
        if self.table is None or self.table.channel != channel:
            self.table = TableMic(channel, metadata.sample_rate)

    def is_table(self, channel: int) -> bool:
        table = getattr(self, "table", None)
        return table is not None and channel == table.channel

    def _personal_channels(self) -> int:
        """Number of personal (DJI / clip-on) channels: all but the table."""
        table = getattr(self, "table", None)
        return self.channels - 1 if table is not None and table.channel == self.channels - 1 else self.channels

    def _demo_multi_capture(self):
        """Test without hardware: several demo 'receivers' side by side."""
        from .demo_capture import DemoCapture
        from .multi_capture import MultiCapture

        count = int(self.demo.get("devices") or 2)
        per_device = max(1, self.input_channels // count)
        folder = self.demo.get("folder")
        factories = []
        for number in range(count):
            factories.append((
                f"Demo-ontvanger {number + 1}",
                lambda on_block, on_error: DemoCapture(
                    on_block=on_block,
                    on_error=on_error,
                    clips_folder=Path(folder) if folder else None,
                    use_mic=False,
                    sample_rate=self.sample_rate,
                    speakers=per_device,
                ),
                0.0,
            ))
        return MultiCapture(factories, on_block=self._raw_callback, on_error=self._raw_error)

    def start_demo_recording(self, path: str) -> None:
        """Save what the demo 'hears' (all speakers mixed) for a demo video."""
        import wave

        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        recorder = wave.open(str(target), "wb")
        recorder.setnchannels(1)
        recorder.setsampwidth(2)
        recorder.setframerate(self.sample_rate)
        self.demo_record_path = target
        self.demo_recorder = recorder

    def _record_demo(self, block: np.ndarray) -> None:
        if self.demo_record_started is None:
            self.demo_record_started = time.time()
            self.demo_record_path.with_suffix(".start").write_text(
                f"{self.demo_record_started:.3f}", encoding="utf-8"
            )
        # Softer than a plain sum, so two people talking at once do not clip.
        mixed = np.clip(block.sum(axis=1) * 0.6, -1.0, 1.0)
        self.demo_recorder.writeframes(float_to_pcm16(mixed))

    def user_stop(self) -> None:
        """Stop pressed on purpose: the watchdog leaves the microphone off."""
        self.want_running = False
        self.stop_capture()

    def user_start(self) -> None:
        self.want_running = True
        self.start_capture()

    def _watchdog_loop(self) -> None:
        while not self.stop_event.wait(1.0):
            try:
                self._watchdog_tick(time.monotonic())
            except Exception:
                pass  # never let the watchdog itself die

    def _watchdog_tick(self, now: float) -> None:
        """Bring the microphone back after it dropped out or stalled."""
        with self.lock:
            stalled = self.running and now - self.last_block_at > 4.0
            dropped = not self.running
            should_fix = self.want_running and (stalled or dropped)
            self.audio_recovering = should_fix
            if not should_fix or now - self.last_reconnect_try < 5.0:
                return
            self.last_reconnect_try = now
        try:
            self.reconnect()
        except Exception as exc:
            with self.lock:
                self.audio_error = (
                    f"Microfoon kwijt ({type(exc).__name__}). Ik probeer het steeds opnieuw; "
                    "controleer de USB-stekker van de ontvanger."
                )
            return
        with self.lock:
            self.audio_reconnects += 1
            self.audio_recovering = False

    def health(self) -> str:
        """ok, audio (microphone coming back) or model (speech model restarting)."""
        for engine in (self.engine, self.partial_engine):
            if getattr(engine, "restarting", False):
                return "model"
        if self.audio_recovering:
            return "audio"
        return "ok"

    def reconnect(self) -> None:
        """Refresh device metadata and restart the native RAW WASAPI stream."""
        self.stop_capture()
        if self.demo is not None:
            self.start_capture()
            return
        with self.lock:
            # Windows creates a fresh endpoint after a USB reconnect. Refresh the
            # discovery metadata before the native helper selects the new endpoint.
            self.sd._terminate()
            self.sd._initialize()
            self.device_index, self.device_info, self.host_api = self._find_device(
                self.requested_device
            )
            self.sample_rate = int(round(float(self.device_info["default_samplerate"])))
            self.input_channels = min(MAX_CHANNELS, int(self.device_info["max_input_channels"]))
            self.channels = min(self.max_channels, self.input_channels)
            if self.input_channels < 2:
                raise RuntimeError(
                    "De DJI-ontvanger biedt geen twee kanalen. Zet hem op Stereo."
                )
            self.sd.check_input_settings(
                device=self.device_index,
                channels=self.input_channels,
                samplerate=self.sample_rate,
                dtype="float32",
            )
            self.segmenters = [
                ChannelSegmenter(
                    channel=index,
                    sample_rate=self.sample_rate,
                    noise_margin_db=self.noise_margin_db,
                    minimum_voice_dbfs=self.minimum_voice_dbfs,
                    silence_ms=self.silence_ms,
                )
                for index in range(self.channels)
            ]
            self.levels = [0.0 for _ in range(self.channels)]
            self.peaks = [0.0 for _ in range(self.channels)]
            self.input_levels = [0.0 for _ in range(self.input_channels)]
            self.input_peaks = [0.0 for _ in range(self.input_channels)]
            self.channel_active = [False for _ in range(self.channels)]
            self._sync_speakers()
            while not self.audio_queue.empty():
                try:
                    self.audio_queue.get_nowait()
                except queue.Empty:
                    break
        self.start_capture()

    def shutdown(self) -> None:
        self.stop_capture()
        if self.demo_recorder is not None:
            self.demo_recorder.close()
            self.demo_recorder = None
        self.stop_event.set()
        self.voice_pool.shutdown(wait=False, cancel_futures=True)
        for engine in (self.engine, self.partial_engine):
            close = getattr(engine, "close", None)
            if close is not None:
                close()

    def _audio_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                block = self.audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            input_levels = []
            input_peaks = []
            for input_index in range(self.input_channels):
                input_mono = block[:, input_index]
                input_levels.append(
                    float(np.sqrt(np.mean(np.square(input_mono))))
                    if input_mono.size
                    else 0.0
                )
                input_peaks.append(
                    float(np.max(np.abs(input_mono))) if input_mono.size else 0.0
                )
            now = time.monotonic()
            with self.lock:
                self.input_levels = input_levels
                self.input_peaks = input_peaks
                if len(self.last_signal_at) != len(input_peaks):
                    self.last_signal_at = [now for _ in input_peaks]
                for input_index, peak in enumerate(input_peaks):
                    if peak > 1e-5:
                        self.last_signal_at[input_index] = now
            # Mute the moments on each mic that are only a neighbour's voice,
            # before speech detection and before the model hear them.
            clean = self._remove_bleed(block)
            clean_levels = list(input_levels)
            completed: list[CompletedUtterance | None] = []
            for index in range(self.channels):
                mono = clean[:, index]
                if clean is not block:
                    clean_levels[index] = (
                        float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
                    )
                rms = clean_levels[index]
                peak = input_peaks[index]
                with self.lock:
                    self.segmenters[index].floor_db = (
                        self.table_min_dbfs if self.is_table(index) else -55.0
                    )
                    self.levels[index] = input_levels[index]
                    self.peaks[index] = peak
                    self.segmenters[index].configure(
                        self.noise_margin_db,
                        # A table mic hears everyone from afar: much quieter than
                        # a clip-on mic, so only its own room noise sets the bar.
                        self.table_min_dbfs if self.is_table(index) else self.minimum_voice_dbfs,
                        self.silence_ms,
                    )
                was_active = self.segmenters[index].active
                utterance = self.segmenters[index].process(mono, rms)
                with self.lock:
                    self.channel_active[index] = self.segmenters[index].active
                    self._track_segment_serial(
                        index, was_active, self.segmenters[index].active, utterance
                    )
                completed.append(utterance)
                if getattr(self, "voiceprints", None) and self.voiceprints.is_enrolling(index):
                    # Enrollment: only speech where this mic is clearly the loudest.
                    others = [clean_levels[o] for o in range(self.channels) if o != index]
                    loudest = self.segmenters[index].active and rms >= 1.4 * max(
                        others, default=0.0
                    )
                    self.voiceprints.feed_enrollment(index, mono, loudest)
            self._track_segment_energy(
                block.shape[0], input_levels, completed, clean_levels
            )
            for utterance in completed:
                if utterance is not None:
                    try:
                        self.inference_queue.put_nowait(utterance)
                    except queue.Full:
                        self.dropped_blocks += 1
            self._update_correlation(block)

    def _remove_bleed(self, block: np.ndarray) -> np.ndarray:
        """Return the block with other speakers' voices muted per microphone.

        The table mic hears everyone equally, so it is not one of the "others"
        and is passed through untouched.
        """
        personal = self._personal_channels()
        if not self.crosstalk_enabled or personal < 2:
            return block
        gate = getattr(self, "bleed_gate", None)
        if (
            gate is None
            or gate.channels != personal
            or gate.sample_rate != self.sample_rate
        ):
            gate = BleedGate(personal, self.sample_rate)
            self.bleed_gate = gate
        cleaned = gate.process(block[:, :personal])
        if personal == self.channels:
            return cleaned
        return np.concatenate([cleaned, block[:, personal : self.channels]], axis=1)

    def _track_segment_serial(
        self,
        index: int,
        was_active: bool,
        now_active: bool,
        utterance: CompletedUtterance | None,
    ) -> None:
        """Number each speech segment so live words and final text match up."""
        if not was_active and now_active:
            self.segment_serial[index] = self.segment_serial.get(index, 0) + 1
            self.partial_frames[index] = 0
        serial = self.segment_serial.get(index, 0)
        if utterance is not None:
            utterance.serial = serial
            self.pending_serials.add((index, serial))
            self.partial_frames[index] = 0
        elif was_active and not now_active:
            # Too short to count as speech: take the live words away again.
            self._drop_partial(index, serial)

    def _drop_partial(self, channel: int, serial: int) -> None:
        partial = self.partials.get(channel)
        if partial is not None and partial["serial"] == serial:
            del self.partials[channel]

    def _track_segment_energy(
        self,
        frames: int,
        input_levels: list[float],
        completed: list[CompletedUtterance | None],
        own_levels: list[float] | None = None,
    ) -> None:
        """Compare each channel's speech energy with the other channels.

        Runs after all channels processed the block, so "the other channel is
        speaking" reflects this same block. The block that completes a segment
        still belongs to it.
        """
        count = len(completed)
        if len(self.energy_trackers) != count:
            self.energy_trackers = [SegmentEnergyTracker() for _ in range(count)]
        speaking = [
            self.segmenters[index].active or completed[index] is not None
            for index in range(count)
        ]
        for index in range(count):
            tracker = self.energy_trackers[index]
            if speaking[index]:
                others = [
                    other for other in range(count)
                    if other != index and not self.is_table(other)
                ]
                other_rms = max((input_levels[other] for other in others), default=0.0)
                other_active = any(speaking[other] for other in others)
                # Own level after the bleed gate, the others as recorded.
                own_rms = (own_levels or input_levels)[index]
                tracker.add(own_rms, other_rms, other_active, frames)
            utterance = completed[index]
            if utterance is not None:
                utterance.energy = tracker.snapshot()
            if utterance is not None or not speaking[index]:
                tracker.reset()

    def _update_correlation(self, block: np.ndarray) -> None:
        if block.shape[1] < 2:
            return
        left, right = block[:, 0], block[:, 1]
        left_rms = float(np.sqrt(np.mean(np.square(left))))
        right_rms = float(np.sqrt(np.mean(np.square(right))))
        if len(self.segmenters) < 2 or not all(
            segmenter.calibrated for segmenter in self.segmenters[:2]
        ):
            return
        left_above = rms_to_dbfs(left_rms) >= self.segmenters[0].start_threshold_db
        right_above = rms_to_dbfs(right_rms) >= self.segmenters[1].start_threshold_db
        if not left_above and not right_above:
            return
        if not left_above or not right_above:
            correlation = 0.0
        else:
            value = np.corrcoef(left, right)[0, 1]
            correlation = 0.0 if not np.isfinite(value) else float(value)
        with self.lock:
            self.correlation_ema = (
                correlation
                if self.correlation_ema is None
                else 0.9 * self.correlation_ema + 0.1 * correlation
            )
            self.correlation_samples += 1

    def _inference_loop(self) -> None:
        temporary_root = project_path("results/tmp/live")
        temporary_root.mkdir(parents=True, exist_ok=True)
        while not self.stop_event.is_set():
            self._run_ready_table(temporary_root)
            try:
                utterance = self.inference_queue.get(timeout=0.05)
            except queue.Empty:
                # Finished sentences always go first; live words fill the gaps,
                # unless a separate live-words model runs on its own thread.
                if self.partial_engine is None:
                    job = self._next_partial_job()
                    if job is not None:
                        self._run_partial(temporary_root, *job)
                continue
            if self.is_table(utterance.channel):
                # Wait until the DJI sentences of the same moment are done.
                self.table.park(utterance)
                with self.lock:
                    self.pending_serials.discard((utterance.channel, utterance.serial))
                continue
            try:
                self._run_final(temporary_root, utterance)
            finally:
                with self.lock:
                    self.pending_serials.discard((utterance.channel, utterance.serial))
                    self._drop_partial(utterance.channel, utterance.serial)

    def _run_ready_table(self, temporary_root: Path) -> None:
        table = getattr(self, "table", None)
        if table is None or not table.waiting:
            return
        with self.lock:
            busy = any(
                segmenter.active
                for index, segmenter in enumerate(self.segmenters)
                if not self.is_table(index)
            ) or any(not self.is_table(channel) for channel, _serial in self.pending_serials)
        busy = busy or not self.inference_queue.empty()
        for utterance in table.ready(busy):
            self._run_table_final(temporary_root, utterance)

    def _run_table_final(self, temporary_root: Path, utterance: CompletedUtterance) -> None:
        """Table mic: only what no personal mic showed; named by voice if known."""
        cleaned = self.table.filter(utterance.started_at, utterance.samples)
        if cleaned is None:
            return
        started = time.perf_counter()
        try:
            raw, text = self._transcribe(temporary_root, cleaned)
            with self.lock:
                self.model_error = None
        except Exception as exc:
            with self.lock:
                self.model_error = f"{type(exc).__name__}: {exc}"
            return
        if not text:
            return
        speaker = None
        voiceprints = getattr(self, "voiceprints", None)
        if voiceprints is not None:
            found = voiceprints.identify(cleaned)
            if found is not None:
                channel, name = found
                with self.lock:
                    color = self.speakers[channel]["color"]
                    name = name or self.speakers[channel]["name"]
                speaker = {"name": f"{name} (tafel)", "color": color}
                self.table.named += 1
        self._publish(utterance, text, raw, time.perf_counter() - started, speaker=speaker)

    def _partial_loop(self) -> None:
        temporary_root = project_path("results/tmp/live")
        temporary_root.mkdir(parents=True, exist_ok=True)
        while not self.stop_event.is_set():
            job = self._next_partial_job()
            if job is None:
                time.sleep(0.03)
                continue
            self._run_partial(temporary_root, *job, engine=self.partial_engine)

    def _transcribe(
        self, temporary_root: Path, samples: np.ndarray, engine=None
    ) -> tuple[str, str]:
        """Run whichever engine is loaded on a piece of audio; model-agnostic."""
        samples_16k = resample_to_16k(samples, self.sample_rate)
        pcm16 = float_to_pcm16(samples_16k)
        with tempfile.TemporaryDirectory(prefix="utterance-", dir=temporary_root) as directory:
            wav_path = Path(directory) / "speech.wav"
            write_pcm16_wav(wav_path, pcm16)
            result = (engine or self.engine).transcribe(wav_path)
        if result.exit_status != "ok":
            raise RuntimeError(result.error or "Transcriptie mislukt")
        raw = result.transcript_raw.strip()
        return raw, dutch_cleanup(raw)

    def _run_final(self, temporary_root: Path, utterance: CompletedUtterance) -> None:
        with self.lock:
            crosstalk_enabled = self.crosstalk_enabled
            crosstalk_margin_db = self.crosstalk_margin_db
        bleed = crosstalk_enabled and is_audio_bleed(utterance.energy, crosstalk_margin_db)
        if self._voice_active(utterance.channel):
            self._run_final_with_voice(temporary_root, utterance, bleed)
            return
        if bleed:
            # Neighbour's voice on this mic: the louder channel carries it.
            with self.lock:
                self.crosstalk_dropped_audio += 1
            return
        started = time.perf_counter()
        try:
            raw, text = self._transcribe(temporary_root, utterance.samples)
            with self.lock:
                self.model_error = None  # working again after a restart
            if text:
                self._publish(utterance, text, raw, time.perf_counter() - started)
        except Exception as exc:
            with self.lock:
                self.model_error = f"{type(exc).__name__}: {exc}"

    def _voice_active(self, channel: int) -> bool:
        voiceprints = getattr(self, "voiceprints", None)
        return voiceprints is not None and voiceprints.active_for(channel)

    def _run_final_with_voice(
        self, temporary_root: Path, utterance: CompletedUtterance, bleed: bool
    ) -> None:
        """Voice fingerprint and loudness decide together (see voiceprint.fuse).

        When loudness finds nothing wrong, Whisper already runs while the voice is
        checked, so a sentence that is kept costs no extra time. Only a sentence
        in which the neighbour's part gets muted is transcribed a second time.
        """
        advantage = utterance.energy.advantage_db if utterance.energy else None
        started = time.perf_counter()
        try:
            verdict = self.voice_pool.submit(
                self.voiceprints.judge, utterance.channel, utterance.samples, bleed, advantage
            )
            early = None
            if not bleed:
                early = self._transcribe(temporary_root, utterance.samples)
            decision = verdict.result()
            if not decision.keep:
                with self.lock:
                    self.crosstalk_dropped_audio += 1
                return
            if decision.samples is not None or early is None:
                raw, text = self._transcribe(
                    temporary_root,
                    decision.samples if decision.samples is not None else utterance.samples,
                )
            else:
                raw, text = early
            with self.lock:
                self.model_error = None
            speaker = None
            name = self.voiceprints.speaker_name(utterance.channel, decision.voice)
            if name:
                # A couple sharing one transmitter: show who of the two it was.
                with self.lock:
                    speaker = {"name": name, "color": self.speakers[utterance.channel]["color"]}
            elif decision.voice is not None and decision.voice.verdict == "other":
                # Someone else's voice, kept because no other mic heard it (their
                # transmitter dropped out): show it under their own name.
                found = self.voiceprints.identify(
                    decision.samples if decision.samples is not None else utterance.samples
                )
                if found is not None:
                    channel, who = found
                    with self.lock:
                        speaker = {
                            "name": who or self.speakers[channel]["name"],
                            "color": self.speakers[channel]["color"],
                        }
            if text:
                self._publish(
                    utterance, text, raw, time.perf_counter() - started, speaker=speaker
                )
        except Exception as exc:
            with self.lock:
                self.model_error = f"{type(exc).__name__}: {exc}"

    def _next_partial_job(self) -> tuple[int, int, np.ndarray] | None:
        """Pick the active channel with the most new audio since its last live update."""
        with self.lock:
            if not self.live_words:
                return None
            crosstalk_enabled = self.crosstalk_enabled
            crosstalk_margin_db = self.crosstalk_margin_db
            min_frames = int(self.sample_rate * self.partial_min_seconds)
            step_frames = int(self.sample_rate * self.partial_step_seconds)
            best: tuple[int, int] | None = None
            for index, segmenter in enumerate(self.segmenters):
                if not segmenter.active or self.is_table(index):
                    continue
                frames = segmenter.active_frames
                new_frames = frames - self.partial_frames.get(index, 0)
                if frames < min_frames or new_frames < step_frames:
                    continue
                if (
                    crosstalk_enabled
                    and index < len(self.energy_trackers)
                    and is_audio_bleed(
                        self.energy_trackers[index].snapshot(), crosstalk_margin_db
                    )
                ):
                    continue
                if best is None or new_frames > best[1]:
                    best = (index, new_frames)
            if best is None:
                return None
            index = best[0]
            segmenter = self.segmenters[index]
            blocks = list(segmenter.active_blocks)
            if not blocks:
                return None
            self.partial_frames[index] = segmenter.active_frames
            return index, self.segment_serial.get(index, 0), np.concatenate(blocks)

    def _run_partial(
        self,
        temporary_root: Path,
        channel: int,
        serial: int,
        samples: np.ndarray,
        engine=None,
    ) -> None:
        with self.lock:
            # Once this fragment showed live words, keep them going: one doubtful
            # 1.5 s window in a long story must not wipe the grey text. The final
            # sentence still gets the full voice check.
            already_shown = (channel, serial) in self.stable_lines
        if self._voice_active(channel) and not already_shown:
            with self.lock:
                tracker = (
                    self.energy_trackers[channel]
                    if channel < len(self.energy_trackers)
                    else None
                )
                advantage = tracker.snapshot().advantage_db if tracker else None
            if not self.voiceprints.live_verdict(channel, serial, samples, advantage):
                # The last 1.5 s is someone else's voice: no grey words for it.
                with self.lock:
                    self._drop_partial(channel, serial)
                return
        try:
            if engine is None:
                _raw, text = self._transcribe(temporary_root, samples)
            else:
                _raw, text = self._transcribe(temporary_root, samples, engine)
        except Exception as exc:
            with self.lock:
                self.model_error = f"{type(exc).__name__}: {exc}"
            return
        with self.lock:
            still_current = self.segment_serial.get(channel, 0) == serial and (
                self.segmenters[channel].active
                or (channel, serial) in self.pending_serials
            )
            if not text or not still_current:
                return
            line = self.stable_lines.setdefault((channel, serial), StableLine())
            stable, tail = line.update(text)
            speaker = self.speakers[channel]
            self.partials[channel] = {
                "channel": channel + 1,
                "serial": serial,
                "speaker": speaker["name"],
                "color": speaker["color"],
                "text": f"{stable} {tail}".strip(),
                # Locked words never change again; only the tail may.
                "stable": stable,
                "tail": tail,
            }
            short_stable, short_tail = shorten_live(stable, tail)
            self.partials[channel]["short_stable"] = short_stable
            self.partials[channel]["short_tail"] = short_tail

    def _publish(
        self,
        utterance: CompletedUtterance,
        text: str,
        raw: str,
        processing: float,
        speaker: dict[str, str] | None = None,
    ) -> None:
        """Show the text, unless a louder channel already showed the same words."""
        own_dbfs = utterance.energy.own_dbfs if utterance.energy else -140.0
        table_line = self.is_table(utterance.channel)
        if table_line:
            own_dbfs = -140.0  # a personal mic always wins a duplicate
        with self.lock:
            # Tablet text keeps the words that were already locked on screen.
            line = self.stable_lines.pop((utterance.channel, utterance.serial), None)
            display = line.merge_final(text) if line is not None else text
            if len(self.stable_lines) > 64:
                self.stable_lines.clear()
            remove_ids: list[int] = []
            if self.crosstalk_enabled:
                decision = self.deduplicator.check(
                    utterance.channel,
                    text,
                    utterance.started_at,
                    utterance.completed_at,
                    own_dbfs,
                )
                if not decision.keep_new:
                    self.crosstalk_dropped_text += 1
                    return
                remove_ids = decision.remove_ids
                if decision.trimmed_text is not None:
                    # A neighbour's phrase sat inside this sentence: show the rest.
                    text = display = decision.trimmed_text
                    self.crosstalk_trimmed_text = (
                        getattr(self, "crosstalk_trimmed_text", 0) + 1
                    )
            if remove_ids:
                self.crosstalk_dropped_text += len(remove_ids)
                self.deduplicator.forget(remove_ids)
                dropped = set(remove_ids)
                self.messages = [
                    item for item in self.messages if item["id"] not in dropped
                ]
            message_id = self._add_message(
                utterance.channel,
                text,
                raw,
                utterance.duration_seconds,
                processing,
                display=display,
                speaker=speaker,
            )
            if table_line:
                self.messages[-1]["table"] = True
            elif getattr(self, "table", None) is not None:
                self.table.remember_shown(utterance.started_at, utterance.completed_at)
            self.deduplicator.remember(
                message_id,
                utterance.channel,
                text,
                utterance.started_at,
                utterance.completed_at,
                own_dbfs,
            )

    def _add_message(
        self,
        channel: int,
        text: str,
        raw: str,
        duration: float,
        processing: float,
        display: str | None = None,
        speaker: dict[str, str] | None = None,
    ) -> int:
        with self.lock:
            speaker = speaker or self.speakers[channel]
            message = {
                "id": self.next_message_id,
                "channel": channel + 1,
                "speaker": speaker["name"],
                "color": speaker["color"],
                "text": text,
                # What the tablet shows: same as text, but with live words that
                # were already locked kept in place so the line doesn't jump.
                "display_text": display or text,
                # Shorter version for the summary mode; "" = only a nod ("ja", "oké").
                "short_text": shorten(display or text),
                "raw_text": raw,
                "corrected": text.casefold() != raw.casefold(),
                "time": datetime.now().astimezone().strftime("%H:%M:%S"),
                "audio_seconds": round(duration, 2),
                "processing_seconds": round(processing, 2),
            }
            self.next_message_id += 1
            self.messages.append(message)
            self.messages = self.messages[-120:]
            return message["id"]

    def configure(self, payload: dict[str, Any]) -> None:
        with self.lock:
            if "noise_margin_db" in payload:
                self.noise_margin_db = max(
                    6.0, min(24.0, float(payload["noise_margin_db"]))
                )
            if "minimum_voice_dbfs" in payload:
                self.minimum_voice_dbfs = max(
                    -55.0, min(-20.0, float(payload["minimum_voice_dbfs"]))
                )
            if "silence_ms" in payload:
                self.silence_ms = max(200, min(2000, int(payload["silence_ms"])))
            if "live_words" in payload:
                self.live_words = bool(payload["live_words"])
                if not self.live_words:
                    self.partials.clear()
            if "summary_mode" in payload:
                self.summary_mode = bool(payload["summary_mode"])
                save_tablet_settings({"summary_mode": self.summary_mode})
            if "crosstalk_enabled" in payload:
                self.crosstalk_enabled = bool(payload["crosstalk_enabled"])
            if "table_min_dbfs" in payload:
                self.table_min_dbfs = max(-80.0, min(-30.0, float(payload["table_min_dbfs"])))
            if "voiceprint_enabled" in payload:
                self.voiceprints.set_enabled(bool(payload["voiceprint_enabled"]))
            if "crosstalk_margin_db" in payload:
                self.crosstalk_margin_db = max(
                    3.0, min(20.0, float(payload["crosstalk_margin_db"]))
                )
            for index, incoming in enumerate(payload.get("speakers", [])):
                if index >= len(self.speakers):
                    break
                if self.is_table(index):
                    continue
                name = str(incoming.get("name", "")).strip()
                if name:
                    self.speakers[index]["name"] = name[:40]
            if payload.get("speakers"):
                names = [speaker["name"] for speaker in self.speakers]
                if self.table is not None and self.table.channel < len(names):
                    saved = self.saved_names
                    names[self.table.channel] = (
                        saved[self.table.channel] if self.table.channel < len(saved) else ""
                    )
                save_speaker_names(names)

    def voiceprint_action(self, payload: dict[str, Any]) -> None:
        """Enroll (or add a second voice), cancel or forget, per transmitter."""
        channel = int(payload.get("channel", -1))
        if not 0 <= channel < self.channels:
            raise ValueError("Onbekende zender")
        if self.is_table(channel):
            raise ValueError("De tafelmicrofoon leert geen stem; hij herkent de geleerde stemmen")
        action = payload.get("action")
        if action == "enroll":
            with self.lock:
                name = self.speakers[channel]["name"]
            self.voiceprints.start_enrollment(
                channel, str(payload.get("name") or name)[:40], add=bool(payload.get("add"))
            )
        elif action == "cancel":
            self.voiceprints.cancel_enrollment(channel)
        elif action == "forget":
            self.voiceprints.forget(channel)
        else:
            raise ValueError("Onbekende opdracht")

    def recalibrate(self) -> None:
        """Measure each transmitter's room noise again for three seconds."""
        with self.lock:
            for segmenter in self.segmenters:
                segmenter.reset_calibration()
            self.channel_active = [False for _ in self.channel_active]
            self.correlation_ema = None
            self.correlation_samples = 0

    def clear(self) -> None:
        with self.lock:
            self.stable_lines.clear()
            self.messages.clear()
            self.deduplicator.clear()
            self.partials.clear()

    def status(self) -> dict[str, Any]:
        with self.lock:
            correlation = self.correlation_ema
            mono_suspected = bool(
                self.correlation_samples >= 12
                and correlation is not None
                and correlation > 0.965
            )
            channels = []
            for index in range(self.channels):
                rms = self.levels[index]
                db = rms_to_dbfs(rms)
                segmenter = self.segmenters[index]
                channels.append(
                    {
                        "number": index + 1,
                        "speaker": self.speakers[index]["name"],
                        "color": self.speakers[index]["color"],
                        "level": round(max(0.0, min(1.0, (db + 60.0) / 60.0)), 3),
                        "dbfs": round(db, 1),
                        "peak": round(self.peaks[index], 3),
                        "active": self.channel_active[index],
                        "calibrating": not segmenter.calibrated,
                        "calibration_progress": round(
                            segmenter.calibration_progress, 3
                        ),
                        "table": self.is_table(index),
                        "no_signal": bool(
                            self.running
                            and index < len(self.last_signal_at)
                            and time.monotonic() - self.last_signal_at[index] > 8.0
                        ),
                        "noise_floor_dbfs": round(segmenter.noise_floor_db, 1),
                        "start_threshold_dbfs": round(
                            segmenter.start_threshold_db, 1
                        ),
                        "stop_threshold_dbfs": round(
                            segmenter.stop_threshold_db, 1
                        ),
                    }
                )
            raw_channels = []
            for index, rms in enumerate(self.input_levels):
                db = rms_to_dbfs(rms)
                raw_channels.append(
                    {
                        "number": index + 1,
                        "dbfs": round(db, 1),
                        "peak": round(self.input_peaks[index], 3),
                    }
                )
            calibration_progress = min(
                (segmenter.calibration_progress for segmenter in self.segmenters),
                default=1.0,
            )
            return {
                # Changes on every start: open pages reload to get new screen code.
                "app_started": APP_STARTED,
                "running": self.running,
                "model": self.engine_name,
                "model_status": self.model_status,
                "model_error": self.model_error,
                "device": {
                    "index": self.device_index,
                    "name": self.device_info["name"],
                    "host_api": self.capture_backend,
                    "sample_rate": self.sample_rate,
                    "channels": self.input_channels,
                    "processed_channels": self.channels,
                    "devices": self.devices,
                },
                "channels": channels,
                "raw_channels": raw_channels,
                "messages": list(self.messages),
                "partials": [
                    {key: value for key, value in item.items() if key != "serial"}
                    for _channel, item in sorted(self.partials.items())
                ],
                "settings": {
                    "noise_margin_db": self.noise_margin_db,
                    "minimum_voice_dbfs": self.minimum_voice_dbfs,
                    "silence_ms": self.silence_ms,
                    "start_hold_ms": 120,
                    "hysteresis_db": 6.0,
                    "crosstalk_enabled": self.crosstalk_enabled,
                    "voiceprint_enabled": self.voiceprints.enabled,
                    "table_min_dbfs": self.table_min_dbfs,
                    "live_words": self.live_words,
                    "summary_mode": getattr(self, "summary_mode", False),
                    "crosstalk_margin_db": self.crosstalk_margin_db,
                },
                "voiceprint": self.voiceprints.status(self.channels),
                "table_mic": (
                    dict(self.table.status(), name=getattr(self, "_table_source_name", None) or TABLE_NAME)
                    if self.table is not None
                    else {"error": self.table_mic_error} if self.table_mic_error else None
                ),
                "crosstalk": {
                    "dropped_audio": self.crosstalk_dropped_audio,
                    "dropped_text": self.crosstalk_dropped_text,
                    "trimmed_text": getattr(self, "crosstalk_trimmed_text", 0),
                    "muted_share": (
                        self.bleed_gate.muted_share()
                        if getattr(self, "bleed_gate", None) is not None
                        else []
                    ),
                },
                "calibrating": any(
                    not segmenter.calibrated for segmenter in self.segmenters
                ),
                "calibration_progress": round(calibration_progress, 3),
                "mono_suspected": mono_suspected,
                "correlation": round(correlation, 3) if correlation is not None else None,
                "dropped_blocks": self.dropped_blocks,
                "queue": self.inference_queue.qsize(),
                "stream_status": self.last_stream_status,
                "audio_error": self.audio_error,
                "health": self.health(),
                "audio_reconnects": self.audio_reconnects,
                "model_restarts": sum(
                    getattr(engine, "restarts", 0)
                    for engine in (self.engine, self.partial_engine)
                ),
            }


class LiveRequestHandler(BaseHTTPRequestHandler):
    service: DjiLiveService
    tablet_url: str | None = None

    def log_message(self, format: str, *args) -> None:
        return

    def _json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/status":
            self._json(self.service.status())
            return
        static_files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/tablet": ("tablet.html", "text/html; charset=utf-8"),
            "/tablet/": ("tablet.html", "text/html; charset=utf-8"),
            "/tablet.js": ("tablet.js", "text/javascript; charset=utf-8"),
            "/tablet.css": ("tablet.css", "text/css; charset=utf-8"),
        }
        if path == "/" and not self._from_this_computer():
            # The tablet only gets the read-only reading screen.
            path = "/tablet"
        if path in ("/start", "/start/"):
            if not self._from_this_computer():
                path = "/tablet"
            else:
                self._send_html(start_page_html(self.tablet_url))
                return
        selected = static_files.get(path)
        if selected is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        filename, content_type = selected
        body = (WEB_ROOT / filename).read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _from_this_computer(self) -> bool:
        try:
            return ipaddress.ip_address(self.client_address[0]).is_loopback
        except ValueError:
            return False

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self._from_this_computer():
            # Over wifi the tablet may only read; controls stay on the laptop.
            self._json({"ok": False, "error": "Alleen op deze computer"}, 403)
            return
        try:
            if path == "/api/start":
                self.service.user_start()
            elif path == "/api/stop":
                self.service.user_stop()
            elif path == "/api/reconnect":
                self.service.reconnect()
            elif path == "/api/clear":
                self.service.clear()
            elif path == "/api/calibrate":
                self.service.recalibrate()
            elif path == "/api/config":
                self.service.configure(self._read_json())
            elif path == "/api/voiceprint":
                self.service.voiceprint_action(self._read_json())
            else:
                self._json({"ok": False, "error": "Onbekende route"}, 404)
                return
            self._json({"ok": True})
        except Exception as exc:
            self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Live tweekanaals DJI Mic 3-transcriptie met vaste sprekerkleuren."
    )
    parser.add_argument("--device", help="Apparaatindex of deel van de apparaatnaam")
    parser.add_argument("--engine", default=DEFAULT_ENGINE)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument(
        "--tablet",
        action="store_true",
        help="Ook bereikbaar via wifi, zodat een tablet het leesscherm kan openen",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--receivers",
        type=int,
        default=1,
        help="Aantal DJI-ontvangers tegelijk (2 = tot 8 zenders)",
    )
    parser.add_argument(
        "--table-mic",
        metavar="NAAM[@DB]",
        help="Optionele tafelmicrofoon in het midden (deel van de naam, bv. \"HyperX\" of \"Jabra\"). "
        "Vult aan wat geen zender oppikt; niet gevonden = gewoon zonder.",
    )
    parser.add_argument(
        "--extra-mic",
        action="append",
        default=[],
        metavar="NAAM[@DB]",
        help="Extra USB-microfoon naast de DJI (deel van de naam, bv. \"Rode@+6\"); mag vaker",
    )
    parser.add_argument(
        "--demo-devices",
        type=int,
        default=1,
        help="Test: doe alsof er zoveel ontvangers tegelijk zijn",
    )
    parser.add_argument(
        "--demo-record",
        metavar="WAV",
        help="Test: bewaar het demogeluid (alle sprekers samen) voor een demovideo",
    )
    parser.add_argument(
        "--kerst",
        action="store_true",
        help="De QR-code op het startscherm zet de kerstrand op de tablet aan",
    )
    parser.add_argument(
        "--start-page",
        action="store_true",
        help="Open op de laptop het startscherm met het tablet-adres en een QR-code",
    )
    parser.add_argument("--diagnose", action="store_true", help="Toon DJI-invoer en stop")
    parser.add_argument(
        "--demo",
        metavar="MAP",
        help="Zonder DJI: speel de WAV-opnamen uit deze map af als sprekers",
    )
    parser.add_argument(
        "--demo-mic",
        action="store_true",
        help="Zonder DJI: de gewone pc-microfoon is spreker 1 (met --demo zijn de opnamen spreker 2)",
    )
    parser.add_argument(
        "--demo-mic-device",
        metavar="NAAM_OF_NUMMER",
        help="Welke pc-microfoon bij --demo-mic (deel van de naam, bv. HyperX). Standaard: de Windows-standaardmicrofoon",
    )
    parser.add_argument(
        "--names",
        help="Namen per zender, met komma's: bv. \"Chion,Pa,Ma,Opa\" (worden onthouden)",
    )
    parser.add_argument(
        "--channels",
        type=int,
        default=MAX_CHANNELS,
        help="Hoeveel zenders gebruiken (standaard alle kanalen die de ontvanger geeft)",
    )
    parser.add_argument(
        "--demo-speakers",
        type=int,
        default=2,
        help="Test: aantal sprekers in de demo (2-8), met realistisch door elkaar praten",
    )
    parser.add_argument(
        "--demo-overlap",
        action="store_true",
        help="Test: bij --demo praten beide sprekers tegelijk",
    )
    parser.add_argument(
        "--live-words-engine",
        default="auto",
        help=(
            "Klein model alleen voor de grijze live woorden (auto: whisper-small-q5 "
            "naast een groot Whisper-model; none: hetzelfde model als de zinnen)"
        ),
    )
    parser.add_argument(
        "--cold-model",
        action="store_true",
        help="Laad Whisper per zin opnieuw (oude, tragere werkwijze)",
    )
    return parser


def diagnose(device: str | None) -> int:
    import sounddevice as sd

    devices = list(sd.query_devices())
    host_apis = list(sd.query_hostapis())
    matches = []
    needle = str(device or "Wireless Mic Rx").lower()
    for index, raw in enumerate(devices):
        info = dict(raw)
        if needle in str(info.get("name", "")).lower() and info.get("max_input_channels", 0):
            matches.append(
                {
                    "index": index,
                    "name": info["name"],
                    "host_api": host_apis[int(info["hostapi"])]["name"],
                    "input_channels": int(info["max_input_channels"]),
                    "sample_rate": int(round(info["default_samplerate"])),
                }
            )
    print(json.dumps(matches, ensure_ascii=False, indent=2))
    return 0 if matches else 2


def load_speaker_names() -> list[str]:
    """Names from an earlier session (kept on this computer only, not in git)."""
    try:
        data = load_json(SPEAKER_NAMES_FILE)
    except (OSError, ValueError):
        return []
    names = data.get("names", []) if isinstance(data, dict) else []
    return [str(name)[:40] for name in names][:MAX_CHANNELS]


def save_speaker_names(names: list[str]) -> None:
    try:
        target = project_path(SPEAKER_NAMES_FILE)
        target.write_text(
            json.dumps({"names": names}, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError:
        pass


def load_tablet_settings() -> dict[str, Any]:
    try:
        data = load_json(TABLET_SETTINGS_FILE)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_tablet_settings(settings: dict[str, Any]) -> None:
    try:
        project_path(TABLET_SETTINGS_FILE).write_text(
            json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError:
        pass


def resolve_live_words_engine(choice: str, engine: str, warm_model: bool) -> str | None:
    """Pick the model for the grey live words, or None to reuse the main model."""
    if not choice or choice.lower() == "none":
        return None
    config = load_json("config/models.json")
    if choice.lower() == "auto":
        entry = config["engines"].get(engine, {})
        if not warm_model or entry.get("kind") != "whisper.cpp" or "large" not in engine:
            return None
        choice = "whisper-small-q5"
    entry = config["engines"].get(choice)
    if entry is None or entry.get("kind") != "whisper.cpp":
        raise ValueError(f"Live woorden kunnen alleen met een Whisper-model: {choice}")
    from .engines.whisper_server_engine import server_binary_for

    if not server_binary_for(entry).is_file() or not project_path(entry["model_path"]).is_file():
        print(f"{choice} of whisper-server ontbreekt; live woorden gebruiken het hoofdmodel.")
        return None
    return choice


def qr_svg(text: str) -> str:
    """QR code as inline SVG, made on this computer (no web service)."""
    try:
        import segno
    except ImportError:
        return ""
    import io

    buffer = io.BytesIO()
    segno.make(text, error="m").save(buffer, kind="svg", scale=12, border=2, xmldecl=False, svgns=True)
    return buffer.getvalue().decode("utf-8")


def start_page_html(tablet_url: str | None) -> str:
    """Laptop start screen: the tablet address, big, with a QR code to scan."""
    from html import escape

    if tablet_url:
        address = escape(tablet_url)
        qr = qr_svg(tablet_url)
        body = (
            f'<div class="qr">{qr}</div>' if qr else ""
        ) + (
            '<div class="text"><h1>Oma ondertitels staat aan</h1>'
            '<p>Scan de code met de tablet, of typ in de browser van de tablet:</p>'
            f'<p class="url">{address}</p>'
            '<p class="small">Tablet en laptop moeten op hetzelfde wifi zitten. '
            'Op de tablet: tik één keer op het scherm voor volledig scherm. '
            'Instellingen: houd de linkerbovenhoek 2 tellen ingedrukt.</p>'
            '<p class="small"><a href="/">Naar de bediening op deze laptop</a></p></div>'
        )
    else:
        body = (
            '<div class="text"><h1>Oma ondertitels staat aan</h1>'
            '<p>Het wifi-adres van deze laptop is niet gevonden. Staat de wifi aan?</p>'
            '<p class="small"><a href="/">Naar de bediening</a></p></div>'
        )
    return f"""<!doctype html>
<html lang="nl"><head><meta charset="utf-8"><title>Oma ondertitels</title>
<style>
body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
  gap: 56px; flex-wrap: wrap; background: #f4efe6; color: #111; font-family: "Segoe UI", Arial, sans-serif; padding: 32px; box-sizing: border-box; }}
.qr svg {{ width: min(46vh, 460px); height: auto; background: #fff; border-radius: 18px; padding: 8px; }}
.text {{ max-width: 760px; }}
h1 {{ font-size: 54px; margin: 0 0 18px; }}
p {{ font-size: 28px; margin: 0 0 14px; }}
.url {{ font-size: 64px; font-weight: 800; letter-spacing: 0.01em; word-break: break-all; }}
.small {{ font-size: 22px; color: #5b5750; }}
a {{ color: #1d4ed8; }}
</style></head><body>{body}</body></html>"""


def lan_address() -> str | None:
    """Best guess of this computer's wifi address; sends no traffic."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.168.1.1", 9))
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") else address


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.tablet and args.host == "127.0.0.1":
        args.host = "0.0.0.0"
    if args.diagnose:
        return diagnose(args.device)
    demo = None
    if args.demo or args.demo_mic:
        demo = {
            "folder": args.demo,
            "mic": args.demo_mic,
            "mic_device": args.demo_mic_device,
            "overlap": args.demo_overlap,
            "speakers": args.demo_speakers,
            "devices": args.demo_devices,
        }
    partial_engine = resolve_live_words_engine(
        args.live_words_engine, args.engine, warm_model=not args.cold_model
    )
    try:
        service = DjiLiveService(
            args.device,
            args.engine,
            demo=demo,
            warm_model=not args.cold_model,
            partial_engine_name=partial_engine,
            max_channels=args.channels,
            speaker_names=[name for name in (args.names or "").split(",")] if args.names else None,
            receivers=args.receivers,
            extra_mics=args.extra_mic,
            table_mic=args.table_mic,
        )
    except RuntimeError as exc:
        # Usually: the DJI receiver is not plugged in (yet). The one-click
        # starter waits and tries again, so no scary traceback here.
        print(f"Niet gestart: {exc}")
        return 2
    if args.demo_record and demo is not None:
        service.start_demo_recording(args.demo_record)
    LiveRequestHandler.service = service
    LiveRequestHandler.tablet_url = None
    server = ThreadingHTTPServer((args.host, args.port), LiveRequestHandler)
    local_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    url = f"http://{local_host}:{args.port}"
    print(f"Invoer: {service.device_info['name']} via {service.host_api}")
    print(f"Kanalen: {service.channels}; samplefrequentie: {service.sample_rate} Hz")
    print("Sprekers: " + ", ".join(
        f"{index + 1}={speaker['name']}" for index, speaker in enumerate(service.speakers)
    ))
    print(f"Model: {args.engine}")
    if service.partial_engine_name:
        print(f"Live woorden: {service.partial_engine_name}")
    print(f"Prototype: {url}")
    if args.host == "0.0.0.0":
        address = lan_address()
        if address:
            LiveRequestHandler.tablet_url = f"http://{address}:{args.port}/tablet" + (
                "?kerst=1" if args.kerst else ""
            )
            print(f"Tablet (zelfde wifi): {LiveRequestHandler.tablet_url}")
        else:
            print(f"Tablet: http://<ip-van-deze-laptop>:{args.port}/tablet")
    print("Stoppen: Ctrl+C")

    def stop_server(_signum=None, _frame=None):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop_server)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop_server)
    if not args.no_browser:
        opening = f"{url}/start" if args.start_page else url
        threading.Timer(0.6, lambda: webbrowser.open(opening)).start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        service.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
