import unittest
from pathlib import Path

import numpy as np

from src.live_app import CompletedUtterance

from tests.test_crosstalk import bare_service


def live_service():
    service = bare_service()
    service.sample_rate = 1000
    service.live_words = True
    service.partial_min_seconds = 0.3
    service.partial_step_seconds = 0.2
    service.partials = {}
    service.partial_frames = {}
    service.segment_serial = {}
    service.pending_serials = set()
    service.model_error = None
    service._transcribe = lambda _root, samples: ("wil je", f"Wil je ({samples.size})")
    return service


def speak(service, channel, blocks, level=0.2):
    segmenter = service.segmenters[channel]
    block = np.full(100, level, dtype=np.float32)
    result = None
    for _ in range(blocks):
        was = segmenter.active
        completed = segmenter.process(block, level)
        service._track_segment_serial(channel, was, segmenter.active, completed)
        result = result or completed
    return result


class LiveWordsTests(unittest.TestCase):
    def setUp(self):
        self.service = live_service()
        quiet = np.full(100, 0.001, dtype=np.float32)
        for segmenter in self.service.segmenters:
            segmenter.process(quiet, 0.001)  # calibrate

    def test_partial_appears_while_speaking(self):
        speak(self.service, 0, 5)
        job = self.service._next_partial_job()
        self.assertIsNotNone(job)
        self.service._run_partial(Path("."), *job)
        self.assertEqual(self.service.partials[0]["text"], "Wil je (400)")
        # No new audio yet: no second job.
        self.assertIsNone(self.service._next_partial_job())

    def test_final_text_replaces_partial(self):
        speak(self.service, 0, 5)
        self.service._run_partial(Path("."), *self.service._next_partial_job())
        utterance = speak(self.service, 0, 3, level=0.0)
        self.assertIsInstance(utterance, CompletedUtterance)
        self.assertIn((0, utterance.serial), self.service.pending_serials)
        # The inference loop's cleanup after the final sentence:
        self.service.pending_serials.discard((0, utterance.serial))
        self.service._drop_partial(0, utterance.serial)
        self.assertEqual(self.service.partials, {})

    def test_off_switch_stops_partials(self):
        self.service.live_words = False
        speak(self.service, 0, 5)
        self.assertIsNone(self.service._next_partial_job())

    def test_stale_partial_is_not_stored(self):
        speak(self.service, 0, 5)
        job = self.service._next_partial_job()
        speak(self.service, 0, 3, level=0.0)  # segment ends and is final-pending
        speak(self.service, 0, 3)  # a new segment starts before the partial returns
        self.service._run_partial(Path("."), *job)
        self.assertNotIn(0, self.service.partials)

    def test_long_story_keeps_live_words_after_a_doubtful_window(self):
        class Gate:
            def __init__(self):
                self.allow = True
                self.calls = 0

            def active_for(self, _channel):
                return True

            def live_verdict(self, *_args):
                self.calls += 1
                return self.allow

        gate = Gate()
        self.service.voiceprints = gate
        self.service.stable_lines = {}
        speak(self.service, 0, 5)
        self.service._run_partial(Path("."), *self.service._next_partial_job())
        self.assertIn(0, self.service.partials)
        # Later in the same story one 1.5 s window looks like someone else.
        gate.allow = False
        speak(self.service, 0, 5)
        self.service._run_partial(Path("."), *self.service._next_partial_job())
        self.assertEqual(self.service.partials[0]["text"], "Wil je (900)")
        self.assertEqual(gate.calls, 1)


if __name__ == "__main__":
    unittest.main()
