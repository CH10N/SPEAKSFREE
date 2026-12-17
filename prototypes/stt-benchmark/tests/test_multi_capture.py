import numpy as np

from src.multi_capture import MultiCapture, parse_extra_mic, resample_block
from src.raw_wasapi import RawStreamMetadata


class FakeDevice:
    def __init__(self, on_block, on_error, channels, rate):
        self.on_block, self.on_error = on_block, on_error
        self.channels, self.rate = channels, rate
        self.stopped = False

    def start(self):
        return RawStreamMetadata(channels=self.channels, sample_rate=self.rate)

    def stop(self):
        self.stopped = True

    def send(self, frames, value):
        self.on_block(np.full((frames, self.channels), value, dtype=np.float32))


def build(specs, gains=None):
    devices = []
    blocks = []

    def factory(channels, rate):
        def make(on_block, on_error):
            device = FakeDevice(on_block, on_error, channels, rate)
            devices.append(device)
            return device
        return make

    gains = gains or [0.0] * len(specs)
    capture = MultiCapture(
        [(f"dev{i}", factory(c, r), g) for i, ((c, r), g) in enumerate(zip(specs, gains))],
        on_block=blocks.append,
        on_error=lambda message: None,
        block_ms=50,
    )
    return capture, devices, blocks


def test_two_receivers_become_one_block_with_all_channels():
    capture, (a, b), blocks = build([(4, 48000), (2, 48000)])
    metadata = capture.start()
    assert metadata.channels == 6 and metadata.sample_rate == 48000
    a.send(2400, 0.1)
    assert blocks == []  # waits for the second device
    b.send(2400, 0.2)
    assert len(blocks) == 1 and blocks[0].shape == (2400, 6)
    assert np.allclose(blocks[0][:, :4], 0.1) and np.allclose(blocks[0][:, 4:], 0.2)


def test_dead_device_is_filled_with_silence():
    capture, (a, _b), blocks = build([(2, 48000), (1, 48000)])
    capture.start()
    for _ in range(8):
        a.send(2400, 0.1)
    assert len(blocks) >= 1
    assert np.allclose(blocks[0][:, 2], 0.0)
    assert capture.devices()[1]["filled_frames"] > 0


def test_other_sample_rate_and_gain():
    capture, (a, b), blocks = build([(1, 48000), (1, 44100)], gains=[0.0, 6.0])
    capture.start()
    a.send(2400, 0.1)
    b.send(2205, 0.1)
    assert len(blocks) == 1 and blocks[0].shape == (2400, 2)
    assert abs(float(blocks[0][:, 1].mean()) - 0.1995) < 0.01


def test_stop_stops_every_device():
    capture, devices, _blocks = build([(2, 48000), (2, 48000)])
    capture.start()
    capture.stop()
    assert all(device.stopped for device in devices)


def test_resample_length():
    assert resample_block(np.zeros((441, 1), dtype=np.float32), 44100, 48000).shape == (480, 1)


def test_parse_extra_mic():
    assert parse_extra_mic("HyperX@+6") == ("HyperX", 6.0)
    assert parse_extra_mic("Rode") == ("Rode", 0.0)
