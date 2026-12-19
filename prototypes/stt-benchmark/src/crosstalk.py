"""Overspraakfilter voor meerdere DJI-zenders.

Een dasspeldmicrofoon vangt ook de stem van de buurman op, alleen zachter. Zonder
filter verschijnt dezelfde zin dan twee keer op het scherm, één keer in de
verkeerde kleur. Dit filter werkt in twee stappen en raakt de modelcode niet:

1. Vóór transcriptie (audio): een fragment waarvan een ander kanaal in dezelfde
   tijd ook spraak had en duidelijk luider was, is overspraak en gaat niet naar
   het model. Dat bespaart ook rekentijd.
2. Na transcriptie (tekst): als twee kanalen in overlappende tijd vrijwel
   dezelfde woorden opleveren, blijft alleen de tekst van het luidste kanaal staan.

Echte gelijktijdige spraak van twee mensen blijft staan: dan is ieder kanaal het
luidst voor de eigen spreker en verschilt de tekst.
"""

from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass, field
from difflib import SequenceMatcher


def power_to_db(power: float) -> float:
    return 10.0 * math.log10(max(float(power), 1e-14))


@dataclass
class SegmentEnergy:
    """Energie van één spraakfragment, vergeleken met de andere kanalen."""

    own_dbfs: float = -140.0
    other_dbfs: float = -140.0
    other_active_ratio: float = 0.0
    frames: int = 0

    @property
    def advantage_db(self) -> float:
        """Hoeveel dB dit kanaal luider was dan het luidste andere kanaal."""
        return self.own_dbfs - self.other_dbfs


