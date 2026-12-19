"""Overspraak per moment wegnemen, vóór spraakdetectie en vóór het model.

Het eerste filter (crosstalk.py) vergelijkt hele zinnen. Dat is te grof als
mensen dicht naast elkaar zitten: de stem van de buurman komt dan midden in je
eigen zin terecht, of opent een zin op jouw microfoon terwijl je zelf zwijgt.

Deze poort kijkt elke 10 ms opnieuw, per microfoon:

1. **Niveau.** Van elke andere microfoon wordt een omhullende bijgehouden die
   direct stijgt en langzaam zakt (langzamer dan de galm van een kamer). Is die
   omhullende veel luider dan deze microfoon, dan is wat deze microfoon hoort de
   buurman en geen eigen spraak.
2. **Gelijkenis.** Zit het niveauverschil in het twijfelgebied (mensen heel dicht
   bij elkaar, of een zachte naast een luide stem), dan wordt de golfvorm zelf
   vergeleken. Overspraak is hetzelfde geluid, een paar milliseconden later;
   eigen spraak lijkt niet op het andere kanaal.

Stukjes die overspraak zijn worden sterk gedempt (met een korte overgang, dus
zonder klikken). Wat overblijft gaat naar de spraakdetectie en het model. Praten
twee mensen echt tegelijk, dan is ieder op de eigen microfoon ongeveer even luid
als de ander en blijft alles staan.

Geen vertraging: de poort werkt blok voor blok op het lopende geluid.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class BleedGateSettings:
    frame_ms: float = 10.0
    # Verschil waarboven het zeker overspraak is, zonder verdere controle.
    sure_margin_db: float = 8.0
    # Vanaf dit verschil wordt de golfvorm vergeleken.
    doubt_margin_db: float = 1.0
    # Genormaliseerde kruiscorrelatie waarboven het hetzelfde geluid is. Hoe
    # kleiner het niveauverschil, hoe meer gelijkenis nodig is: van
    # `similarity_strict` bij de twijfelgrens tot `similarity_loose` vlak
    # onder de zekere grens.
    similarity_strict: float = 0.75
    similarity_loose: float = 0.4
    max_lag_ms: float = 12.0
    similarity_window_ms: float = 30.0
    # Omhullende van het andere kanaal: zakt langzamer dan kamergalm.
    release_db_per_second: float = 60.0
    # Onder dit niveau telt een ander kanaal niet als spreker.
    floor_dbfs: float = -50.0
    attenuation_db: float = -40.0
    analysis_rate: int = 8000


def _db(power: np.ndarray | float) -> np.ndarray | float:
    return 10.0 * np.log10(np.maximum(power, 1e-14))


def peak_similarity(own: np.ndarray, other: np.ndarray, max_lag: int) -> float:
    """Hoogste genormaliseerde kruiscorrelatie van `own` met een verschoven `other`.

    `other` moet aan beide kanten `max_lag` samples langer zijn dan `own`.
    """
    own = own - own.mean()
    energy_own = float(np.dot(own, own))
    if energy_own <= 1e-12:
        return 0.0
    correlation = np.correlate(other, own, mode="valid")
    squares = np.concatenate(([0.0], np.cumsum(np.square(other, dtype=np.float64))))
    window_energy = squares[own.size :] - squares[: -own.size]
    normaliser = np.sqrt(np.maximum(window_energy * energy_own, 1e-18))
    return float(np.max(np.abs(correlation) / normaliser))


class BleedGate:
    """Dempt per kanaal de momenten die alleen de stem van een ander kanaal zijn."""

    def __init__(
        self,
        channels: int,
        sample_rate: int,
        settings: BleedGateSettings | None = None,
    ) -> None:
        self.channels = channels
        self.sample_rate = sample_rate
        self.settings = settings or BleedGateSettings()
        s = self.settings
        self.frame = max(1, int(round(sample_rate * s.frame_ms / 1000.0)))
        self.decimation = max(1, int(sample_rate // s.analysis_rate))
        self.analysis_rate = sample_rate / self.decimation
        self.max_lag = max(1, int(round(self.analysis_rate * s.max_lag_ms / 1000.0)))
        self.window = max(8, int(round(self.analysis_rate * s.similarity_window_ms / 1000.0)))
        self.lead = max(1, self.max_lag // 4)
        # Analysis history: enough for one window plus lag on both sides.
        self.history_length = self.window + 2 * self.max_lag
        self.history = np.zeros((self.history_length, channels), dtype=np.float32)
        self.envelope_db = np.full(channels, -140.0)
        self.previous_power = np.full(channels, 1e-14)
        self.gain = np.ones(channels, dtype=np.float32)
        self.pending = np.zeros((0, channels), dtype=np.float32)
        self.frames_total = np.zeros(channels, dtype=np.int64)
        self.frames_muted = np.zeros(channels, dtype=np.int64)
        self.recent_muted = np.zeros(channels)  # slow average for the status page

    # -- configuration -----------------------------------------------------
    def set_strength(self, sure_margin_db: float) -> None:
        """Lower = stricter. The doubt zone always starts 1 dB above equal."""
        self.settings.sure_margin_db = float(max(3.0, min(20.0, sure_margin_db)))

    # -- processing --------------------------------------------------------
    def _decimate(self, frame: np.ndarray) -> np.ndarray:
        if self.decimation == 1:
            return frame
        usable = (frame.shape[0] // self.decimation) * self.decimation
        if usable == 0:
            return frame[:0]
        return frame[:usable].reshape(-1, self.decimation, frame.shape[1]).mean(axis=1)

    def _classify(self, power: np.ndarray) -> np.ndarray:
        """True per channel where this frame is another channel's voice."""
        s = self.settings
        # Two-frame mean: steadier than one 10 ms frame, still fast.
        level_db = _db(0.5 * (power + self.previous_power))
        bleed = np.zeros(self.channels, dtype=bool)
        for index in range(self.channels):
            worst_gap = -np.inf
            loudest = -1
            for other in range(self.channels):
                if other == index or self.envelope_db[other] < s.floor_dbfs:
                    continue
                gap = self.envelope_db[other] - level_db[index]
                if gap > worst_gap:
                    worst_gap, loudest = gap, other
            if loudest < 0:
                continue
            if worst_gap >= s.sure_margin_db:
                bleed[index] = True
            elif worst_gap >= s.doubt_margin_db:
                # Own window sits near the newest audio; the other channel is
                # searched mostly earlier in time (sound reaches the far mic later).
                start = self.history_length - self.window - self.lead
                own = self.history[start : start + self.window, index]
                other_signal = self.history[:, loudest]
                position = (worst_gap - s.doubt_margin_db) / max(
                    1e-6, s.sure_margin_db - s.doubt_margin_db
                )
                needed = s.similarity_strict - position * (
                    s.similarity_strict - s.similarity_loose
                )
                if peak_similarity(own, other_signal, self.max_lag) >= needed:
                    bleed[index] = True
        return bleed

    def _process_frame(self, frame: np.ndarray) -> np.ndarray:
        s = self.settings
        power = np.mean(np.square(frame, dtype=np.float64), axis=0)

        analysis = self._decimate(frame)
        if analysis.shape[0]:
            keep = self.history_length - analysis.shape[0]
            if keep > 0:
                self.history = np.concatenate((self.history[-keep:], analysis))
            else:
                self.history = analysis[-self.history_length :].copy()

        bleed = self._classify(power)

        # Envelope after the decision, so a channel is compared with what the
        # others did up to now. A channel that is itself bleed does not raise
        # its envelope: an echo must not silence a third microphone.
        release = s.release_db_per_second * frame.shape[0] / self.sample_rate
        frame_db = _db(power)
        self.envelope_db = np.where(
            bleed,
            self.envelope_db - release,
            np.maximum(frame_db, self.envelope_db - release),
        )
        self.previous_power = power

        target = np.where(bleed, 10.0 ** (s.attenuation_db / 20.0), 1.0).astype(np.float32)
        ramp = np.linspace(0.0, 1.0, frame.shape[0], endpoint=False, dtype=np.float32)[:, None]
        gains = self.gain[None, :] + (target - self.gain)[None, :] * ramp
        self.gain = target

        self.frames_total += 1
        self.frames_muted += bleed
        self.recent_muted = 0.98 * self.recent_muted + 0.02 * bleed
        return frame * gains

    def process(self, block: np.ndarray) -> np.ndarray:
        """Geef het blok terug met overspraak gedempt. Zelfde vorm als de invoer."""
        data = np.asarray(block, dtype=np.float32)
        if data.ndim == 1:
            data = data[:, None]
        if data.shape[1] != self.channels:
            raise ValueError("Aantal kanalen klopt niet met de poort")
        if self.channels < 2:
            return data.copy()
        output = np.empty_like(data)
        for start in range(0, data.shape[0], self.frame):
            frame = data[start : start + self.frame]
            output[start : start + frame.shape[0]] = self._process_frame(frame)
        return output

    def muted_share(self) -> list[float]:
        """Deel van de laatste seconden dat per kanaal als overspraak is gedempt."""
        return [round(float(value), 3) for value in self.recent_muted]
