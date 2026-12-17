import unittest

import numpy as np

from src.demo_capture import CALIBRATION_SECONDS, _ClipPlayer


class ClipPlayerTest(unittest.TestCase):
    def setUp(self):
        self.rate = 1000
        self.clips = [np.full(500, 0.5, dtype=np.float32), np.full(500, -0.5, dtype=np.float32)]

    def test_starts_quiet_for_calibration(self):
        player = _ClipPlayer(self.clips, self.rate, alternate=True)
        block = player.read(int(CALIBRATION_SECONDS * self.rate))
        self.assertEqual(block.shape[1], 2)
        self.assertEqual(float(np.abs(block).max()), 0.0)

    def test_alternates_speakers(self):
        player = _ClipPlayer(self.clips, self.rate, alternate=True)
        player.read(int(CALIBRATION_SECONDS * self.rate))
        audio = player.read(6000)
        speech = np.abs(audio) > 0
        self.assertTrue(speech[:, 0].any())
        self.assertTrue(speech[:, 1].any())
        self.assertFalse((speech[:, 0] & speech[:, 1]).any())

    def test_mic_mode_keeps_recordings_on_speaker_two(self):
        player = _ClipPlayer(self.clips, self.rate, alternate=False)
        player.read(int(CALIBRATION_SECONDS * self.rate))
        audio = player.read(6000)
        self.assertEqual(float(np.abs(audio[:, 0]).max()), 0.0)
        self.assertGreater(float(np.abs(audio[:, 1]).max()), 0.0)

    def test_reads_exact_block_sizes(self):
        player = _ClipPlayer(self.clips, self.rate, alternate=True)
        for frames in (1, 37, 50, 999, 2500):
            self.assertEqual(player.read(frames).shape, (frames, 2))


if __name__ == "__main__":
    unittest.main()
