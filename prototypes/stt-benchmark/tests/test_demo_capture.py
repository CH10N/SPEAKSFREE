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


class IdenticalMicsTest(unittest.TestCase):
    def test_split_match_number(self):
        from src.demo_capture import split_match_number
        self.assertEqual(split_match_number("Mojogear#2"), ("Mojogear", 2))
        self.assertEqual(split_match_number("Mojogear"), ("Mojogear", 1))
        self.assertEqual(split_match_number("Mic #x"), ("Mic #x", 1))

    def test_numbers_repeated_names_only(self):
        from src.demo_capture import number_identical_mics
        self.assertEqual(
            number_identical_mics(["Boya", "Boya@+6", "HyperX"]),
            ["Boya#1", "Boya#2@+6", "HyperX"],
        )
        self.assertEqual(number_identical_mics(["Boya#2", "Boya#1"]), ["Boya#2", "Boya#1"])

    def test_find_mic_picks_nth_identical_device(self):
        import sys, types
        from unittest import mock
        from src.demo_capture import find_mic
        devices = [
            {"name": "USB Mic", "max_input_channels": 1, "hostapi": 0, "default_samplerate": 48000},
            {"name": "USB Mic", "max_input_channels": 1, "hostapi": 0, "default_samplerate": 48000},
            {"name": "USB Mic", "max_input_channels": 1, "hostapi": 1, "default_samplerate": 48000},
        ]
        fake = types.SimpleNamespace(
            query_devices=lambda *a, **k: devices,
            query_hostapis=lambda: [{"name": "MME"}, {"name": "Windows WASAPI"}],
        )
        with mock.patch.dict(sys.modules, {"sounddevice": fake}):
            self.assertEqual(find_mic("usb mic")[0], 0)
            self.assertEqual(find_mic("usb mic#2")[0], 1)
            with self.assertRaises(RuntimeError):
                find_mic("usb mic#3")
