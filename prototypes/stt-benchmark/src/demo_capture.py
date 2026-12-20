"""Demo input for trying the app without the DJI receiver.

Gives the live app the same thing RawWasapiCapture gives it: float32 blocks of
shape (frames, 2), one column per speaker.

- With a folder of WAV files: the recordings are "spoken" in real time, taking
  turns between speaker 1 and speaker 2, with a short pause between sentences.
- With the PC microphone: you are speaker 1, live. If a folder is given too,
  its recordings play as speaker 2; otherwise speaker 2 stays silent.

Nothing is recorded or saved. The first seconds are quiet on purpose, so the
app can measure the room noise like it does with the DJI.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from .raw_wasapi import RawStreamMetadata

TARGET_RMS_DBFS = -22.0
NOISE_FLOOR = 3e-4  # about -70 dBFS, like a quiet room on a clip-on mic
CALIBRATION_SECONDS = 4.0


def load_demo_clips(folder: Path, sample_rate: int, limit: int = 200) -> list[np.ndarray]:
    import soundfile as sf

    files = sorted(Path(folder).glob("*.wav"))[:limit]
    clips: list[np.ndarray] = []
    for path in files:
        data, rate = sf.read(str(path), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        if rate != sample_rate and mono.size:
            positions = np.linspace(0, mono.size - 1, int(mono.size * sample_rate / rate))
            mono = np.interp(positions, np.arange(mono.size), mono).astype(np.float32)
        rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
        if rms <= 1e-6:
            continue
        gain = (10 ** (TARGET_RMS_DBFS / 20)) / rms
        clips.append(np.clip(mono * gain, -1.0, 1.0).astype(np.float32))
    if not clips:
        raise RuntimeError(f"Geen bruikbare WAV-bestanden gevonden in {folder}")
    return clips


class _ClipPlayer:
    """Endless sequence of clips with pauses, read in arbitrary block sizes."""

    def __init__(self, clips: list[np.ndarray], sample_rate: int, alternate: bool) -> None:
        self.clips = clips
        self.sample_rate = sample_rate
        self.alternate = alternate
        self.index = 0
        self.speaker = 0
        self.buffer = np.zeros((int(CALIBRATION_SECONDS * sample_rate), 2), dtype=np.float32)
        self.position = 0
        self.rng = np.random.default_rng()

    def _next_piece(self) -> np.ndarray:
        clip = self.clips[self.index % len(self.clips)]
        self.index += 1
        pause = np.zeros(int(self.rng.uniform(0.9, 1.8) * self.sample_rate), dtype=np.float32)
        audio = np.concatenate([clip, pause])
        piece = np.zeros((audio.size, 2), dtype=np.float32)
        column = self.speaker if self.alternate else 1
        piece[:, column] = audio
        if self.alternate:
            self.speaker = 1 - self.speaker
        return piece

    def read(self, frames: int) -> np.ndarray:
        parts = []
        needed = frames
        while needed:
            if self.position >= len(self.buffer):
                self.buffer = self._next_piece()
                self.position = 0
            take = min(needed, len(self.buffer) - self.position)
            parts.append(self.buffer[self.position:self.position + take])
            self.position += take
            needed -= take
        return np.concatenate(parts)


class _Conversation:
    """A table conversation for N speakers, block by block.

    Mostly one person talks, regularly a second one cuts in, and now and then
    3 or 4 talk at once (everyone reacts or laughs). Each speaker has their own
    sentences. Same interface as _ClipPlayer.read: returns (frames, N).
    """

    def __init__(self, clips: list[np.ndarray], sample_rate: int, speakers: int, seed: int = 7):
        self.sample_rate = sample_rate
        self.speakers = speakers
        self.rng = np.random.default_rng(seed)
        self.queues = [list(clips[index::speakers]) or list(clips) for index in range(speakers)]
        self.next_clip = [0] * speakers
        self.current: list[np.ndarray | None] = [None] * speakers
        self.position = [0] * speakers
        self.quiet_frames = int(CALIBRATION_SECONDS * sample_rate)
        self.target = 1
        self.target_left = 0

    def _new_target(self) -> None:
        roll = self.rng.random()
        self.target = 1 if roll < 0.55 else 2 if roll < 0.88 else int(self.rng.integers(3, 5))
        self.target = min(self.target, self.speakers)
        self.target_left = int(self.rng.uniform(2.0, 5.0) * self.sample_rate)

    def _start(self, speaker: int) -> None:
        queue = self.queues[speaker]
        clip = queue[self.next_clip[speaker] % len(queue)]
        self.next_clip[speaker] += 1
        lead = np.zeros(int(self.rng.uniform(0.0, 0.6) * self.sample_rate), dtype=np.float32)
        self.current[speaker] = np.concatenate([lead, clip])
        self.position[speaker] = 0

    def read(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, self.speakers), dtype=np.float32)
        if self.quiet_frames > 0:
            take = min(frames, self.quiet_frames)
            self.quiet_frames -= take
            if take == frames:
                return out
        self.target_left -= frames
        if self.target_left <= 0:
            self._new_target()
        talking = [i for i in range(self.speakers) if self.current[i] is not None]
        idle = [i for i in range(self.speakers) if self.current[i] is None]
        # Start someone when fewer people talk than the moment calls for.
        if len(talking) < self.target and idle and self.rng.random() < 0.15:
            self._start(int(self.rng.choice(idle)))
        for i in range(self.speakers):
            clip = self.current[i]
            if clip is None:
                continue
            start = self.position[i]
            piece = clip[start:start + frames]
            out[: piece.size, i] = piece
            self.position[i] += frames
            if self.position[i] >= clip.size:
                self.current[i] = None
        return out


class DemoCapture:
    def __init__(
        self,
        on_block: Callable[[np.ndarray], None],
        on_error: Callable[[str], None],
        clips_folder: Path | None,
        use_mic: bool,
        sample_rate: int = 48_000,
        block_ms: int = 50,
        mic_device: int | None = None,
        overlap: bool = False,
        speakers: int = 2,
    ) -> None:
        self.mic_device = mic_device
        if clips_folder is None and not use_mic:
            raise ValueError("Demo heeft een map met opnamen of de pc-microfoon nodig")
        self.on_block = on_block
        self.on_error = on_error
        self.use_mic = use_mic
        self.sample_rate = sample_rate
        self.block_frames = max(1, int(sample_rate * block_ms / 1000))
        clips = load_demo_clips(clips_folder, sample_rate) if clips_folder is not None else None
        self.player = (
            _ClipPlayer(clips, sample_rate, alternate=not use_mic)
            if clips is not None
            else None
        )
        # Test mode: both speakers talk at the same time, each with its own sentences.
        self.overlap_player = None
        if overlap and clips is not None and not use_mic:
            self.player = _ClipPlayer(clips[0::2], sample_rate, alternate=False)
            self.overlap_player = _ClipPlayer(clips[1::2], sample_rate, alternate=False)
        self.conversation = None
        if speakers > 2 and clips is not None and not use_mic:
            self.conversation = _Conversation(clips, sample_rate, speakers)
        self.channels = speakers if self.conversation is not None else 2
        self.metadata = RawStreamMetadata(channels=self.channels, sample_rate=sample_rate)
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.mic_stream = None
        self.rng = np.random.default_rng()

    def _mix(self, mic: np.ndarray | None, frames: int) -> np.ndarray:
        if self.conversation is not None:
            block = self.conversation.read(frames)
            noise = self.rng.normal(0.0, NOISE_FLOOR, block.shape).astype(np.float32)
            return (block + noise).astype(np.float32)
        block = (
            self.player.read(frames)
            if self.player is not None
            else np.zeros((frames, 2), dtype=np.float32)
        )
        if self.overlap_player is not None:
            block[:, 0] = self.overlap_player.read(frames)[:, 1]
        block = block + self.rng.normal(0.0, NOISE_FLOOR, block.shape).astype(np.float32)
        if mic is not None:
            block[:, 0] = mic[:frames]
        return block.astype(np.float32)

    def start(self) -> RawStreamMetadata:
        self.stop_event.clear()
        if self.use_mic:
            import sounddevice as sd

            def callback(indata, frames, _time, _status):
                try:
                    self.on_block(self._mix(indata[:, 0].copy(), frames))
                except Exception as exc:  # keep the stream alive, report once
                    self.on_error(f"{type(exc).__name__}: {exc}")

            self.mic_stream = sd.InputStream(
                device=self.mic_device,
                channels=1,
                samplerate=self.sample_rate,
                blocksize=self.block_frames,
                dtype="float32",
                callback=callback,
            )
            self.mic_stream.start()
        else:
            self.thread = threading.Thread(target=self._clock, name="demo-audio", daemon=True)
            self.thread.start()
        return self.metadata

    def _clock(self) -> None:
        interval = self.block_frames / self.sample_rate
        next_at = time.perf_counter()
        while not self.stop_event.is_set():
            self.on_block(self._mix(None, self.block_frames))
            next_at += interval
            delay = next_at - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_at = time.perf_counter()

    def stop(self) -> None:
        self.stop_event.set()
        if self.mic_stream is not None:
            self.mic_stream.stop()
            self.mic_stream.close()
            self.mic_stream = None
        if self.thread is not None:
            self.thread.join(2)
            self.thread = None


def find_mic(requested: str | int | None) -> tuple[int | None, str, int]:
    """Pick the microphone for -DemoMic: index, part of the name, or Windows' default.

    Returns (device index or None for the default, display name, sample rate).
    For a name, MME is preferred: it accepts any sample rate and is the most forgiving.
    """
    import sounddevice as sd

    devices = list(sd.query_devices())
    apis = list(sd.query_hostapis())
    if requested is None or str(requested).strip() == "":
        info = sd.query_devices(kind="input")
        return None, str(info["name"]), int(round(float(info["default_samplerate"])))
    if str(requested).isdigit():
        index = int(requested)
        info = devices[index]
        if int(info["max_input_channels"]) < 1:
            raise RuntimeError(f"Apparaat {index} is geen microfoon: {info['name']}")
        return index, str(info["name"]), int(round(float(info["default_samplerate"])))
    needle, nth = split_match_number(str(requested))
    needle = needle.lower()
    preference = {"MME": 3, "Windows DirectSound": 2, "Windows WASAPI": 1}
    matches = [
        (preference.get(str(apis[int(info["hostapi"])]["name"]), 0), index, info)
        for index, info in enumerate(devices)
        if int(info["max_input_channels"]) > 0 and needle in str(info["name"]).lower()
    ]
    if not matches:
        names = sorted({str(d["name"]) for d in devices if int(d["max_input_channels"]) > 0})
        raise RuntimeError(
            f"Geen microfoon gevonden met '{requested}'. Beschikbaar: " + "; ".join(names)
        )
    # Each mic shows up once per Windows audio system (MME, DirectSound, WASAPI).
    # Keep the preferred system, then take the nth of the identical mics there.
    best = max(score for score, _index, _info in matches)
    same_api = sorted((index, info) for score, index, info in matches if score == best)
    if nth > len(same_api):
        raise RuntimeError(
            f"Microfoon '{requested}': er zijn er maar {len(same_api)} aangesloten met die naam."
        )
    index, info = same_api[nth - 1]
    return index, str(info["name"]), int(round(float(info["default_samplerate"])))


def split_match_number(spec: str) -> tuple[str, int]:
    """'Mojogear#2' -> ('Mojogear', 2): the second of several identical mics. Default 1."""
    name, sep, number = spec.rpartition("#")
    if sep and number.strip().isdigit() and int(number) >= 1:
        return name.strip(), int(number)
    return spec.strip(), 1


def number_identical_mics(specs: list[str]) -> list[str]:
    """Give repeated names without '#n' their own number, so 'Boya','Boya' -> 'Boya#1','Boya#2'."""
    names = [split_match_number(parse_name(spec))[0].lower() for spec in specs]
    seen: dict[str, int] = {}
    numbered = []
    for spec, name in zip(specs, names):
        if names.count(name) > 1 and "#" not in parse_name(spec):
            seen[name] = seen.get(name, 0) + 1
            base, at, gain = spec.partition("@")
            spec = f"{base.strip()}#{seen[name]}" + (at + gain if at else "")
        numbered.append(spec)
    return numbered


def parse_name(spec: str) -> str:
    return spec.partition("@")[0].strip()
