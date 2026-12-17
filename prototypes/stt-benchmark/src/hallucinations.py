"""Remove text Whisper makes up on silence or noise, and stuck repetition loops.

Whisper was trained on lots of subtitled television and YouTube. On silence,
breathing or clatter it then "hears" the credits of those subtitles, like
"Ondertiteling door ..." or "Bedankt voor het kijken". At a dinner table nobody
says those whole sentences, so a sentence that is only such a line is dropped.
Ordinary sentences that merely contain one of these words stay untouched.

Loops: sometimes the model repeats one phrase over and over ("en dan en dan en
dan en dan"). Three or more repeats in a row are folded back to one.
"""
from __future__ import annotations

import re

# Whole sentences that are almost always made up. Matched against a sentence
# in lower case, without punctuation at the ends.
_BLOCKED_SENTENCES = [
    r"(?:de )?ondertitel(?:ing|s|d)?(?: is| zijn| werd)?(?: gemaakt| verzorgd| ingediend| aangeleverd| gecontroleerd)?(?: door| van| met)\b.*",
    r"ondertiteling(?: tv| npo| omroep| nos| ntr)?\b.*",
    r"(?:nl )?ondertitels? (?:op|via) .*",
    r"(?:hartelijk |heel erg )?(?:bedankt|dank je wel|dank u wel|dankjewel|dankuwel) voor (?:het )?(?:kijken|luisteren|uw aandacht|jullie aandacht)(?: (?:naar|van) .*)?",
    r"(?:bedankt voor het kijken|bedankt voor het luisteren)(?: en)? (?:tot (?:de )?volgende (?:keer|video|week)|abonneer|like).*",
    r"(?:vergeet niet (?:te )?|vergeet niet om )?(?:abonneer|abonneren|like|liken|subscribe)(?: en (?:abonneer|abonneren|like|liken|deel|delen))*(?: op| je op| je| ons| mijn)?(?: (?:het |dit |mijn |ons )?kanaal)?.*",
    r"tot (?:de )?volgende (?:video|aflevering)\b.*",
    r"(?:zie|kijk) (?:de )?(?:link|beschrijving) (?:hieronder|in de beschrijving).*",
    r"(?:meer info|meer informatie) (?:op|via) (?:www\.)?\S+\.\S+.*",
    r"(?:https?://|www\.)\S+",
    r"\S+\.(?:nl|com|org|be|tv)(?:/\S*)?",
    r"amara\.org.*",
    r"(?:copyright|©).*",
    r"(?:muziek|applaus|gelach|stilte|geluid|lacht|zucht|hoest|onverstaanbaar)",
    r"tv gelderland.*",
]
_BLOCKED = [re.compile(rf"^{pattern}$") for pattern in _BLOCKED_SENTENCES]

# Bracketed sound labels like [muziek], (applaus), *gelach*, or music notes.
_SOUND_WORDS = r"(?:muziek|applaus|gelach|stilte|geluid|lacht|zucht|hoest|onverstaanbaar|music|applause|laughter|silence|blank_audio)"
_SOUND_LABEL = re.compile(r"\[\s*" + _SOUND_WORDS + r"[^\]]{0,30}\]|\((?:muziek|applaus|gelach|stilte|geluid|lacht|zucht|hoest|onverstaanbaar)[^)]{0,30}\)|\*[^*]{0,40}\*|[♪♫]+", re.IGNORECASE)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_EDGE_PUNCTUATION = " \t\"'“”‘’.,!?…:;-–—()"


def _normalize(sentence: str) -> str:
    return re.sub(r"\s+", " ", sentence.strip(_EDGE_PUNCTUATION).lower())


def is_made_up_sentence(sentence: str) -> bool:
    normalized = _normalize(sentence)
    if not normalized:
        return True  # only punctuation or a sound label
    return any(pattern.match(normalized) for pattern in _BLOCKED)


def collapse_loops(text: str) -> str:
    """Fold a phrase repeated 3+ times in a row back to one (single words: 5+ to 2)."""
    words = text.split()
    if len(words) < 3:
        return text
    keys = [word.strip(_EDGE_PUNCTUATION).lower() for word in words]
    output: list[str] = []
    output_keys: list[str] = []
    index = 0
    while index < len(words):
        folded = False
        for size in range(8, 0, -1):
            phrase = keys[index:index + size]
            if len(phrase) < size or not all(phrase):
                continue
            # "nee nee" is really "nee" repeated: let the smallest unit handle it.
            if any(size % unit == 0 and phrase == phrase[:unit] * (size // unit) for unit in range(1, size)):
                continue
            repeats = 1
            while keys[index + repeats * size:index + (repeats + 1) * size] == phrase:
                repeats += 1
            needed, keep = (5, 2) if size == 1 else (3, 1)
            if repeats >= needed:
                for copy in range(keep):
                    start = index + copy * size
                    output.extend(words[start:start + size])
                    output_keys.extend(keys[start:start + size])
                # Keep the punctuation of the last repeat (often the full stop).
                last = words[index + repeats * size - 1]
                if output and last[-1:] in ".!?…" and output[-1][-1:] not in ".!?…":
                    output[-1] = output[-1].rstrip(",;:") + last[-1]
                index += repeats * size
                folded = True
                break
        if not folded:
            output.append(words[index])
            output_keys.append(keys[index])
            index += 1
    return " ".join(output)


def remove_hallucinations(text: str) -> str:
    """Drop made-up sentences and sound labels, fold loops. Returns '' if nothing real is left."""
    text = _SOUND_LABEL.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    kept = [sentence for sentence in _SENTENCE_SPLIT.split(text) if not is_made_up_sentence(sentence)]
    return collapse_loops(" ".join(kept).strip())
