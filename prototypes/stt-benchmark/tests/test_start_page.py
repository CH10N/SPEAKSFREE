import importlib.util

import pytest

from src.live_app import build_parser, qr_svg, start_page_html

# The QR code needs segno (in requirements.txt). Without it the app shows the
# address only, so these two tests are skipped instead of failing.
needs_segno = pytest.mark.skipif(
    importlib.util.find_spec("segno") is None,
    reason="segno not installed: no QR code (pip install -r requirements.txt)",
)


@needs_segno
def test_start_page_shows_tablet_address_and_local_qr():
    html = start_page_html("http://192.168.1.20:8765/tablet")
    assert "http://192.168.1.20:8765/tablet" in html
    assert "<svg" in html  # QR made locally, no web service
    assert "http" not in html.split("<svg", 1)[1].split("</svg>", 1)[0].replace("http://www.w3.org/2000/svg", "")


def test_start_page_without_wifi_explains():
    html = start_page_html(None)
    assert "wifi" in html
    assert "<svg" not in html


@needs_segno
def test_qr_svg_is_svg():
    assert qr_svg("http://10.0.0.2:8765/tablet").lstrip().startswith("<svg")


def test_start_page_flag():
    assert build_parser().parse_args(["--start-page"]).start_page is True


def test_kerst_flag():
    assert build_parser().parse_args(["--kerst"]).kerst is True

