import time

import numpy as np

from src.table_mic import TableMic, TableSettings


RATE = 16000


def speech(seconds, level=0.1):
    rng = np.random.default_rng(0)
    return (rng.standard_normal(int(seconds * RATE)) * level).astype(np.float32)


def test_parts_already_shown_by_a_personal_mic_are_muted():
    table = TableMic(channel=2, sample_rate=RATE)
    start = 1000.0
    table.remember_shown(start + 0.0, start + 2.0)  # a DJI showed the first 2 s
    cleaned = table.filter(start, speech(5.0))
    assert cleaned is not None
    assert np.abs(cleaned[: int(2.0 * RATE)]).max() < 1e-6
    assert np.abs(cleaned[int(2.5 * RATE) :]).mean() > 0.05


def test_table_sentence_fully_covered_by_personal_mics_is_dropped():
    table = TableMic(channel=2, sample_rate=RATE)
    table.remember_shown(999.0, 1004.0)
    assert table.filter(1000.0, speech(3.0)) is None
    assert table.dropped == 1


def test_nothing_shown_means_table_text_is_kept_whole():
    table = TableMic(channel=2, sample_rate=RATE)
    samples = speech(2.0)
    cleaned = table.filter(1000.0, samples)
    assert cleaned is not None and np.allclose(cleaned, samples)


def test_quiet_leftover_is_not_worth_a_line():
    table = TableMic(channel=2, sample_rate=RATE)
    table.remember_shown(1000.0, 1001.8)
    assert table.filter(1000.0, speech(2.0)) is None  # only 0.2 s - pad left


def test_table_waits_for_personal_mics_but_not_forever():
    table = TableMic(channel=2, sample_rate=RATE, settings=TableSettings(max_wait_seconds=0.2))
    table.park("zin")
    assert table.ready(personal_busy=True) == []
    time.sleep(0.25)
    assert table.ready(personal_busy=True) == ["zin"]
    table.park("nog een")
    assert table.ready(personal_busy=False) == ["nog een"]
