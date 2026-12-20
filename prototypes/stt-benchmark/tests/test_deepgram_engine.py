from src.cloud_compare import summarize
from src.engines.deepgram_engine import parse_stream_message, transcript_from_prerecorded
from src.paths import load_json


def test_prerecorded_transcript():
    payload = {"results": {"channels": [{"alternatives": [{"transcript": " Hallo oma "}]}]}}
    assert transcript_from_prerecorded(payload) == "Hallo oma"
    assert transcript_from_prerecorded({}) == ""


def test_stream_message_final_and_partial():
    final = parse_stream_message({
        "type": "Results", "is_final": True, "start": 1.0, "duration": 2.5,
        "channel": {"alternatives": [{"transcript": "goedemiddag"}]},
    })
    assert final == {"kind": "final", "text": "goedemiddag", "audio_end_seconds": 3.5}
    partial = parse_stream_message({
        "type": "Results", "is_final": False, "start": 0, "duration": 1,
        "channel": {"alternatives": [{"transcript": "goede"}]},
    })
    assert partial["kind"] == "partial"


def test_stream_message_ignores_empty_and_metadata():
    assert parse_stream_message({"type": "Metadata"}) is None
    assert parse_stream_message({
        "type": "Results", "channel": {"alternatives": [{"transcript": ""}]},
    }) is None


def test_cloud_engines_are_separate_from_local_list():
    local = load_json("config/models.json")["engines"]
    cloud = load_json("config/cloud.json")["engines"]
    assert not set(local) & set(cloud)
    assert all(entry["kind"] == "deepgram" for entry in cloud.values())


def test_summarize_weighted_wer_and_lag():
    payload = {"records": [
        {"exit_status": "ok", "reference_words": 10, "substitutions": 1, "deletions": 0,
         "insertions": 0, "audio_seconds": 30,
         "partial_events": [{"kind": "final", "lag_seconds": 0.4},
                            {"kind": "partial", "lag_seconds": 0.2}]},
        {"exit_status": "ok", "reference_words": 30, "substitutions": 0, "deletions": 1,
         "insertions": 0, "audio_seconds": 30,
         "partial_events": [{"kind": "final", "lag_seconds": 0.6}]},
        {"exit_status": "error"},
    ]}
    s = summarize(payload)
    assert s["clips"] == 2 and s["failed"] == 1
    assert abs(s["wer"] - 0.05) < 1e-9
    assert abs(s["final_lag_median"] - 0.5) < 1e-9
    assert s["audio_minutes"] == 1.0


def test_tablet_mic_test_serves_only_the_page():
    import threading
    import urllib.error
    import urllib.request
    from functools import partial
    from http.server import ThreadingHTTPServer

    from src.tablet_mic_test import PAGE_DIR, PageOnlyHandler

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(PageOnlyHandler, directory=str(PAGE_DIR)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        body = urllib.request.urlopen(base + "/").read().decode("utf-8")
        assert "Microfoontest" in body
        try:
            urllib.request.urlopen(base + "/../src/paths.py")
            raise AssertionError("other files must not be served")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
    finally:
        server.shutdown()
