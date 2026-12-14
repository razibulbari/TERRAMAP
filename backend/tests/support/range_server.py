"""A local HTTP server that supports byte ranges.

Some HTTP servers ignore the Range header. This one answers 206 for a valid range
and 200 for a full request, so a test can show both behaviours. It binds to
loopback on an ephemeral port and serves one directory.
"""

from __future__ import annotations

import http.server
import threading
from pathlib import Path
from typing import Callable


class RangeRequestHandler(http.server.SimpleHTTPRequestHandler):
    """SimpleHTTPRequestHandler plus single-range support and a request count."""

    requests: list[tuple[str, str | None]] = []
    ignore_ranges: bool = False

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return None

    def do_GET(self) -> None:  # noqa: N802
        type(self).requests.append((self.path, self.headers.get("Range")))
        if self.ignore_ranges:
            return super().do_GET()

        path = (Path(self.directory) / self.path.lstrip("/")).resolve()
        if not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        header = self.headers.get("Range")
        if not header or not header.startswith("bytes="):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            self.wfile.write(path.read_bytes())
            return

        spec = header.split("=", 1)[1]
        start_text, _, end_text = spec.partition("-")
        try:
            start = int(start_text) if start_text else 0
            end = int(end_text) if end_text else size - 1
        except ValueError:
            self.send_error(416)
            return
        end = min(end, size - 1)
        if start > end or start >= size:
            self.send_error(416)
            return
        payload = path.read_bytes()[start : end + 1]
        self.send_response(206)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def serve(directory: Path, *, ignore_ranges: bool = False) -> tuple[http.server.ThreadingHTTPServer, str]:
    """Start the server on 127.0.0.1 and return it with its base URL."""
    handler: Callable[..., RangeRequestHandler] = lambda *args, **kwargs: RangeRequestHandler(  # noqa: E731
        *args, directory=str(directory), **kwargs
    )
    RangeRequestHandler.requests = []
    RangeRequestHandler.ignore_ranges = ignore_ranges
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}"
