import time

import numpy as np

from src.voiceprint import (
    SAMPLE_RATE,
    VoiceCheck,
    VoiceprintFilter,
    VoiceprintSettings,
    analyze_segment,
    apply_mask,
    decide,
    fuse,
)


class FakeEmbedder:
    """Speaker = loudness level of a constant tone: 0.1 -> A, 0.2 -> B, 0.3 -> C."""

    dim = 4

    def embed(self, samples):
        level = float(np.median(np.abs(samples)))
        vector = np.zeros(4, dtype=np.float32)
        vector[min(3, int(round(level * 10)))] = 1.0
        vector += 0.05
        return vector / np.linalg.norm(vector)


def voice(level, seconds, rate=SAMPLE_RATE):
    return np.full(int(seconds * rate), level, dtype=np.float32)


def unit(index):
    vector = np.full(4, 0.05, dtype=np.float32)
    vector[index] = 1.0
    return vector / np.linalg.norm(vector)


PRINTS = {0: [unit(1)], 1: [unit(2)]}  # mic 0 = A (0.1), mic 1 = B (0.2)


def test_decide_own_other_unknown():
    settings = VoiceprintSettings()
    assert decide(0, unit(1), PRINTS, settings).verdict == "own"
    assert decide(0, unit(2), PRINTS, settings).verdict == "other"
    assert decide(0, unit(3), PRINTS, settings).verdict == "unknown"
    assert decide(2, unit(3), PRINTS, settings).verdict == "skip"


def test_couple_sharing_a_mic_counts_both_voices():
    prints = {0: [unit(1), unit(3)], 1: [unit(2)]}
    assert decide(0, unit(3), prints, VoiceprintSettings()).verdict == "own"


def test_fuse_voice_and_loudness():
    settings = VoiceprintSettings()
    own = VoiceCheck("own", "eigen stem", 0.8)
    other = VoiceCheck("other", "stem van een ander", 0.1, 1, 0.8)
    doubt = VoiceCheck("doubt", "twijfel", 0.3)
    # Own voice is kept even when loudness says bleed (soft talker, loud neighbour).
    assert fuse(own, True, -7.0, settings).keep
    # Neighbour's voice goes, even when loudness found nothing.
    assert not fuse(other, False, 0.0, settings).keep
    # ...unless this mic was far louder than all others (no transmitter of their own).
    assert fuse(other, False, 15.0, settings).keep
    # Doubt or no check: loudness decides, as before.
    assert not fuse(doubt, True, -7.0, settings).keep
    assert fuse(doubt, False, 0.0, settings).keep
    assert not fuse(None, True, -7.0, settings).keep


def test_long_mixed_segment_mutes_only_the_neighbour():
    settings = VoiceprintSettings()
    segment = np.concatenate([voice(0.2, 3.0), voice(0.1, 3.0)])  # B bleed, then A
    check = analyze_segment(FakeEmbedder().embed, 0, segment, PRINTS, settings)
    assert check.verdict == "mixed"
    mask = check.keep_mask
    assert mask[: int(2.0 * SAMPLE_RATE)].mean() < 0.1  # B part muted
    assert mask[int(3.5 * SAMPLE_RATE) :].mean() > 0.9  # A part kept
    muted = apply_mask(np.ones(segment.size * 3, dtype=np.float32), mask)  # 48 kHz
    assert muted[: 3 * SAMPLE_RATE].max() < 0.2 and muted[-SAMPLE_RATE:].min() > 0.9


def test_long_segment_all_neighbour_is_other():
    check = analyze_segment(
        FakeEmbedder().embed, 0, voice(0.2, 6.0), PRINTS, VoiceprintSettings()
    )
    assert check.verdict == "other"


def test_filter_only_acts_on_enrolled_mics_and_short_is_skipped():
    vf = VoiceprintFilter(SAMPLE_RATE, embedder_factory=FakeEmbedder, store_path=None)
    assert vf.judge(0, voice(0.2, 2.0), False, 0.0).keep  # nobody enrolled
    vf.enroll_samples(0, voice(0.1, 10.0), "Opa")
    vf.enroll_samples(1, voice(0.2, 10.0), "Oma")
    assert not vf.judge(0, voice(0.2, 2.0), False, 0.0).keep
    assert vf.judge(0, voice(0.1, 2.0), True, -8.0).keep  # rescued
    assert vf.rescued == 1 and vf.dropped == 1
    # Too short for a fingerprint: loudness decides.
    assert vf.judge(0, voice(0.2, 0.5), False, 0.0).keep
    assert not vf.judge(0, voice(0.2, 0.5), True, -8.0).keep
    vf.set_enabled(False)
    assert vf.judge(0, voice(0.2, 2.0), False, 0.0).keep


def test_enrollment_from_live_blocks_only_counts_loudest_speech():
    rate = 48000
    vf = VoiceprintFilter(rate, embedder_factory=FakeEmbedder, store_path=None)
    vf.start_enrollment(0, "Chion")
    block = voice(0.1, 0.02, rate)
    for _ in range(600):  # 12 s, but not the loudest: does not count
        vf.feed_enrollment(0, block, loudest=False)
    assert vf.status(2)["channels"][0]["enroll_progress"] == 0.0
    for _ in range(501):
        vf.feed_enrollment(0, block, loudest=True)
    for _ in range(100):
        if vf.status(2)["channels"][0]["enroll_state"] == "klaar":
            break
        time.sleep(0.02)
    status = vf.status(2)["channels"][0]
    assert status["enroll_state"] == "klaar" and status["voices"] == 1
    assert status["names"] == ["Chion"]


def test_store_round_trip(tmp_path):
    path = str(tmp_path / "voiceprints.json")
    vf = VoiceprintFilter(SAMPLE_RATE, embedder_factory=FakeEmbedder, store_path=path)
    vf.enroll_samples(1, voice(0.2, 10.0), "Pa")
    vf.enroll_samples(1, voice(0.3, 10.0), "Ma", add=True)
    again = VoiceprintFilter(SAMPLE_RATE, embedder_factory=FakeEmbedder, store_path=path)
    assert len(again.prints[1]) == 2 and again.names[1] == ["Pa", "Ma"]
    again.forget(1)
    assert not VoiceprintFilter(SAMPLE_RATE, store_path=path).prints


def test_shared_mic_names_the_partner_who_spoke():
    vf = VoiceprintFilter(SAMPLE_RATE, embedder_factory=FakeEmbedder, store_path=None)
    vf.enroll_samples(0, voice(0.1, 10.0), "Pa")
    vf.enroll_samples(0, voice(0.3, 10.0), "Ma", add=True)
    vf.enroll_samples(1, voice(0.2, 10.0), "Opa")
    decision = vf.judge(0, voice(0.3, 2.0), False, 0.0)
    assert decision.keep and vf.speaker_name(0, decision.voice) == "Ma"
    decision = vf.judge(0, voice(0.1, 2.0), False, 0.0)
    assert vf.speaker_name(0, decision.voice) == "Pa"
    # Table mic: who is this?
    assert vf.identify(voice(0.2, 2.0)) == (1, "Opa")
    assert vf.identify(voice(0.0, 2.0)) is None
