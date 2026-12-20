"""Samenvattingsmodus: een kortere versie van elke zin voor de tablet.

Alles gebeurt met vaste regels op deze computer (geen taalmodel, geen internet),
dus het is direct en verandert nooit de betekenis:

- opvulwoorden weg ("eh", "zeg maar", "weet je", "eigenlijk", "gewoon", ...);
- aanloopjes aan het begin van een zin weg ("Ja,", "Nou,", "Oké,", "Maar goed,");
- gestotter en herhaalde woorden weg ("ik ik ik" -> "ik");
- zinnetjes die alleen "ja", "oké", "hm" of "haha" zijn verdwijnen helemaal.

"Nee", "niet" en andere woorden die de betekenis dragen blijven altijd staan.
"""

from __future__ import annotations

import re

# Overal weg, als los woord of vaste woordgroep.
FILLER_PHRASES = [
    "weet je wel",
    "weet je",
    "zeg maar",
    "of zo",
    "en zo",
    "enzo",
    "eigenlijk",
    "gewoon",
    "ehm",
    "eh",
    "uhm",
    "uh",
    "um",
    "hmm",
    "hm",
    "mmm",
    "mm",
]

# Alleen weg aan het begin van een zin (daar zijn het aanloopjes).
LEADING_PHRASES = [
    "nou ja",
    "ja nee",
    "nee ja",
    "maar goed",
    "ja ja",
    "jaja",
    "ja",
    "nou",
    "oké",
    "okay",
    "ok",
    "oh",
    "ah",
    "kijk",
    "dus",
    "en",
]

# Een zin met alleen deze woorden is een knikje: niet tonen.
BACKCHANNEL = {
    "ja", "jaja", "jawel", "oké", "okay", "ok", "klopt", "precies", "inderdaad",
    "zeker", "mm", "mmm", "hm", "hmm", "haha", "hahaha", "ha", "ah", "oh", "nou",
    "goed", "prima", "top", "o", "eh", "ehm", "uh", "uhm", "um", "he", "hè",
}

_WORD = r"[\wÀ-ÿ'’-]"
_FILLER_RE = re.compile(
    r"(?<!" + _WORD + r")(?:" + "|".join(re.escape(p) for p in FILLER_PHRASES) + r")(?!" + _WORD + r")"
    r"[,]?",
    re.IGNORECASE,
)
_LEADING_RE = re.compile(
    r"^\s*(?:" + "|".join(re.escape(p) for p in LEADING_PHRASES) + r")(?!" + _WORD + r")\s*[,.!…]*\s*",
    re.IGNORECASE,
)
_REPEAT_RE = re.compile(r"\b(\w+(?:\s+\w+)?)(?:[\s,]+\1\b)+", re.IGNORECASE)
_SENTENCE_RE = re.compile(r"[^.!?…]+[.!?…]*")


def _tidy(text: str) -> str:
    text = re.sub(r"\s+([,.!?…])", r"\1", text)
    text = re.sub(r"([,])(?:\s*,)+", r"\1", text)
    text = re.sub(r",\s*([.!?…])", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip(" ,")


# "een gewoon huis" is geen opvulwoord: na deze woorden blijft het staan.
_KEEP_AFTER = {"een", "de", "het", "heel", "erg", "zo", "niet"}


def _remove_fillers(text: str) -> str:
    def drop(match: re.Match) -> str:
        before = re.findall(_WORD + "+", text[: match.start()].lower())
        if before and before[-1] in _KEEP_AFTER and match.group(0).lower().startswith(("gewoon", "eigenlijk")):
            return match.group(0)
        return " "

    return _tidy(_FILLER_RE.sub(drop, text))


def _is_backchannel(sentence: str) -> bool:
    words = re.findall(_WORD + "+", sentence.lower())
    return not words or all(word in BACKCHANNEL for word in words)


def _shorten_sentence(sentence: str) -> str:
    if _is_backchannel(sentence):
        return ""
    text = sentence.strip().lstrip("-–— ").strip()
    text = _remove_fillers(text)
    # Strip lead-ins one after the other ("Ja, nou, dus ...").
    for _ in range(4):
        shorter = _LEADING_RE.sub("", text, count=1)
        if shorter == text or not re.search(_WORD, shorter):
            break
        text = shorter
    text = _REPEAT_RE.sub(r"\1", text)
    text = _tidy(text)
    if _is_backchannel(text):
        return ""
    if text == _tidy(sentence.strip().lstrip("-–— ")):
        return text  # niets weggehaald: precies laten zoals het was
    return text[:1].upper() + text[1:]


def shorten(text: str) -> str:
    """Kortere versie van een zin; "" als er niets wezenlijks in staat."""
    if not text:
        return ""
    parts = [_shorten_sentence(s) for s in _SENTENCE_RE.findall(text)]
    return " ".join(part for part in parts if part)


def shorten_live(stable: str, tail: str) -> tuple[str, str]:
    """Hetzelfde voor live woorden; het staartje blijft klein geschreven waar het
    midden in een zin staat."""
    short_stable = shorten(stable)
    short_tail = _remove_fillers(tail or "")
    if not short_stable:
        short_tail = shorten(short_tail)
    return short_stable, short_tail