class SegmentEnergyTracker:
    """Telt per spraakfragment het eigen en het andere vermogen op."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.own_power_sum = 0.0
        self.other_power_sum = 0.0
        self.other_active_frames = 0
        self.frames = 0

    def add(
        self,
        own_rms: float,
        other_rms: float,
        other_active: bool,
        frames: int,
    ) -> None:
        if frames <= 0:
            return
        self.own_power_sum += float(own_rms) ** 2 * frames
        self.other_power_sum += float(other_rms) ** 2 * frames
        if other_active:
            self.other_active_frames += frames
        self.frames += frames

    def snapshot(self) -> SegmentEnergy:
        if self.frames <= 0:
            return SegmentEnergy()
        return SegmentEnergy(
            own_dbfs=power_to_db(self.own_power_sum / self.frames),
            other_dbfs=power_to_db(self.other_power_sum / self.frames),
            other_active_ratio=self.other_active_frames / self.frames,
            frames=self.frames,
        )


def is_audio_bleed(
    energy: SegmentEnergy | None,
    margin_db: float = 6.0,
    min_other_active_ratio: float = 0.5,
) -> bool:
    """True als dit fragment vooral de stem van een ander kanaal is.

    Alleen als het andere kanaal in minstens de helft van de tijd ook spraak
    hoorde én duidelijk luider was. Dan staat de tekst al bij dat kanaal.
    """
    if energy is None or energy.frames <= 0:
        return False
    return (
        energy.other_active_ratio >= min_other_active_ratio
        and energy.advantage_db <= -abs(margin_db)
    )


_WORD = re.compile(r"[\wÀ-ÿ']+", re.UNICODE)


def words(text: str) -> list[str]:
    return [item.casefold() for item in _WORD.findall(text)]


def text_similarity(first: str, second: str) -> float:
    """Deel van de woorden van de kortste tekst dat ook in de andere staat.

    Overspraak levert vaak een stukje van dezelfde zin op, daarom wordt
    gemeten tegen de kortste tekst in plaats van tegen beide.
    """
    a, b = words(first), words(second)
    if not a or not b:
        return 0.0
    matcher = SequenceMatcher(a=a, b=b, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matched / min(len(a), len(b))


def coverage(text: str, other_text: str) -> float:
    """Deel van de woorden van `text` dat ook, in volgorde, in `other_text` staat."""
    a, b = words(text), words(other_text)
    if not a or not b:
        return 0.0
    matcher = SequenceMatcher(a=a, b=b, autojunk=False)
    return sum(block.size for block in matcher.get_matching_blocks()) / len(a)


def remove_copied_words(text: str, louder_text: str, min_run: int = 3) -> str:
    """Haal uit `text` de stukken van minstens `min_run` woorden op rij die ook
    in `louder_text` staan. Leestekens rond wat overblijft blijven staan.

    Voorbeeld: Jan zegt "Ik pak de taart" terwijl oma's "wil je nog koffie" in
    zijn microfoon lekt. Het model maakt er "Ik pak de taart wil je nog koffie"
    van; na deze stap staat er bij Jan alleen nog "Ik pak de taart".
    """
    tokens = list(_WORD.finditer(text))
    own = [match.group().casefold() for match in tokens]
    other = words(louder_text)
    if len(own) < min_run or len(other) < min_run:
        return text
    matcher = SequenceMatcher(a=own, b=other, autojunk=False)
    drop = [False] * len(own)
    for block in matcher.get_matching_blocks():
        if block.size >= min_run:
            for position in range(block.a, block.a + block.size):
                drop[position] = True
    if not any(drop):
        return text
    pieces: list[str] = []
    cursor = 0
    for index, match in enumerate(tokens):
        if drop[index]:
            pieces.append(text[cursor : match.start()])
            cursor = match.end()
    pieces.append(text[cursor:])
    cleaned = "".join(pieces)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"([,;:])(?:\s*[,;:.!?])+", r"\1", cleaned)
    cleaned = cleaned.strip(" ,;:")
    if not words(cleaned):
        return ""
    return cleaned[0].upper() + cleaned[1:]


@dataclass
class _Recent:
    message_id: int
    channel: int
    text: str
    started_at: float
    ended_at: float
    own_dbfs: float


@dataclass
class DedupDecision:
    keep_new: bool
    remove_ids: list[int] = field(default_factory=list)
    reason: str = ""
    # Set when only part of the sentence was a neighbour's words.
    trimmed_text: str | None = None


class TranscriptDeduplicator:
    """Houdt bij welke teksten net getoond zijn en vangt dubbele op."""

    def __init__(
        self,
        similarity_threshold: float = 0.6,
        overlap_slack_seconds: float = 0.6,
        history_seconds: float = 30.0,
    ) -> None:
        self.similarity_threshold = similarity_threshold
        self.overlap_slack_seconds = overlap_slack_seconds
        self.history_seconds = history_seconds
        self.recent: deque[_Recent] = deque()

    def _prune(self, now: float) -> None:
        while self.recent and now - self.recent[0].ended_at > self.history_seconds:
            self.recent.popleft()

    def _overlaps(self, item: _Recent, started_at: float, ended_at: float) -> bool:
        slack = self.overlap_slack_seconds
        return started_at <= item.ended_at + slack and item.started_at <= ended_at + slack

    def check(
        self,
        channel: int,
        text: str,
        started_at: float,
        ended_at: float,
        own_dbfs: float,
    ) -> DedupDecision:
        self._prune(ended_at)
        remove: list[int] = []
        trimmed = text
        for item in self.recent:
            if item.channel == channel:
                continue
            if not self._overlaps(item, started_at, ended_at):
                continue
            if own_dbfs > item.own_dbfs:
                # This channel is the real speaker: withdraw the softer copy,
                # but only if that message is mostly these same words.
                if coverage(item.text, trimmed) >= self.similarity_threshold:
                    remove.append(item.message_id)
                continue
            if coverage(trimmed, item.text) >= self.similarity_threshold:
                return DedupDecision(False, [], "dubbel, ander kanaal luider")
            # Not a copy as a whole, but a louder neighbour's phrase may sit
            # inside this sentence: cut only that phrase out.
            trimmed = remove_copied_words(trimmed, item.text)
            if not trimmed:
                return DedupDecision(False, [], "alleen woorden van een ander kanaal")
        return DedupDecision(
            True,
            remove,
            "vervangt zachtere kopie" if remove else "",
            trimmed if trimmed != text else None,
        )

    def remember(
        self,
        message_id: int,
        channel: int,
        text: str,
        started_at: float,
        ended_at: float,
        own_dbfs: float,
    ) -> None:
        self.recent.append(
            _Recent(message_id, channel, text, started_at, ended_at, own_dbfs)
        )

    def forget(self, message_ids: list[int]) -> None:
        if not message_ids:
            return
        drop = set(message_ids)
        self.recent = deque(item for item in self.recent if item.message_id not in drop)

    def clear(self) -> None:
        self.recent.clear()
