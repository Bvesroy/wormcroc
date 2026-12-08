#!/usr/bin/env python3
"""Lightweight stdlib HTTPS smart-link fallback server for wormcroc."""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from urllib.parse import urlsplit

INDEX_PATH = Path(__file__).resolve().parent / "index.html"


def _sanitize_log_path(raw_path: str) -> str:
    """Strip query strings and redact /r/<token> segments before logging."""
    path = urlsplit(raw_path).path
    if path == "/r" or path == "/r/":
        return path
    if path.startswith("/r/"):
        return "/r/[redacted]"
    return path


def _is_landing_path(raw_path: str) -> bool:
    """Return True if the request path should serve the landing page."""
    path = urlsplit(raw_path).path
    if path in ("/", "/index.html", "/r", "/r/"):
        return True
    if path.startswith("/r/") and len(path) > 3:
        # Accept single-segment tokens under /r/<token> (without path traversal)
        token = path[3:]
        return "/" not in token and token not in (".", "..")
    return False


class LandingHandler(BaseHTTPRequestHandler):
    """Serve web/index.html without logging transfer codes or tokens."""

    index_path: Path = INDEX_PATH
    quiet: bool = False

    def _send_landing(self, send_body: bool) -> None:
        if not _is_landing_path(self.path):
            body = b"Not Found\n"
            self.send_response(HTTPStatus.NOT_FOUND)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if send_body:
                self.wfile.write(body)
            return

        try:
            content = self.index_path.read_bytes()
        except OSError:
            body = b"Landing page not found\n"
            self.send_response(HTTPStatus.INTERNAL_SERVER_ERROR)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if send_body:
                self.wfile.write(body)
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "img-src 'self' data:; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        if send_body:
            self.wfile.write(content)

    def do_GET(self) -> None:  # noqa: N802
        self._send_landing(send_body=True)

    def do_HEAD(self) -> None:  # noqa: N802
        self._send_landing(send_body=False)

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        if self.quiet:
            return
        safe_path = _sanitize_log_path(getattr(self, "path", "/"))
        command = getattr(self, "command", "-")
        self.log_message('"%s %s" %s %s', command, safe_path, str(code), str(size))

    def log_message(self, format: str, *args: object) -> None:
        if self.quiet:
            return
        sys.stderr.write(
            f"{self.address_string()} - - [{self.log_date_time_string()}] {format % args}\n"
        )


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    index_path: Path | None = None,
    quiet: bool = False,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer for the wormcroc landing page."""

    class _ConfiguredHandler(LandingHandler):
        pass

    if index_path is not None:
        _ConfiguredHandler.index_path = index_path
    _ConfiguredHandler.quiet = quiet
    return ThreadingHTTPServer((host, port), _ConfiguredHandler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Serve the wormcroc HTTPS smart-link landing page."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind address (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Listen port (default: 8765)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress HTTP request logs",
    )
    args = parser.parse_args(argv)

    server = create_server(host=args.host, port=args.port, quiet=args.quiet)
    bound_host, bound_port = server.server_address[:2]
    if not args.quiet:
        sys.stderr.write(
            f"wormcroc landing server listening on http://{bound_host}:{bound_port}/\n"
        )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
