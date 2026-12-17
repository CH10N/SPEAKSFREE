"""Several microphones at once: two DJI receivers, or a DJI plus cheap USB mics.

Every device has its own clock, so their blocks never arrive exactly together.
MultiCapture keeps a small buffer per device and hands the live app one block
with all channels side by side (device 1 first, then device 2, ...), so the rest
of the app sees one big multi-channel microphone.

- A device with another sample rate is resampled to the first device's rate.
- A device that falls behind (or stops) is filled with silence after a short
  wait, so one dead mic never freezes the others.
- A device that runs ahead (clock drift) has its oldest audio dropped, so the
  channels never drift apart by more than a fraction of a second.
- Each device can get a gain in dB, to bring a quiet cheap mic up to the DJI.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .raw_wasapi import RawStreamMetadata

MAX_LAG_SECONDS = 0.3
MAX_AHEAD_SECONDS = 1.0


def resample_block(block: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    """Linear resampling per channel; fine for speech going to a 16 kHz model."""
    if source_rate == target_rate or block.shape[0] == 0:
        return block
    frames = max(1, int(round(block.shape[0] * target_rate / source_rate)))
    old_positions = np.arange(block.shape[0])
    new_positions = np.linspace(0, block.shape[0] - 1, frames)
    return np.stack(
        [np.interp(new_positions, old_positions, block[:, channel]) for channel in range(block.shape[1])],
        axis=1,
    ).astype(np.float32)


@dataclass
class _Source:
    name: str
    capture: object
    gain: float
    channels: int = 0
    sample_rate: int = 0
    buffer: np.ndarray = field(default_factory=lambda: np.zeros((0, 0), dtype=np.float32))
    filled_frames: int = 0
    dropped_frames: int = 0


class MultiCapture:
    def __init__(
        self,
        factories: list[tuple[str, Callable[[Callable, Callable], object], float]],
        on_block: Callable[[np.ndarray], None],
        on_error: Callable[[str], None],
        block_ms: int = 50,
    ) -> None:
        """factories: (name, make(on_block, on_error) -> capture, gain_db) per device."""
        self.on_block = on_block
        self.on_error = on_error
        self.block_ms = block_ms
        self.lock = threading.Lock()
        self.sources: list[_Source] = []
        for name, make, gain_db in factories:
            source = _Source(name=name, capture=None, gain=float(10 ** (gain_db / 20)))
            source.capture = make(self._receiver(source), self._error(source))
            self.sources.append(source)
        self.sample_rate = 0
        self.block_frames = 0

    def _receiver(self, source: _Source):
        def receive(block: np.ndarray) -> None:
            self._push(source, block)
        return receive

    def _error(self, source: _Source):
        def error(message: str) -> None:
            self.on_error(f"{source.name}: {message}")
        return error

    def start(self) -> RawStreamMetadata:
        started: list[_Source] = []
        try:
            for source in self.sources:
                metadata = source.capture.start()
                source.channels = metadata.channels
                source.sample_rate = metadata.sample_rate
                source.buffer = np.zeros((0, metadata.channels), dtype=np.float32)
                started.append(source)
        except Exception:
            for source in started:
                source.capture.stop()
            raise
        self.sample_rate = self.sources[0].sample_rate
        self.block_frames = max(1, round(self.sample_rate * self.block_ms / 1000))
        return RawStreamMetadata(
            channels=sum(source.channels for source in self.sources),
            sample_rate=self.sample_rate,
        )

    def stop(self) -> None:
        for source in self.sources:
            try:
                source.capture.stop()
            except Exception:
                pass

    def devices(self) -> list[dict[str, object]]:
        return [
            {
                "name": source.name,
                "channels": source.channels,
                "sample_rate": source.sample_rate,
                "filled_frames": source.filled_frames,
                "dropped_frames": source.dropped_frames,
            }
            for source in self.sources
        ]

    def _push(self, source: _Source, block: np.ndarray) -> None:
        if self.sample_rate == 0:
            return  # still starting
        block = resample_block(block.astype(np.float32, copy=False), source.sample_rate, self.sample_rate)
        if source.gain != 1.0:
            block = np.clip(block * source.gain, -1.0, 1.0)
        ready: list[np.ndarray] = []
        with self.lock:
            source.buffer = np.concatenate([source.buffer, block])
            ahead_limit = int(self.sample_rate * MAX_AHEAD_SECONDS)
            if source.buffer.shape[0] > ahead_limit:
                extra = source.buffer.shape[0] - ahead_limit
                source.buffer = source.buffer[extra:]
                source.dropped_frames += extra
            lag_limit = int(self.sample_rate * MAX_LAG_SECONDS)
            while True:
                most = max(item.buffer.shape[0] for item in self.sources)
                if all(item.buffer.shape[0] >= self.block_frames for item in self.sources):
                    pass
                elif most >= self.block_frames + lag_limit:
                    # Someone is far behind or silent: give them silence.
                    for item in self.sources:
                        missing = self.block_frames - item.buffer.shape[0]
                        if missing > 0:
                            item.buffer = np.concatenate(
                                [item.buffer, np.zeros((missing, item.channels), dtype=np.float32)]
                            )
                            item.filled_frames += missing
                else:
                    break
                parts = []
                for item in self.sources:
                    parts.append(item.buffer[: self.block_frames])
                    item.buffer = item.buffer[self.block_frames:]
                ready.append(np.concatenate(parts, axis=1))
        for combined in ready:
            self.on_block(combined)


class SoundDeviceCapture:
    """An ordinary USB or built-in microphone through PortAudio (shared mode)."""

    def __init__(
        self,
        on_block: Callable[[np.ndarray], None],
        on_error: Callable[[str], None],
        device: int | str,
        block_ms: int = 50,
    ) -> None:
        self.on_block = on_block
        self.on_error = on_error
        self.device = device
        self.block_ms = block_ms
        self.stream = None

    def start(self) -> RawStreamMetadata:
        import sounddevice as sd

        info = sd.query_devices(self.device, "input")
        sample_rate = int(round(float(info["default_samplerate"])))
        channels = 1  # a cheap clip-on mic is one person

        def callback(indata, _frames, _time_info, status) -> None:
            self.on_block(indata[:, :channels].copy())

        self.stream = sd.InputStream(
            device=self.device,
            channels=channels,
            samplerate=sample_rate,
            dtype="float32",
            blocksize=max(1, round(sample_rate * self.block_ms / 1000)),
            callback=callback,
            finished_callback=lambda: self.on_error("microfoon gestopt") if self.stream is not None else None,
        )
        self.stream.start()
        return RawStreamMetadata(channels=channels, sample_rate=sample_rate)

    def stop(self) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.stop()
            stream.close()


def parse_extra_mic(spec: str) -> tuple[str, float]:
    """'HyperX' or 'HyperX@+6' -> (name, gain in dB)."""
    name, _sep, gain = spec.partition("@")
    try:
        return name.strip(), float(gain) if gain else 0.0
    except ValueError:
        return name.strip(), 0.0
