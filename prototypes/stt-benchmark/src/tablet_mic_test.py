"""Serve the tablet microphone test page on the local network.

The page checks whether a tablet's Chrome gets the DJI transmitters as separate
channels. It only shows levels; nothing is stored or sent unless the person
presses record, and then the file stays on the tablet.

    python -m src.tablet_mic_test            # http://<this-pc>:8767
"""

from __future__ import annotations

import argparse
import socket
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from .paths import project_path

PAGE_DIR = project_path("web/mictest")


class PageOnlyHandler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        # Only the one page exists; everything else is a 404.
        if self.path.split("?")[0] not in ("/", "/index.html"):
            self.send_error(404)
            return
        self.path = "/index.html"
        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:
        return


def lan_address() -> str | None:
    """Best guess of this computer's wifi address; sends no traffic."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.168.1.1", 9))
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") else address


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Microfoontestpagina voor de tablet.")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args(argv)
    handler = partial(PageOnlyHandler, directory=str(PAGE_DIR))
    server = ThreadingHTTPServer(("0.0.0.0", args.port), handler)
    address = lan_address() or "<ip-van-deze-pc>"
    url = f"http://{address}:{args.port}"
    print(f"Open op de tablet (zelfde wifi): {url}")
    try:
        import segno

        segno.make(url, error="m").terminal(compact=True)
    except Exception:
        pass
    print("Stoppen: Ctrl+C")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
