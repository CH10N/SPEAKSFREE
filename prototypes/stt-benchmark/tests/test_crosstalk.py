import threading
import unittest

from src.crosstalk import (
    SegmentEnergy,
    SegmentEnergyTracker,
    TranscriptDeduplicator,
    is_audio_bleed,
    text_similarity,
)
from src.live_app import (
    ChannelSegmenter,
    CompletedUtterance,
    DjiLiveService,
)

import numpy as np


class AudioBleedTests(unittest.TestCase):
    def test_soft_copy_of_louder_neighbour_is_bleed(self):
        tracker = SegmentEnergyTracker()
        # Neighbour speaks at 0.2 RMS, this mic hears it at 0.05 (-12 dB).
        for _ in range(10):
            tracker.add(own_rms=0.05, other_rms=0.2, other_active=True, frames=480)
        energy = tracker.snapshot()
        self.assertAlmostEqual(energy.advantage_db, -12.04, places=1)
        self.assertTrue(is_audio_bleed(energy, margin_db=6))

    def test_own_speech_is_kept(self):
        tracker = SegmentEnergyTracker()
        for _ in range(10):
            tracker.add(own_rms=0.2, other_rms=0.05, other_active=True, frames=480)
        self.assertFalse(is_audio_bleed(tracker.snapshot(), margin_db=6))

    def test_soft_speaker_kept_when_other_channel_was_silent(self):
        # Loud room noise on the other mic, but nobody spoke there: not bleed.
        tracker = SegmentEnergyTracker()
        for _ in range(10):
            tracker.add(own_rms=0.02, other_rms=0.2, other_active=False, frames=480)
        self.assertFalse(is_audio_bleed(tracker.snapshot(), margin_db=6))

    def test_missing_energy_is_never_bleed(self):
        self.assertFalse(is_audio_bleed(None))
        self.assertFalse(is_audio_bleed(SegmentEnergy()))


class TextDedupTests(unittest.TestCase):
    def test_similarity_counts_partial_copy(self):
        self.assertEqual(
            text_similarity("Wil je nog koffie?", "Wil je nog koffie of thee?"), 1.0
        )
        self.assertLess(
            text_similarity("Wil je nog koffie?", "Nee dank je, ik heb al thee."), 0.5
        )

    def test_quieter_duplicate_is_dropped(self):
        dedup = TranscriptDeduplicator()
        first = dedup.check(0, "Wil je nog koffie?", 10.0, 12.0, -20.0)
        self.assertTrue(first.keep_new)
        dedup.remember(1, 0, "Wil je nog koffie?", 10.0, 12.0, -20.0)
        second = dedup.check(1, "wil je nog koffie", 10.1, 12.1, -33.0)
        self.assertFalse(second.keep_new)

    def test_louder_duplicate_replaces_earlier_copy(self):
        dedup = TranscriptDeduplicator()
        dedup.remember(1, 1, "Wil je nog koffie?", 10.0, 12.0, -33.0)
        decision = dedup.check(0, "Wil je nog koffie?", 10.0, 12.2, -20.0)
        self.assertTrue(decision.keep_new)
        self.assertEqual(decision.remove_ids, [1])

    def test_same_words_later_in_time_are_kept(self):
        # "Ja." as a real answer a few seconds later is not a duplicate.
        dedup = TranscriptDeduplicator()
        dedup.remember(1, 0, "Ja.", 10.0, 10.5, -20.0)
        self.assertTrue(dedup.check(1, "Ja.", 14.0, 14.4, -30.0).keep_new)

    def test_same_channel_never_deduplicated(self):
        dedup = TranscriptDeduplicator()
        dedup.remember(1, 0, "Ja.", 10.0, 10.5, -20.0)
        self.assertTrue(dedup.check(0, "Ja.", 10.4, 10.9, -30.0).keep_new)


def bare_service(channels=2):
    """A DjiLiveService without audio hardware or a model."""
    service = object.__new__(DjiLiveService)
    service.lock = threading.RLock()
    service.channels = channels
    service.segmenters = [
        ChannelSegmenter(
            channel=index,
            sample_rate=1000,
            calibration_ms=100,
            start_hold_ms=100,
            silence_ms=200,
            min_speech_ms=100,
            pre_roll_ms=0,
            minimum_voice_dbfs=-40,
        )
        for index in range(channels)
    ]
    service.energy_trackers = []
    service.deduplicator = TranscriptDeduplicator()
    service.crosstalk_enabled = True
    service.crosstalk_margin_db = 6.0
    service.crosstalk_dropped_audio = 0
    service.crosstalk_dropped_text = 0
    service.messages = []
    service.next_message_id = 1
    service.stable_lines = {}
    service.speakers = [
        {"name": "Oma", "color": "#2563eb"},
        {"name": "Jan", "color": "#d97706"},
    ]
    return service


class ServiceIntegrationTests(unittest.TestCase):
    def test_bleed_segment_carries_negative_advantage(self):
        service = bare_service()
        quiet = np.full(100, 0.001, dtype=np.float32)
        loud = np.full(100, 0.2, dtype=np.float32)
        bleed = np.full(100, 0.04, dtype=np.float32)
        for segmenter in service.segmenters:
            segmenter.process(quiet, 0.001)  # calibrate
        completed_all = []
        blocks = [(loud, bleed)] * 6 + [(quiet, quiet)] * 3
        for first, second in blocks:
            completed = []
            for index, block in enumerate((first, second)):
                rms = float(np.sqrt(np.mean(np.square(block))))
                completed.append(service.segmenters[index].process(block, rms))
            levels = [float(np.sqrt(np.mean(np.square(b)))) for b in (first, second)]
            service._track_segment_energy(100, levels, completed)
            completed_all.extend(item for item in completed if item is not None)
        by_channel = {item.channel: item for item in completed_all}
        self.assertEqual(set(by_channel), {0, 1})
        self.assertGreater(by_channel[0].energy.advantage_db, 6)
        self.assertTrue(is_audio_bleed(by_channel[1].energy))
        self.assertFalse(is_audio_bleed(by_channel[0].energy))

    def test_publish_replaces_softer_copy(self):
        service = bare_service()
        soft = CompletedUtterance(1, np.zeros(1), 2.0, 12.0, SegmentEnergy(-33, -20, 1.0, 10))
        loud = CompletedUtterance(0, np.zeros(1), 2.0, 12.1, SegmentEnergy(-20, -33, 1.0, 10))
        service._publish(soft, "Wil je nog koffie?", "Wil je nog koffie?", 0.5)
        service._publish(loud, "Wil je nog koffie?", "Wil je nog koffie?", 0.5)
        self.assertEqual([m["speaker"] for m in service.messages], ["Oma"])
        self.assertEqual(service.crosstalk_dropped_text, 1)

    def test_publish_keeps_both_when_filter_off(self):
        service = bare_service()
        service.crosstalk_enabled = False
        soft = CompletedUtterance(1, np.zeros(1), 2.0, 12.0, SegmentEnergy(-33, -20, 1.0, 10))
        loud = CompletedUtterance(0, np.zeros(1), 2.0, 12.1, SegmentEnergy(-20, -33, 1.0, 10))
        service._publish(soft, "Koffie?", "Koffie?", 0.5)
        service._publish(loud, "Koffie?", "Koffie?", 0.5)
        self.assertEqual(len(service.messages), 2)


if __name__ == "__main__":
    unittest.main()
