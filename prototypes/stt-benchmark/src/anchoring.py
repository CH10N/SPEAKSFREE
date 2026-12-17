"""Steady live words ("local agreement").

The grey live words are re-read every ~0.35 s, and every read can change words.
That makes long sentences hard to read. Here a word is locked once two reads
in a row agree on it (from the start of the sentence up to that word). Locked
words never change or move again; only the words after them stay grey and may
still change.

When the final sentence arrives, the locked words stay and only the rest is
taken from the final model, so the line on the tablet does not jump.
"""
from __future__ import annotations

import re
import unicodedata

_PUNCTUATION = re.compile(r"[^\w]+", re.UNICODE)


def normalize_word(word: str) -> str:
    value = unicodedata.normalize("NFKC", word).lower()
    return _PUNCTUATION.sub("", value)


def _same(first: str, second: str) -> bool:
    return normalize_word(first) == normalize_word(second)


def _locate_after(stable: list[str], words: list[str]) -> int | None:
    """Index in `words` right after where the locked words end, or None.

    First the simple case: the new read starts with the locked words. Otherwise
    look for the last two locked words (or the last one) inside the new read,
    so a changed word early on does not shift everything after it.
    """
    if not stable:
        return 0
    if len(words) >= len(stable) and all(_same(a, b) for a, b in zip(stable, words)):
        return len(stable)
    for size in (2, 1):
        if len(stable) < size:
            continue
        anchor = stable[-size:]
        for start in range(len(words) - size, -1, -1):
            if all(_same(a, b) for a, b in zip(anchor, words[start:start + size])):
                return start + size
    return None


class StableLine:
    """Live words of one sentence of one speaker."""

    def __init__(self) -> None:
        self.stable: list[str] = []
        self.previous_tail: list[str] = []

    def update(self, text: str) -> tuple[str, str]:
        """Feed a new read; returns (locked text, changeable tail)."""
        words = text.split()
        position = _locate_after(self.stable, words)
        if position is None:
            # The read no longer contains the locked words at all (a bad read):
            # keep what is locked and show nothing new for now.
            return " ".join(self.stable), " ".join(self.previous_tail)
        tail = words[position:]
        agreed = 0
        for old, new in zip(self.previous_tail, tail):
            if not _same(old, new):
                break
            agreed += 1
        self.stable.extend(tail[:agreed])
        self.previous_tail = tail[agreed:]
        return " ".join(self.stable), " ".join(self.previous_tail)

    def merge_final(self, final_text: str) -> str:
        """Final sentence for the tablet: keep locked words, take the rest from it."""
        if not self.stable:
            return final_text
        words = final_text.split()
        position = _locate_after(self.stable, words)
        if position is None:
            return final_text  # too different: the better model wins
        return " ".join(self.stable + words[position:])
