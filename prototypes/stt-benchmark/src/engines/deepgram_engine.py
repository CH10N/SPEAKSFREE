"""Deepgram (cloud) as a benchmark engine, to compare against the local models.

This is a test route only: audio leaves this computer and goes to Deepgram.
Use it only with test clips that everyone on them agreed to share.

Offline mode posts the whole WAV to the prerecorded API (accuracy).
Near-live mode streams the WAV in real time over a websocket and records, per
final result, how long after the end of that speech the text arrived (latency).

The API key comes from the environment variable named in the config
(default DEEPGRAM_API_KEY); it is never written to disk by this code.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ..audio import inspect_wav
from ..monitor import ResourceMonitor
from .base import SpeechEngine, Transcription

DEFAULT_HOST = "api.deepgram.com"
CHUNK_SECONDS = 0.1


def _query(config: dict[str, Any], streaming: bool, sample_rate: int) -> str:
    params: dict[str, str] = {
        "model": str(config.get("model", "nova-3")),
        "language": str(config.get("language", "nl")),
        "punctuate": "true",
        "smart_format": "true",
    }
    if streaming:
        params.update(
            {
                "encoding": "linear16",
                "sample_rate": str(sample_rate),
                "channels": "1",
                "interim_results": "true",
                "endpointing": str(int(config.get("endpointing_ms", 300))),
            }
        )
    return urllib.parse.urlencode(params)


def transcript_from_prerecorded(payload: dict[str, Any]) -> str:
    channels = payload.get("results", {}).get("channels", [])
    if not channels:
        return ""
    alternatives = channels[0].get("alternatives", [])
    return alternatives[0].get("transcript", "").strip() if alternatives else ""


def parse_stream_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """Turn one streaming 'Results' message into an event, or None."""
    if message.get("type") != "Results":
        return None
    alternatives = message.get("channel", {}).get("alternatives", [])
    text = alternatives[0].get("transcript", "").strip() if alternatives else ""
    if not text:
        return None
    start = float(message.get("start", 0.0))
    duration = float(message.get("duration", 0.0))
    return {
        "kind": "final" if message.get("is_final") else "partial",
        "text": text,
        "audio_end_seconds": start + duration,
    }


class DeepgramEngine(SpeechEngine):
    def __init__(self, name: str, config: dict[str, Any]) -> None:
        super().__init__(name, config)
        key_name = str(config.get("api_key_env", "DEEPGRAM_API_KEY"))
        self.api_key = os.environ.get(key_name, "").strip()
        if not self.api_key:
            raise RuntimeError(
                f"Geen Deepgram-sleutel: zet eerst de omgevingsvariabele {key_name}"
            )
        self.host = str(config.get("host", DEFAULT_HOST))

    def transcribe(self, audio_file: str | Path, near_live: bool = False) -> Transcription:
        audio = inspect_wav(audio_file)
        started = time.perf_counter()
        monitor = ResourceMonitor().start()
        events: list[dict[str, Any]] = []
        first_text: float | None = None
        try:
            if near_live:
                text, events = self._stream(audio, started)
                first_text = events[0]["at_seconds"] if events else None
            else:
                text = self._prerecorded(Path(audio.path))
                first_text = time.perf_counter() - started if text else None
            elapsed = time.perf_counter() - started
            stats = monitor.stop()
            return Transcription(
                engine=self.name,
                audio_file=str(audio.path),
                audio_seconds=audio.duration_seconds,
                transcript_raw=text,
                processing_seconds=elapsed,
                realtime_factor=elapsed / max(audio.duration_seconds, 1e-9),
                model_load_seconds=0.0,
                peak_rss_mb=stats.peak_rss_mb,
                cpu_average_percent=stats.cpu_average_percent,
                cpu_peak_percent=stats.cpu_peak_percent,
                first_text_seconds=first_text,
                final_text_seconds=elapsed,
                partial_events=events,
            )
        except Exception as exc:
            elapsed = time.perf_counter() - started
            stats = monitor.stop()
            return Transcription(
                engine=self.name,
                audio_file=str(audio.path),
                audio_seconds=audio.duration_seconds,
                transcript_raw="",
                processing_seconds=elapsed,
                realtime_factor=elapsed / max(audio.duration_seconds, 1e-9),
                model_load_seconds=0.0,
                peak_rss_mb=stats.peak_rss_mb,
                cpu_average_percent=stats.cpu_average_percent,
                cpu_peak_percent=stats.cpu_peak_percent,
                exit_status="error",
                partial_events=events,
                error=f"{type(exc).__name__}: {exc}",
            )

    def _prerecorded(self, path: Path) -> str:
        url = f"https://{self.host}/v1/listen?{_query(self.config, False, 16000)}"
        request = urllib.request.Request(
            url,
            data=path.read_bytes(),
            method="POST",
            headers={"Authorization": f"Token {self.api_key}", "Content-Type": "audio/wav"},
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"Deepgram gaf HTTP {exc.code}: {detail}") from exc
        return transcript_from_prerecorded(payload)

    def _stream(self, audio, started: float) -> tuple[str, list[dict[str, Any]]]:
        try:
            from websockets.sync.client import connect
        except ImportError as exc:
            raise RuntimeError("websockets ontbreekt; installeer requirements.txt") from exc

        url = f"wss://{self.host}/v1/listen?{_query(self.config, True, audio.sample_rate)}"
        events: list[dict[str, Any]] = []
        finals: list[str] = []
        stream_started: list[float] = []

        with connect(url, additional_headers={"Authorization": f"Token {self.api_key}"}) as ws:

            def receive() -> None:
                for raw in ws:
                    if isinstance(raw, bytes):
                        continue
                    event = parse_stream_message(json.loads(raw))
                    if event is None:
                        continue
                    now = time.perf_counter()
                    event["at_seconds"] = now - started
                    # Latency: arrival time minus when that speech ended in real time.
                    event["lag_seconds"] = (now - stream_started[0]) - event["audio_end_seconds"]
                    events.append(event)
                    if event["kind"] == "final":
                        finals.append(event["text"])

            receiver = threading.Thread(target=receive, daemon=True)
            chunk_bytes = int(audio.sample_rate * CHUNK_SECONDS) * 2
            stream_started.append(time.perf_counter())
            receiver.start()
            for index, offset in enumerate(range(0, len(audio.pcm16), chunk_bytes)):
                # Pace like a live microphone: a chunk exists once its audio has been spoken.
                due = stream_started[0] + (index + 1) * CHUNK_SECONDS
                time.sleep(max(0.0, due - time.perf_counter()))
                ws.send(audio.pcm16[offset : offset + chunk_bytes])
            ws.send(json.dumps({"type": "CloseStream"}))
            receiver.join(timeout=15)
        return " ".join(finals).strip(), events
