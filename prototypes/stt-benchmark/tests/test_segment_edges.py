import unittest

import numpy as np

from src.live_app import ChannelSegmenter, dutch_cleanup


def rms(block):
    return float(np.sqrt(np.mean(np.square(block))))


class SegmentEdgeTests(unittest.TestCase):
    def make(self, **kwargs):
        options = dict(
            channel=0, sample_rate=1000, noise_margin_db=12, minimum_voice_dbfs=-50,
            silence_ms=300, calibration_ms=200, start_hold_ms=100, min_speech_ms=100,
        )
        options.update(kwargs)
        return ChannelSegmenter(**options)

    def calibrate(self, segmenter):
        quiet = np.full(100, 0.001, dtype=np.float32)
        segmenter.process(quiet, rms(quiet))
        segmenter.process(quiet, rms(quiet))
        self.assertTrue(segmenter.calibrated)

    def test_soft_start_before_threshold_is_kept(self):
        segmenter = self.make(pre_roll_ms=400)
        self.calibrate(segmenter)
        soft = np.full(50, 0.002, dtype=np.float32)  # below the start threshold
        soft[0] = 0.5  # marker so we can find it back
        loud = np.full(50, 0.2, dtype=np.float32)
        quiet = np.full(50, 0.0, dtype=np.float32)
        segmenter.process(soft, rms(np.full(50, 0.002)))
        for _ in range(4):
            segmenter.process(loud, rms(loud))
        result = None
        for _ in range(10):
            result = segmenter.process(quiet, 0.0) or result
        self.assertIsNotNone(result)
        self.assertIn(0.5, result.samples)  # the soft onset made it into the sentence

    def test_long_speech_is_split_at_quietest_moment(self):
        segmenter = self.make(pre_roll_ms=0, max_seconds=3.0)
        self.calibrate(segmenter)
        loud = np.full(50, 0.2, dtype=np.float32)
        dip = np.full(50, 0.05, dtype=np.float32)  # breath, still above the stop level
        pieces = []
        sent = 0
        for index in range(80):
            block = dip if index == 50 else loud
            sent += block.size
            result = segmenter.process(block, rms(block))
            if result is not None:
                pieces.append(result)
        self.assertEqual(len(pieces), 1)
        first = pieces[0].samples
        self.assertAlmostEqual(float(first[-1]), 0.05, places=5)  # cut right at the breath
        self.assertTrue(segmenter.active)  # the rest continues as the next piece
        self.assertEqual(first.size + segmenter.active_frames, sent - 100)  # minus start hold

    def test_subtitle_artefact_without_copyright_sign(self):
        self.assertEqual(dutch_cleanup("TV GELDERLAND 2021."), "")
        self.assertEqual(
            dutch_cleanup("Ik keek naar TV Gelderland in 2021."),
            "Ik keek naar TV Gelderland in 2021.",
        )


if __name__ == "__main__":
    unittest.main()
