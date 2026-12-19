"""Meet hoe goed de overspraakpoort werkt.

Twee manieren:

1. Een eigen opname van de DJI-ontvanger (iedereen praat gewoon door elkaar):

       python -m src.crosstalk_eval --record 60
       python -m src.crosstalk_eval --wav opname.wav     (bestaande meerkanaals WAV)

   Schrijft `opname-gefilterd.wav` ernaast en toont per kanaal hoeveel van de
   tijd als overspraak is gedempt. Luister beide bestanden per kanaal terug: in
   het gefilterde bestand hoor je op ieder kanaal alleen nog de eigen spreker.

2. Een nagebootste tafel met losse spraakopnames (één persoon per bestand):

       python -m src.crosstalk_eval --simulate a.wav b.wav c.wav

   Zet de stemmen op eigen microfoons, laat ze in elkaars microfoon lekken
   (met vertraging en kamergalm) en meet hoeveel overspraak verdwijnt en
   hoeveel eigen spraak overblijft. Omdat hier bekend is wie wat zei, zijn dit
   harde cijfers.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .bleed_gate import BleedGate, BleedGateSettings


def _db(power: float) -> float:
    return 10.0 * float(np.log10(max(power, 1e-14)))


def run_gate(
    mics: np.ndarray,
    sample_rate: int,
    settings: BleedGateSettings | None = None,
    block_ms: int = 50,
) -> tuple[np.ndarray, np.ndarray]:
    """Run the gate block by block like the live app. Returns (output, gains)."""
    gate = BleedGate(mics.shape[1], sample_rate, settings)
    block = max(1, int(sample_rate * block_ms / 1000))
    output = np.empty_like(mics, dtype=np.float32)
    for start in range(0, mics.shape[0], block):
        output[start : start + block] = gate.process(mics[start : start + block])
    with np.errstate(divide="ignore", invalid="ignore"):
        gains = np.where(np.abs(mics) > 1e-9, output / mics, 1.0)
    return output, np.clip(gains, 0.0, 1.0)


# -- simulated table -------------------------------------------------------


def room_response(
    sample_rate: int,
    delay_ms: float,
    rt60: float,
    direct_to_reverb_db: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """Direct sound after `delay_ms`, followed by a decaying noise tail (galm)."""
    length = int(sample_rate * rt60)
    delay = int(sample_rate * delay_ms / 1000)
    time = np.arange(length) / sample_rate
    tail = rng.standard_normal(length) * np.exp(-6.9 * time / rt60)
    tail[: delay + int(0.002 * sample_rate)] = 0.0
    tail *= 10 ** (-direct_to_reverb_db / 20) / np.sqrt(np.sum(tail**2) + 1e-12)
    response = tail
    response[delay] += 1.0
    # Unit energy, so `coupling_db` is the total level of the neighbour's voice.
    response /= np.sqrt(np.sum(response**2))
    return response.astype(np.float32)


def fft_convolve(signal: np.ndarray, response: np.ndarray) -> np.ndarray:
    size = signal.size + response.size - 1
    fft_size = 1 << (size - 1).bit_length()
    spectrum = np.fft.rfft(signal, fft_size) * np.fft.rfft(response, fft_size)
    return np.fft.irfft(spectrum, fft_size)[:size].astype(np.float32)


@dataclass
class Table:
    mics: np.ndarray  # (samples, speakers): what each microphone records
    own: np.ndarray  # the wearer's own voice on that microphone
    bleed: np.ndarray  # everyone else's voice on that microphone
    sample_rate: int


def simulate_table(
    voices: list[np.ndarray],
    sample_rate: int,
    coupling_db: float = -10.0,
    voice_gain_db: list[float] | None = None,
    rt60: float = 0.4,
    direct_to_reverb_db: float = 3.0,
    noise_dbfs: float = -62.0,
    seed: int = 1,
) -> Table:
    """Everyone wears a mic; each mic also hears the others `coupling_db` softer.

    `voices` are equally long, already placed on a shared timeline (silence
    where that person does not speak).
    """
    rng = np.random.default_rng(seed)
    count = len(voices)
    length = len(voices[0])
    gains = voice_gain_db or [0.0] * count
    dry = [np.asarray(v, dtype=np.float32) * 10 ** (g / 20) for v, g in zip(voices, gains)]
    own = np.stack(dry, axis=1)
    bleed = np.zeros_like(own)
    for mic in range(count):
        for speaker in range(count):
            if speaker == mic:
                continue
            # Further apart = later and softer.
            distance = abs(speaker - mic)
            delay_ms = 1.5 * distance + rng.uniform(0.0, 1.0)
            response = room_response(sample_rate, delay_ms, rt60, direct_to_reverb_db, rng)
            wet = fft_convolve(dry[speaker], response)[:length]
            level = coupling_db - 3.0 * (distance - 1)
            bleed[:, mic] += wet * 10 ** (level / 20)
    noise = rng.standard_normal(own.shape).astype(np.float32) * 10 ** (noise_dbfs / 20)
    return Table(own + bleed + noise, own, bleed, sample_rate)


def place(voice: np.ndarray, start: float, length: int, sample_rate: int) -> np.ndarray:
    track = np.zeros(length, dtype=np.float32)
    begin = int(start * sample_rate)
    piece = voice[: max(0, length - begin)]
    track[begin : begin + piece.size] = piece
    return track


def conversation(clips: list[np.ndarray], sample_rate: int) -> tuple[list[np.ndarray], float]:
    """Turn-taking first, then everyone at once. Returns tracks and the switch time."""
    turn = min(min(len(c) for c in clips) / sample_rate, 8.0)
    piece = int(turn * sample_rate)
    turns_end = turn * len(clips)
    total = int((turns_end + turn) * sample_rate)
    tracks = []
    for index, clip in enumerate(clips):
        half = clip[:piece]
        track = place(half, index * turn, total, sample_rate)
        # Second part: all talk at the same time, each with other words.
        later = np.roll(clip, -piece // 2)[:piece]
        track += place(later, turns_end, total, sample_rate)
        tracks.append(track)
    return tracks, turns_end


@dataclass
class Score:
    bleed_removed_db: float  # how much softer the neighbours became
    own_kept_percent: float  # share of the wearer's own speech energy kept
    wrong_voice_seconds_before: float
    wrong_voice_seconds_after: float


def score(
    table: Table,
    gains: np.ndarray,
    start: float = 0.0,
    end: float | None = None,
    voice_threshold_dbfs: float = -35.0,
) -> Score:
    rate = table.sample_rate
    a = int(start * rate)
    b = table.mics.shape[0] if end is None else int(end * rate)
    own, bleed, gain = table.own[a:b], table.bleed[a:b], gains[a:b]
    bleed_before = float(np.sum(bleed**2))
    bleed_after = float(np.sum((bleed * gain) ** 2))
    own_before = float(np.sum(own**2))
    own_after = float(np.sum((own * gain) ** 2))

    # "Wrong voice": 50 ms stretches where the wearer is silent but the mic
    # is loud enough to be picked up as speech by the app.
    step = int(0.05 * rate)
    usable = (own.shape[0] // step) * step

    def blocks(x: np.ndarray) -> np.ndarray:
        return np.mean(x[:usable].reshape(-1, step, x.shape[1]) ** 2, axis=1)

    threshold = 10 ** (voice_threshold_dbfs / 10)
    wearer_silent = blocks(own) < 10 ** (-50 / 10)
    before = (blocks(bleed) > threshold) & wearer_silent
    after = (blocks(bleed * gain) > threshold) & wearer_silent
    return Score(
        bleed_removed_db=_db(bleed_before) - _db(bleed_after),
        own_kept_percent=100.0 * own_after / max(own_before, 1e-12),
        wrong_voice_seconds_before=float(before.sum()) * 0.05,
        wrong_voice_seconds_after=float(after.sum()) * 0.05,
    )


# -- files -------------------------------------------------------------------


def read_mono(path: Path, sample_rate: int) -> np.ndarray:
    import soundfile as sf

    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if rate != sample_rate:
        target = np.linspace(0, mono.size - 1, int(mono.size * sample_rate / rate))
        mono = np.interp(target, np.arange(mono.size), mono).astype(np.float32)
    peak = float(np.percentile(np.abs(mono), 99.9)) or 1.0
    return mono * (0.3 / peak)


def report_simulation(paths: list[Path], sample_rate: int = 48000) -> list[tuple[str, Score, Score]]:
    clips = [read_mono(path, sample_rate) for path in paths]
    tracks, turns_end = conversation(clips, sample_rate)
    loud_soft = [0.0, -6.0, 3.0, -3.0][: len(tracks)] + [0.0] * max(0, len(tracks) - 4)
    scenes = [
        ("Ruim (1 m, −12 dB)", -12.0, None),
        ("Dicht (60 cm, −8 dB)", -8.0, None),
        ("Schouder aan schouder (−5 dB)", -5.0, None),
        ("Dicht + harde en zachte stemmen", -8.0, loud_soft),
    ]
    results = []
    for name, coupling, gains_db in scenes:
        table = simulate_table(tracks, sample_rate, coupling_db=coupling, voice_gain_db=gains_db)
        _output, gains = run_gate(table.mics, sample_rate)
        results.append(
            (name, score(table, gains, 0.0, turns_end), score(table, gains, turns_end, None))
        )
    return results


def print_simulation(results: list[tuple[str, Score, Score]]) -> None:
    print("Om de beurt praten                      | Allemaal tegelijk")
    print("opstelling | overspraak weg | eigen spraak over | verkeerde stem s voor→na || overspraak weg | eigen spraak over")
    for name, turns, together in results:
        print(
            f"{name:32s} | {turns.bleed_removed_db:5.1f} dB | {turns.own_kept_percent:5.1f} % | "
            f"{turns.wrong_voice_seconds_before:5.1f} → {turns.wrong_voice_seconds_after:4.1f} s || "
            f"{together.bleed_removed_db:5.1f} dB | {together.own_kept_percent:5.1f} %"
        )


def filter_recording(path: Path) -> Path:
    import soundfile as sf

    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    if data.shape[1] < 2:
        raise SystemExit("Deze opname heeft één kanaal; er is niets te vergelijken.")
    gate = BleedGate(data.shape[1], rate)
    block = int(rate * 0.05)
    output = np.empty_like(data)
    for start in range(0, data.shape[0], block):
        output[start : start + block] = gate.process(data[start : start + block])
    target = path.with_name(path.stem + "-gefilterd.wav")
    sf.write(str(target), output, rate, subtype="PCM_16")
    print(f"Opname: {data.shape[0] / rate:.1f} s, {data.shape[1]} kanalen, {rate} Hz")
    for index in range(data.shape[1]):
        share = 100.0 * gate.frames_muted[index] / max(1, gate.frames_total[index])
        before = _db(float(np.mean(data[:, index] ** 2)))
        after = _db(float(np.mean(output[:, index] ** 2)))
        print(
            f"Kanaal {index + 1}: {share:4.1f} % van de tijd overspraak gedempt "
            f"(gemiddeld niveau {before:.1f} → {after:.1f} dBFS)"
        )
    print(f"Gefilterd bestand: {target}")
    return target


def record_receiver(seconds: float, path: Path, device_name: str = "Wireless Mic Rx") -> Path:
    """Neem alle kanalen van de DJI-ontvanger op, langs dezelfde weg als de live app."""
    import time

    import soundfile as sf

    from .raw_wasapi import RawWasapiCapture

    blocks: list[np.ndarray] = []
    errors: list[str] = []
    capture = RawWasapiCapture(
        on_block=blocks.append, on_error=errors.append, device_name=device_name
    )
    metadata = capture.start()
    print(f"Opname loopt: {seconds:.0f} s, {metadata.channels} kanalen. Praat om de beurt en door elkaar.")
    try:
        time.sleep(seconds)
    finally:
        capture.stop()
    if errors or not blocks:
        raise SystemExit(f"Opname mislukt: {errors[0] if errors else 'geen geluid ontvangen'}")
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.concatenate(blocks), metadata.sample_rate, subtype="PCM_16")
    print(f"Opname: {path}")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Meet de overspraakpoort.")
    parser.add_argument("--wav", type=Path, help="Meerkanaals opname van de ontvanger")
    parser.add_argument("--simulate", type=Path, nargs="+", help="Losse spraakbestanden, één spreker per bestand")
    parser.add_argument("--record", type=float, metavar="SECONDEN", help="Neem eerst zo lang op van de DJI-ontvanger en filter die opname")
    parser.add_argument("--out", type=Path, default=Path("recordings/overspraak-test.wav"), help="Bestand voor --record")
    args = parser.parse_args(argv)
    if args.record:
        filter_recording(record_receiver(args.record, args.out))
    elif args.wav:
        filter_recording(args.wav)
    elif args.simulate:
        if len(args.simulate) < 2:
            raise SystemExit("Geef minstens twee spraakbestanden.")
        print_simulation(report_simulation(args.simulate))
    else:
        parser.print_help()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
