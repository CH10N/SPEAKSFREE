import unittest

import numpy as np

from src.bleed_gate import BleedGate, peak_similarity
from src.crosstalk import TranscriptDeduplicator, remove_copied_words
from src.crosstalk_eval import conversation, run_gate, score, simulate_table

from tests.test_crosstalk import bare_service

RATE = 16000


def fake_voice(seconds: float, seed: int, rate: int = RATE) -> np.ndarray:
    """Speech-like test signal: voiced syllables with pauses, unique per seed."""
    rng = np.random.default_rng(seed)
    count = int(seconds * rate)
    time = np.arange(count) / rate
    pitch = 110 + 60 * rng.random() + 15 * np.sin(2 * np.pi * (0.7 + rng.random()) * time)
    phase = 2 * np.pi * np.cumsum(pitch) / rate
    voiced = sum(np.sin(k * phase + rng.random() * 6) / k for k in range(1, 12))
    noise = rng.standard_normal(count) * 0.3
    syllables = np.clip(np.sin(2 * np.pi * (3 + rng.random()) * time + rng.random() * 6), 0, None)
    words = (np.sin(2 * np.pi * 0.45 * time + rng.random() * 6) > -0.3).astype(float)
    signal = (voiced + noise) * syllables * words
    return (0.2 * signal / np.max(np.abs(signal))).astype(np.float32)


def kept(original: np.ndarray, gains: np.ndarray) -> float:
    return float(np.sum((original * gains) ** 2) / np.sum(original**2))


class BleedGateTests(unittest.TestCase):
    def test_neighbour_voice_is_muted_and_speaker_kept(self):
        silence = np.zeros(RATE * 6, dtype=np.float32)
        table = simulate_table([fake_voice(6, 1), silence], RATE, coupling_db=-8)
        _output, gains = run_gate(table.mics, RATE)
        # Mic 1 hears its own wearer: untouched.
        self.assertGreater(kept(table.own[:, 0], gains[:, 0]), 0.99)
        # Mic 2 hears only the neighbour: at least 15 dB softer.
        self.assertLess(kept(table.bleed[:, 1], gains[:, 1]), 10 ** (-15 / 10))

    def test_two_people_talking_at_once_are_both_kept(self):
        table = simulate_table([fake_voice(6, 1), fake_voice(6, 2)], RATE, coupling_db=-10)
        _output, gains = run_gate(table.mics, RATE)
        self.assertGreater(kept(table.own[:, 0], gains[:, 0]), 0.85)
        self.assertGreater(kept(table.own[:, 1], gains[:, 1]), 0.85)

    def test_close_seating_turn_taking(self):
        clips = [fake_voice(5, seed) for seed in (1, 2, 3)]
        tracks, turns_end = conversation(clips, RATE)
        table = simulate_table(tracks, RATE, coupling_db=-8)
        _output, gains = run_gate(table.mics, RATE)
        result = score(table, gains, 0.0, turns_end)
        self.assertGreater(result.wrong_voice_seconds_before, 3.0)
        self.assertLess(result.wrong_voice_seconds_after, 0.5)
        self.assertGreater(result.own_kept_percent, 98.0)

    def test_soft_speaker_alone_is_never_muted(self):
        # Nobody else speaks: only room noise on the other mics.
        rng = np.random.default_rng(0)
        mics = rng.standard_normal((RATE * 3, 3)).astype(np.float32) * 0.001
        voice = fake_voice(3, 4) * 0.1
        mics[:, 1] += voice
        _output, gains = run_gate(mics, RATE)
        self.assertGreater(kept(voice, gains[:, 1]), 0.999)

    def test_block_size_does_not_change_result(self):
        table = simulate_table([fake_voice(3, 1), fake_voice(3, 2)], RATE)
        first, _ = run_gate(table.mics, RATE, block_ms=50)
        second, _ = run_gate(table.mics, RATE, block_ms=200)
        np.testing.assert_allclose(first, second, atol=1e-6)

    def test_single_channel_passes_through(self):
        gate = BleedGate(1, RATE)
        block = fake_voice(1, 1)[:, None]
        np.testing.assert_array_equal(gate.process(block), block)

    def test_similarity_finds_delayed_copy(self):
        rng = np.random.default_rng(3)
        other = rng.standard_normal(400)
        own = 0.3 * other[60:260]  # the same sound, shifted
        self.assertGreater(peak_similarity(own, other, 100), 0.99)
        self.assertLess(peak_similarity(rng.standard_normal(200), other, 100), 0.4)


class CopiedWordsTests(unittest.TestCase):
    def test_neighbour_phrase_is_cut_out(self):
        self.assertEqual(
            remove_copied_words("Ik pak de taart wil je nog koffie", "Wil je nog koffie?"),
            "Ik pak de taart",
        )

    def test_short_overlap_is_left_alone(self):
        self.assertEqual(
            remove_copied_words("Ja, dat is goed.", "Nee dat klopt niet"), "Ja, dat is goed."
        )

    def test_dedup_trims_sentence_of_quieter_channel(self):
        dedup = TranscriptDeduplicator()
        dedup.remember(1, 0, "Wil je nog koffie?", 10.0, 12.0, -20.0)
        decision = dedup.check(
            1, "Ik pak de taart even uit de keuken wil je nog koffie", 9.0, 12.2, -30.0
        )
        self.assertTrue(decision.keep_new)
        self.assertEqual(decision.trimmed_text, "Ik pak de taart even uit de keuken")

    def test_louder_channel_is_not_trimmed(self):
        dedup = TranscriptDeduplicator()
        dedup.remember(1, 0, "Wil je nog koffie?", 10.0, 12.0, -30.0)
        decision = dedup.check(
            1, "Ik pak de taart even uit de keuken wil je nog koffie", 9.0, 12.2, -20.0
        )
        self.assertIsNone(decision.trimmed_text)


class ServiceBleedTests(unittest.TestCase):
    def test_service_mutes_neighbour_before_speech_detection(self):
        service = bare_service()
        service.sample_rate = RATE
        silence = np.zeros(RATE * 4, dtype=np.float32)
        table = simulate_table([fake_voice(4, 1), silence], RATE, coupling_db=-8)
        step = RATE // 20
        cleaned = np.concatenate(
            [service._remove_bleed(table.mics[i : i + step]) for i in range(0, RATE * 4, step)]
        )
        raw_db = 10 * np.log10(np.mean(table.mics[:, 1] ** 2))
        clean_db = 10 * np.log10(np.mean(cleaned[:, 1] ** 2))
        self.assertLess(clean_db, raw_db - 12)
        service.crosstalk_enabled = False
        block = table.mics[:step]
        self.assertIs(service._remove_bleed(block), block)


if __name__ == "__main__":
    unittest.main()
