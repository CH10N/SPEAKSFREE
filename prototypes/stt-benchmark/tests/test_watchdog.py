import threading

from src.live_app import DjiLiveService


def watchdog_service(running: bool, want_running: bool, last_block_at: float):
    service = object.__new__(DjiLiveService)
    service.lock = threading.RLock()
    service.running = running
    service.want_running = want_running
    service.last_block_at = last_block_at
    service.last_reconnect_try = 0.0
    service.audio_reconnects = 0
    service.audio_recovering = False
    service.audio_error = None
    service.engine = None
    service.partial_engine = None
    service.reconnect_calls = 0

    def reconnect():
        service.reconnect_calls += 1
        service.running = True
        service.last_block_at = 1000.0

    service.reconnect = reconnect
    return service


def test_dropped_microphone_comes_back_by_itself():
    service = watchdog_service(running=False, want_running=True, last_block_at=0.0)
    service._watchdog_tick(100.0)
    assert service.reconnect_calls == 1
    assert service.audio_reconnects == 1
    assert service.health() == "ok"


def test_stalled_stream_is_restarted():
    service = watchdog_service(running=True, want_running=True, last_block_at=90.0)
    service._watchdog_tick(100.0)
    assert service.reconnect_calls == 1


def test_stop_on_purpose_is_left_alone():
    service = watchdog_service(running=False, want_running=False, last_block_at=0.0)
    service._watchdog_tick(100.0)
    assert service.reconnect_calls == 0
    assert service.health() == "ok"


def test_failed_reconnect_retries_later_and_reports_audio():
    service = watchdog_service(running=False, want_running=True, last_block_at=0.0)

    def broken():
        service.reconnect_calls += 1
        raise RuntimeError("DJI Mic 3 niet gevonden")

    service.reconnect = broken
    service._watchdog_tick(100.0)
    assert service.health() == "audio"
    assert "USB" in service.audio_error
    service._watchdog_tick(102.0)  # too soon: waits 5 s between tries
    assert service.reconnect_calls == 1
    service._watchdog_tick(106.0)
    assert service.reconnect_calls == 2


def test_model_restart_shows_in_health():
    service = watchdog_service(running=True, want_running=True, last_block_at=100.0)
    service.engine = type("Engine", (), {"restarting": True})()
    assert service.health() == "model"
