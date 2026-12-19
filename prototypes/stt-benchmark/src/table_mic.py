"""Tafelmicrofoon: één extra microfoon midden op tafel, naast de DJI-zenders.

Helemaal optioneel. Zonder tafelmicrofoon werkt alles zoals eerst.

Wat hij doet:

1. **Aanvullen.** Hij hoort iedereen, ook mensen zonder eigen zender (en oma).
   Van zijn geluid wordt alleen getoond wat géén persoonlijke microfoon al
   heeft laten zien: de stukken waarin een DJI-zin op het scherm kwam, worden
   eerst stilgezet. Wat overblijft verschijnt grijs onder "Tafel".
2. **Vangnet.** Valt een zender weg (leeg, uit bereik, niet gedragen), dan
   heeft die persoon geen tekst op een DJI, dus komt het via de tafel. Is de
   stem van die persoon geleerd (stemafdruk), dan staat de naam erbij.
3. **Buiten de overspraakvergelijking.** De tafelmicrofoon hoort iedereen even
   hard; hij telt dus niet mee als "buurman" bij het filter tussen de
   persoonlijke microfoons.

Om te weten welke DJI-zinnen getoond zijn, wacht een tafelzin even tot de
DJI-zinnen uit dezelfde tijd klaar zijn (hooguit een paar seconden).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

TABLE_NAME = "Tafel"
TABLE_COLOR = "#6b7280"  # grijs


@dataclass
class TableSettings:
    # Zo lang voor en na een getoonde DJI-zin wordt de tafel ook stilgezet.
    pad_seconds: float = 0.25
    # Zoveel hoorbare spraak moet er overblijven, anders vervalt de tafelzin.
    min_voiced_seconds: float = 0.6
    # Spraak = blok van 20 ms boven dit niveau (dBFS).
    voiced_dbfs: float = -45.0
    # Langer dan dit wacht een tafelzin niet op lopende DJI-zinnen.
    max_wait_seconds: float = 4.0


class TableMic:
    """Houdt bij wanneer persoonlijke microfoons tekst gaven en filtert de tafel."""

    def __init__(self, channel: int, sample_rate: int, settings: TableSettings | None = None) -> None:
        self.channel = int(channel)
        self.sample_rate = int(sample_rate)
        self.settings = settings or TableSettings()
        self.lock = threading.Lock()
        # (begin, eind) in time.time() van getoonde DJI-zinnen.
        self.shown: deque[tuple[float, float]] = deque(maxlen=400)
        self.waiting: list[tuple[float, object]] = []
        self.kept = 0
        self.dropped = 0
        self.named = 0

    # ---- DJI-zinnen bijhouden ---------------------------------------------------
    def remember_shown(self, started_at: float, ended_at: float) -> None:
        with self.lock:
            self.shown.append((float(started_at), float(ended_at)))

    # ---- wachten -------------------------------------------------------------
    def park(self, utterance) -> None:
        with self.lock:
            self.waiting.append((time.monotonic(), utterance))

    def ready(self, personal_busy: bool) -> list:
        """Tafelzinnen die nu verwerkt mogen worden.

        personal_busy: loopt er nog een DJI-zin (iemand praat of een zin wacht
        op het model)? Dan nog even wachten, tenzij het te lang duurt.
        """
        now = time.monotonic()
        with self.lock:
            go = [
                item for item in self.waiting
                if not personal_busy or now - item[0] >= self.settings.max_wait_seconds
            ]
            self.waiting = [item for item in self.waiting if item not in go]
        return [utterance for _parked, utterance in go]

    # ---- filteren ------------------------------------------------------------
    def keep_mask(self, started_at: float, samples: np.ndarray) -> np.ndarray:
        """True per sample waar géén DJI-zin getoond werd."""
        count = np.asarray(samples).reshape(-1).size
        mask = np.ones(count, dtype=bool)
        if count == 0:
            return mask
        pad = self.settings.pad_seconds
        with self.lock:
            spans = list(self.shown)
        for begin, end in spans:
            lo = int((begin - pad - started_at) * self.sample_rate)
            hi = int((end + pad - started_at) * self.sample_rate)
            lo, hi = max(0, lo), min(count, hi)
            if hi > lo:
                mask[lo:hi] = False
        return mask

    def voiced_seconds(self, samples: np.ndarray) -> float:
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        block = max(1, int(self.sample_rate * 0.02))
        frames = x.size // block
        if frames == 0:
            return 0.0
        rms = np.sqrt(np.mean(np.square(x[: frames * block].reshape(frames, block)), axis=1))
        voiced = 20 * np.log10(np.maximum(rms, 1e-9)) > self.settings.voiced_dbfs
        return float(voiced.sum()) * 0.02

    def filter(self, started_at: float, samples: np.ndarray) -> np.ndarray | None:
        """Tafelgeluid met de al getoonde DJI-stukken stilgezet, of None als er
        te weinig eigen spraak overblijft."""
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        mask = self.keep_mask(started_at, x)
        if not mask.any():
            with self.lock:
                self.dropped += 1
            return None
        # Zachte overgang van 20 ms, zodat er geen klikken ontstaan.
        fade = max(1, int(self.sample_rate * 0.02))
        gain = mask.astype(np.float32)
        if fade > 1 and not mask.all():
            kernel = np.ones(fade, dtype=np.float32) / fade
            padded = np.pad(gain, (fade // 2, fade - 1 - fade // 2), mode="edge")
            gain = np.convolve(padded, kernel, mode="valid")
        cleaned = x * gain
        if self.voiced_seconds(cleaned) < self.settings.min_voiced_seconds:
            with self.lock:
                self.dropped += 1
            return None
        with self.lock:
            self.kept += 1
        return cleaned

    def status(self) -> dict:
        with self.lock:
            return {
                "channel": self.channel + 1,
                "kept": self.kept,
                "dropped": self.dropped,
                "named": self.named,
                "waiting": len(self.waiting),
            }
