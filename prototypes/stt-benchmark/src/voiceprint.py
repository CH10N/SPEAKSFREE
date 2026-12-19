"""Stemafdrukken: tekst op een microfoon alleen tonen als de stem bij de eigenaar past.

Een dasspeldmicrofoon hoort ook de buurman. Het overspraakfilter (crosstalk.py)
kijkt naar geluidssterkte; dit filter kijkt naar *wie* er praat:

1. Inschrijven: iedere spreker praat ongeveer 10 seconden in de eigen microfoon.
   Daaruit maakt een klein lokaal model (WeSpeaker ResNet34, ONNX, CPU) een
   stemafdruk: 256 getallen. Er wordt geen audio bewaard, alleen die getallen,
   in config/voiceprints.local.json (niet in git).
2. Controleren: van ieder spraakfragment op een ingeschreven microfoon maakt het
   model ook een afdruk. Lijkt die duidelijk meer op een andere ingeschreven
   spreker dan op de eigenaar, of helemaal niet op de eigenaar, dan is het
   overspraak en verdwijnt het fragment vóór de spraakherkenning.

Bij twijfel blijft de tekst staan: een gemiste zin is erger dan een dubbele.
Alles draait lokaal; het model staat in models/speaker/.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .paths import dump_json, load_json, project_path

SAMPLE_RATE = 16000
DEFAULT_MODEL = "models/speaker/wespeaker_en_voxceleb_resnet34_LM.onnx"
MODEL_SHA256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx"
)
VOICEPRINTS_FILE = "config/voiceprints.local.json"

# Inschrijving: zoveel seconden spraak van de eigenaar verzamelen.
ENROLL_SECONDS = 10.0
ENROLL_TIMEOUT_SECONDS = 90.0
# Stukken waarin de inschrijving wordt gehakt; korte stukken lijken meer op
# de korte zinnen aan tafel dan één lange opname.
ENROLL_CHUNK_SECONDS = 2.0


def normalize(vector: np.ndarray) -> np.ndarray:
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0 else vector


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(normalize(a), normalize(b)))


class SpeakerEmbedder:
    """Lokaal stemmodel (sherpa-onnx). Thread-safe; ~20 ms per fragment op de CPU."""

    def __init__(self, model_path: str | Path = DEFAULT_MODEL, threads: int = 4) -> None:
        import sherpa_onnx

        path = project_path(model_path)
        if not path.exists():
            raise FileNotFoundError(
                f"Stemmodel ontbreekt: {path}. Download {MODEL_URL} naar models/speaker/."
            )
        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(path), num_threads=threads, provider="cpu"
        )
        if not config.validate():
            raise RuntimeError(f"Stemmodel ongeldig: {path}")
        self.extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        self.dim = int(self.extractor.dim)
        self.lock = threading.Lock()

    def embed(self, samples_16k: np.ndarray) -> np.ndarray:
        samples = np.ascontiguousarray(samples_16k, dtype=np.float32).reshape(-1)
        with self.lock:
            stream = self.extractor.create_stream()
            stream.accept_waveform(sample_rate=SAMPLE_RATE, waveform=samples)
            stream.input_finished()
            if not self.extractor.is_ready(stream):
                raise ValueError("Fragment te kort voor een stemafdruk")
            return normalize(np.array(self.extractor.compute(stream)))


def enrollment_print(embedder, samples_16k: np.ndarray) -> np.ndarray:
    """Stemafdruk uit ~10 s spraak: gemiddelde van afdrukken van korte stukken."""
    chunk = int(ENROLL_CHUNK_SECONDS * SAMPLE_RATE)
    samples = np.asarray(samples_16k, dtype=np.float32).reshape(-1)
    prints = []
    for start in range(0, max(1, samples.size - chunk // 2), chunk):
        piece = samples[start : start + chunk]
        if piece.size >= chunk // 2:
            prints.append(embedder.embed(piece))
    prints.append(embedder.embed(samples))
    return normalize(np.mean(prints, axis=0))


@dataclass
class VoiceCheck:
    """Oordeel van de stem alleen. verdict: own | mixed | other | unknown | doubt | skip.

    mixed: een lang fragment waarin de eigenaar én een ander praten. keep_mask
    (per sample, 16 kHz) zegt welke stukken van de eigenaar zijn; de rest wordt
    stilgezet voordat Whisper het hoort.
    """

    verdict: str
    reason: str
    own_score: float | None = None
    other_channel: int | None = None
    other_score: float | None = None
    keep_mask: np.ndarray | None = None
    # Welke van de (hooguit 2) eigen stemmen het best past, en met hoeveel verschil.
    own_index: int | None = None
    own_margin: float | None = None


@dataclass
class VoiceprintSettings:
    # Lijkt het fragment minstens zoveel op de eigenaar, dan is het de eigenaar.
    accept: float = 0.45
    # Lijkt het fragment zo weinig op de eigenaar, dan is het iemand anders.
    reject: float = 0.20
    # ...of lijkt het zoveel meer op een andere ingeschreven spreker.
    margin: float = 0.10
    # Korter dan dit is een afdruk te onbetrouwbaar: dan beslist de luidheid.
    min_seconds: float = 0.8
    # Was deze zender zoveel dB luider dan alle andere, dan zat de spreker echt
    # bij deze microfoon (bv. iemand zonder eigen zender): tekst blijft staan.
    loud_override_db: float = 10.0
    # Lange fragmenten worden in stukjes beoordeeld (praten mensen door elkaar,
    # dan wordt alleen het stuk van de buurman stilgezet).
    window_seconds: float = 1.5
    hop_seconds: float = 0.75
    windowed_from_seconds: float = 3.0
    # Zo lang moet een vreemd stuk minstens zijn om stil te zetten.
    min_mute_seconds: float = 1.0
    # Zoveel eigen spraak moet overblijven, anders gaat het hele fragment weg.
    min_keep_seconds: float = 0.6


def decide(
    channel: int,
    fragment: np.ndarray,
    prints: dict[int, list[np.ndarray]],
    settings: VoiceprintSettings,
) -> VoiceCheck:
    """Past dit fragment bij de eigenaar(s) van de microfoon? Pure functie.

    Een microfoon kan twee eigenaren hebben (stelletje dat een zender deelt);
    dan telt de best passende.
    """
    own_voices = prints.get(channel) or []
    if not own_voices:
        return VoiceCheck("skip", "niet ingeschreven")
    own_scores = [cosine(fragment, voice) for voice in own_voices]
    own_index = int(np.argmax(own_scores))
    own_score = own_scores[own_index]
    ordered = sorted(own_scores, reverse=True)
    own_margin = ordered[0] - ordered[1] if len(ordered) > 1 else None
    other_channel, other_score = None, None
    for other, voices in prints.items():
        if other == channel:
            continue
        for voice in voices:
            score = cosine(fragment, voice)
            if other_score is None or score > other_score:
                other_channel, other_score = other, score
    check = VoiceCheck(
        "own", "eigen stem", own_score, other_channel, other_score,
        own_index=own_index, own_margin=own_margin,
    )
    beaten = other_score is not None and other_score >= own_score + settings.margin
    if beaten and other_score >= settings.reject:
        check.verdict, check.reason = "other", "stem van een ander"
    elif own_score >= settings.accept:
        pass
    elif own_score < settings.reject:
        check.verdict, check.reason = "unknown", "onbekende stem"
    else:
        check.verdict, check.reason = "doubt", "twijfel"
    return check


FOREIGN = ("other", "unknown")


def analyze_segment(
    embed: Callable[[np.ndarray], np.ndarray],
    channel: int,
    samples_16k: np.ndarray,
    prints: dict[int, list[np.ndarray]],
    settings: VoiceprintSettings,
) -> VoiceCheck:
    """Stemoordeel voor een heel fragment.

    Kort fragment: één afdruk. Lang fragment: stukjes van 1,5 s. Zijn alle
    stukjes van een ander, dan is het overspraak. Zitten er stukjes van de
    eigenaar tussen, dan blijft het fragment (verdict mixed) en worden alleen de
    vreemde stukken stilgezet.
    """
    x = np.asarray(samples_16k, dtype=np.float32).reshape(-1)
    if x.size < settings.windowed_from_seconds * SAMPLE_RATE:
        return decide(channel, embed(x), prints, settings)
    win = int(settings.window_seconds * SAMPLE_RATE)
    hop = int(settings.hop_seconds * SAMPLE_RATE)
    starts = list(range(0, max(1, x.size - win + 1), hop))
    if starts[-1] + win < x.size:
        starts.append(x.size - win)
    votes = np.zeros(x.size, dtype=np.float32)
    verdicts = []
    prints_seen = []
    for start in starts:
        piece = x[start : start + win]
        # Stille stukjes (pauze in de zin) tellen niet mee.
        if float(np.sqrt(np.mean(piece**2))) < 10 ** (-50 / 20):
            continue
        piece_print = embed(piece)
        prints_seen.append(piece_print)
        check = decide(channel, piece_print, prints, settings)
        verdicts.append(check.verdict)
        # Het midden van het stukje (één hop breed) krijgt de stem.
        lo = start + (win - hop) // 2
        hi = min(x.size, lo + hop)
        if start == starts[0]:
            lo = 0
        if start == starts[-1]:
            hi = x.size
        weight = 1.0 if check.verdict in ("own", "doubt") else -1.0
        votes[lo:hi] += weight
    if not verdicts:
        return decide(channel, embed(x), prints, settings)
    # Afdruk van het hele fragment = gemiddelde van de stukjes (scheelt rekenen).
    whole = decide(channel, normalize(np.mean(prints_seen, axis=0)), prints, settings)
    foreign = sum(v in FOREIGN for v in verdicts)
    if foreign == 0:
        if whole.verdict in FOREIGN:
            # Hele fragment zegt "ander", stukjes niet: twijfel.
            whole.verdict, whole.reason = "doubt", "twijfel"
        return whole
    if foreign == len(verdicts):
        if whole.verdict not in FOREIGN:
            whole.verdict, whole.reason = "other", "stem van een ander"
        return whole
    # Gemengd: vreemde stukken (negatieve stem) stilzetten, maar alleen als ze
    # lang genoeg zijn; korte twijfelstukjes blijven gewoon staan.
    mask = votes >= 0
    min_mute = int(settings.min_mute_seconds * SAMPLE_RATE)
    index = 0
    while index < x.size:
        if mask[index]:
            index += 1
            continue
        end = index
        while end < x.size and not mask[end]:
            end += 1
        if end - index < min_mute:
            mask[index:end] = True
        index = end
    kept = int(mask.sum())
    if kept < settings.min_keep_seconds * SAMPLE_RATE:
        whole.verdict, whole.reason = "other", "stem van een ander"
        return whole
    if kept == x.size:
        whole.verdict, whole.reason = "own", "eigen stem"
        return whole
    whole.verdict, whole.reason = "mixed", "eigen stem, buurman stilgezet"
    whole.keep_mask = mask
    return whole


def apply_mask(samples: np.ndarray, mask_16k: np.ndarray, fade_ms: float = 30.0) -> np.ndarray:
    """Zet de vreemde stukken stil (zachte overgang), in de samplerate van de app."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    positions = np.linspace(0, mask_16k.size - 1, samples.size).round().astype(int)
    gain = mask_16k[positions].astype(np.float32)
    fade = max(1, int(samples.size / max(1, mask_16k.size) * SAMPLE_RATE * fade_ms / 1000))
    if fade > 1:
        kernel = np.ones(fade, dtype=np.float32) / fade
        padded = np.pad(gain, (fade // 2, fade - 1 - fade // 2), mode="edge")
        gain = np.convolve(padded, kernel, mode="valid")
    return samples * gain


@dataclass
class FusedDecision:
    keep: bool
    reason: str
    voice: VoiceCheck | None = None
    # Bij een gemengd fragment: de audio met de buurman stilgezet.
    samples: np.ndarray | None = None


def fuse(
    voice: VoiceCheck | None,
    energy_says_bleed: bool,
    advantage_db: float | None,
    settings: VoiceprintSettings,
) -> FusedDecision:
    """Stem en luidheid samen.

    - Duidelijk de eigen stem: altijd houden, ook als de buurman luider was
      (zachte prater die door een harde buurman heen praat).
    - Stem van een ander of onbekend: weg, tenzij deze zender veel luider was
      dan alle andere (dan zat die stem echt bij deze microfoon).
    - Twijfel, te kort of geen afdruk: de luidheid beslist, zoals zonder afdruk.
    """
    if voice is None or voice.verdict in ("skip", "doubt"):
        reason = voice.reason if voice else "geen stemcheck"
        return FusedDecision(not energy_says_bleed, f"luidheid ({reason})", voice)
    if voice.verdict in ("own", "mixed"):
        return FusedDecision(True, voice.reason, voice)
    if advantage_db is not None and advantage_db >= settings.loud_override_db:
        return FusedDecision(True, f"{voice.reason}, maar veel luider", voice)
    return FusedDecision(False, voice.reason, voice)


@dataclass
class Enrollment:
    channel: int
    started: float
    add: bool = False
    blocks: list[np.ndarray] = field(default_factory=list)
    frames: int = 0
    state: str = "luistert"  # luistert -> rekent -> klaar | mislukt
    error: str | None = None


# Hoeveel stemmen een microfoon kan hebben (stelletje dat een zender deelt).
MAX_VOICES_PER_MIC = 2


class VoiceprintFilter:
    """Houdt de afdrukken per microfoon bij en beoordeelt fragmenten.

    Het stemmodel laadt pas bij de eerste inschrijving of controle, zodat de app
    ook zonder model (of met de schakelaar uit) gewoon start.
    """

    def __init__(
        self,
        sample_rate: int,
        enabled: bool = True,
        embedder_factory: Callable[[], Any] | None = None,
        store_path: str | None = VOICEPRINTS_FILE,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.enabled = bool(enabled)
        self.settings = VoiceprintSettings()
        self.store_path = store_path
        self._embedder_factory = embedder_factory or SpeakerEmbedder
        self._embedder = None
        self.model_error: str | None = None
        self.lock = threading.RLock()
        self.prints: dict[int, list[np.ndarray]] = {}
        self.names: dict[int, list[str]] = {}
        self.enrollments: dict[int, Enrollment] = {}
        self._pending_name: dict[int, str] = {}
        self.dropped = 0
        self.rescued = 0
        self.muted = 0
        self.checked = 0
        self.last_checks: dict[int, VoiceCheck] = {}
        # Oordeel per lopend fragment (kanaal, volgnummer) voor de live woorden.
        self.segment_verdicts: dict[tuple[int, int], bool] = {}
        self._load()

    # ---- opslag -------------------------------------------------------------
    def _load(self) -> None:
        if not self.store_path:
            return
        try:
            data = load_json(self.store_path)
        except (FileNotFoundError, ValueError):
            return
        if "enabled" in data:
            self.enabled = bool(data["enabled"])
        for key, item in (data.get("channels") or {}).items():
            try:
                voices = [
                    normalize(np.array(voice["print"], dtype=np.float32))
                    for voice in item["voices"]
                ]
                names = [str(voice.get("name", "")) for voice in item["voices"]]
            except (KeyError, TypeError, ValueError):
                continue
            if voices:
                self.prints[int(key)] = voices[:MAX_VOICES_PER_MIC]
                self.names[int(key)] = names[:MAX_VOICES_PER_MIC]

    def _save(self) -> None:
        if not self.store_path:
            return
        dump_json(
            self.store_path,
            {
                "note": "Stemafdrukken per microfoon (alleen getallen, geen audio).",
                "enabled": self.enabled,
                "model": Path(DEFAULT_MODEL).name,
                "channels": {
                    str(channel): {
                        "voices": [
                            {
                                "name": (self.names.get(channel) or [""] * len(voices))[i],
                                "print": [round(float(x), 6) for x in voice],
                            }
                            for i, voice in enumerate(voices)
                        ]
                    }
                    for channel, voices in sorted(self.prints.items())
                },
            },
        )

    def forget(self, channel: int) -> None:
        with self.lock:
            self.prints.pop(channel, None)
            self.names.pop(channel, None)
            self.enrollments.pop(channel, None)
            self.last_checks.pop(channel, None)
            self._save()

    def set_enabled(self, enabled: bool) -> None:
        with self.lock:
            self.enabled = bool(enabled)
            self._save()

    # ---- model --------------------------------------------------------------
    def embedder(self):
        with self.lock:
            if self._embedder is None and self.model_error is None:
                try:
                    self._embedder = self._embedder_factory()
                except Exception as exc:  # model ontbreekt: filter doet dan niets
                    self.model_error = f"{type(exc).__name__}: {exc}"
            return self._embedder

    def _to_16k(self, samples: np.ndarray) -> np.ndarray:
        samples = np.asarray(samples, dtype=np.float32).reshape(-1)
        if self.sample_rate == SAMPLE_RATE or samples.size == 0:
            return samples
        count = max(1, int(round(samples.size * SAMPLE_RATE / self.sample_rate)))
        positions = np.linspace(0, samples.size - 1, count)
        return np.interp(positions, np.arange(samples.size), samples).astype(np.float32)

    # ---- inschrijven --------------------------------------------------------
    def start_enrollment(self, channel: int, name: str = "", add: bool = False) -> None:
        with self.lock:
            self.enrollments[channel] = Enrollment(channel, time.monotonic(), add=add)
            self._pending_name[channel] = name
        # Model alvast laden zodat het rekenen straks direct kan.
        threading.Thread(target=self.embedder, daemon=True).start()

    def cancel_enrollment(self, channel: int) -> None:
        with self.lock:
            self.enrollments.pop(channel, None)

    def is_enrolling(self, channel: int) -> bool:
        with self.lock:
            job = self.enrollments.get(channel)
            return job is not None and job.state == "luistert"

    def feed_enrollment(self, channel: int, block: np.ndarray, loudest: bool) -> None:
        """Audioblok van de microfoon terwijl er spraak is. Alleen spraak waarbij
        deze zender de luidste is telt mee, zodat de buurman niet per ongeluk
        wordt ingeschreven."""
        with self.lock:
            job = self.enrollments.get(channel)
            if job is None or job.state != "luistert":
                return
            if time.monotonic() - job.started > ENROLL_TIMEOUT_SECONDS:
                job.state = "mislukt"
                job.error = "Te weinig spraak gehoord. Probeer het nog eens."
                return
            if loudest:
                job.blocks.append(np.array(block, dtype=np.float32).reshape(-1))
                job.frames += int(np.asarray(block).reshape(-1).size)
            if job.frames < ENROLL_SECONDS * self.sample_rate:
                return
            job.state = "rekent"
            samples = np.concatenate(job.blocks)
            job.blocks = []
            name = self._pending_name.get(channel, "")
            add = job.add
        threading.Thread(
            target=self._finish_enrollment, args=(channel, samples, name, add), daemon=True
        ).start()

    def enroll_samples(
        self, channel: int, samples: np.ndarray, name: str = "", add: bool = False
    ) -> None:
        """Inschrijven uit opgenomen spraak (ook gebruikt door tests)."""
        embedder = self.embedder()
        if embedder is None:
            raise RuntimeError(self.model_error or "Stemmodel niet beschikbaar")
        voice = enrollment_print(embedder, self._to_16k(samples))
        with self.lock:
            voices = self.prints.get(channel, []) if add else []
            names = self.names.get(channel, []) if add else []
            voices = (voices + [voice])[-MAX_VOICES_PER_MIC:]
            names = (names + [name])[-MAX_VOICES_PER_MIC:]
            self.prints[channel] = voices
            self.names[channel] = names
            self._save()

    def _finish_enrollment(
        self, channel: int, samples: np.ndarray, name: str, add: bool
    ) -> None:
        try:
            self.enroll_samples(channel, samples, name, add)
            state, error = "klaar", None
        except Exception as exc:
            state, error = "mislukt", f"{type(exc).__name__}: {exc}"
        with self.lock:
            job = self.enrollments.get(channel)
            if job is not None:
                job.state, job.error = state, error

    # ---- controleren --------------------------------------------------------
    def active_for(self, channel: int) -> bool:
        with self.lock:
            return self.enabled and bool(self.prints.get(channel))

    def check(self, channel: int, samples: np.ndarray, windowed: bool = True) -> VoiceCheck:
        """Stemoordeel voor een fragment (in de samplerate van de app)."""
        with self.lock:
            if not self.enabled:
                return VoiceCheck("skip", "uit")
            if not self.prints.get(channel):
                return VoiceCheck("skip", "niet ingeschreven")
            prints = {key: list(value) for key, value in self.prints.items()}
            settings = self.settings
        seconds = np.asarray(samples).reshape(-1).size / self.sample_rate
        if seconds < settings.min_seconds:
            return VoiceCheck("skip", "te kort")
        embedder = self.embedder()
        if embedder is None:
            return VoiceCheck("skip", "geen model")
        try:
            x16 = self._to_16k(samples)
            if windowed:
                result = analyze_segment(embedder.embed, channel, x16, prints, settings)
            else:
                result = decide(channel, embedder.embed(x16), prints, settings)
        except Exception:
            return VoiceCheck("skip", "geen afdruk")
        with self.lock:
            self.checked += 1
            self.last_checks[channel] = result
        return result

    def speaker_name(self, channel: int, voice: VoiceCheck | None) -> str | None:
        """Bij een gedeelde zender: de naam van wie het was, als dat duidelijk is."""
        if voice is None or voice.verdict not in ("own", "mixed"):
            return None
        if voice.own_index is None or voice.own_margin is None:
            return None
        if voice.own_margin < self.settings.margin:
            return None
        with self.lock:
            names = self.names.get(channel) or []
        if len(names) < 2 or not names[voice.own_index]:
            return None
        return names[voice.own_index]

    def identify(self, samples: np.ndarray) -> tuple[int, str] | None:
        """Wie is dit? Voor de tafelmicrofoon: (zender, naam) van de best passende
        geleerde stem, alleen als die duidelijk past en duidelijk beter dan de
        rest. Anders None (dan blijft het gewoon "Tafel")."""
        with self.lock:
            if not self.enabled or not self.prints:
                return None
            prints = {key: list(value) for key, value in self.prints.items()}
            names = {key: list(value) for key, value in self.names.items()}
            settings = self.settings
        if np.asarray(samples).reshape(-1).size / self.sample_rate < 1.0:
            return None
        embedder = self.embedder()
        if embedder is None:
            return None
        try:
            fragment = embedder.embed(self._to_16k(samples))
        except Exception:
            return None
        scored = []
        for channel, voices in prints.items():
            for index, voice in enumerate(voices):
                name = (names.get(channel) or [""] * len(voices))[index]
                scored.append((cosine(fragment, voice), channel, name))
        scored.sort(reverse=True)
        best, channel, name = scored[0]
        runner_up = scored[1][0] if len(scored) > 1 else -1.0
        if best >= settings.accept and best - runner_up >= settings.margin:
            return channel, name
        return None

    def judge(
        self,
        channel: int,
        samples: np.ndarray,
        energy_says_bleed: bool,
        advantage_db: float | None,
    ) -> FusedDecision:
        """Eindoordeel voor een afgerond fragment: stem + luidheid.

        Bij een gemengd fragment staat in .samples de audio met de vreemde
        stukken stilgezet; die gaat dan naar Whisper in plaats van het origineel.
        """
        voice = self.check(channel, samples) if self.active_for(channel) else None
        decision = fuse(voice, energy_says_bleed, advantage_db, self.settings)
        if decision.keep and voice is not None and voice.keep_mask is not None:
            decision.samples = apply_mask(samples, voice.keep_mask)
        with self.lock:
            if voice is not None and voice.verdict != "skip":
                if not decision.keep:
                    self.dropped += 1
                elif voice.verdict == "mixed":
                    self.muted += 1
                elif energy_says_bleed:
                    self.rescued += 1
        return decision

    def live_verdict(
        self, channel: int, serial: int, samples: np.ndarray, advantage_db: float | None
    ) -> bool:
        """Mogen de live woorden van dit lopende fragment getoond worden?

        Kijkt naar de laatste 1,5 s, zodat iemand die na de buurman begint te
        praten meteen weer live woorden krijgt. Hooguit één check per 0,75 s.
        """
        if not self.active_for(channel):
            return True
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        window = int(self.settings.window_seconds * self.sample_rate)
        if x.size < window:
            return True  # nog te kort om te oordelen
        key = (channel, serial, x.size // max(1, window // 2))
        with self.lock:
            if key in self.segment_verdicts:
                return self.segment_verdicts[key]
        voice = self.check(channel, x[-window:], windowed=False)
        keep = voice.verdict == "skip" or fuse(voice, False, advantage_db, self.settings).keep
        with self.lock:
            if len(self.segment_verdicts) > 512:
                self.segment_verdicts.clear()
            self.segment_verdicts[key] = keep
        return keep

    def status(self, channels: int) -> dict[str, Any]:
        with self.lock:
            per_channel = []
            for channel in range(channels):
                job = self.enrollments.get(channel)
                progress = 0.0
                if job is not None:
                    progress = min(1.0, job.frames / (ENROLL_SECONDS * self.sample_rate))
                    if job.state != "luistert":
                        progress = 1.0
                last = self.last_checks.get(channel)
                per_channel.append(
                    {
                        "voices": len(self.prints.get(channel, [])),
                        "names": [name for name in self.names.get(channel, [])],
                        "enroll_state": job.state if job else None,
                        "enroll_progress": round(progress, 3),
                        "enroll_error": job.error if job else None,
                        "last_score": (
                            round(last.own_score, 2)
                            if last is not None and last.own_score is not None
                            else None
                        ),
                        "last_verdict": last.verdict if last is not None else None,
                    }
                )
            return {
                "enabled": self.enabled,
                "model_error": self.model_error,
                "dropped": self.dropped,
                "rescued": self.rescued,
                "muted": self.muted,
                "checked": self.checked,
                "channels": per_channel,
            }
