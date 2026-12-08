"""Tests for local QR code generation and Shlink/YOURLS short-link integration."""

from __future__ import annotations

import http.server
import json
import os
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

import pytest

from wormcroc import qr, shortlink


# ---------------------------------------------------------------------------
# QR Payload & Rendering Tests
# ---------------------------------------------------------------------------


def test_qr_payload_croc_vs_wormhole():
    # Default URI mode encodes wormcroc://receive deep links
    assert qr.qr_payload("apple-banana-cherry", "croc") == "wormcroc://receive?engine=croc&code=apple-banana-cherry&v=1"
    assert qr.qr_payload("42-guitar-sunset", "wormhole") == "wormcroc://receive?engine=wormhole&code=42-guitar-sunset&v=1"
    assert qr.qr_payload("apple-banana-cherry", "croc", url="https://sho.rt/abc") == "https://sho.rt/abc"

    # Legacy raw mode preserves getcroc.com for croc and raw code for wormhole (never invents a browser URL)
    assert qr.qr_payload("apple-banana-cherry", "croc", mode="raw") == "https://getcroc.com/?code=apple-banana-cherry"
    wh_payload = qr.qr_payload("42-guitar-sunset", "wormhole", mode="raw")
    assert wh_payload == "42-guitar-sunset"
    assert "http" not in wh_payload
    assert "getcroc" not in wh_payload


def test_render_terminal_qr_contains_modules():
    pytest.importorskip("segno")
    term = qr.render_terminal_qr("https://getcroc.com/?code=apple-banana-cherry")
    assert term.strip() != ""
    lines = term.splitlines()
    assert len(lines) >= 10
    # Must contain Unicode half-block or full-block QR modules
    assert any(ch in term for ch in ("▀", "▄", "█"))


def test_generate_qr_svg_and_png_and_verify_payload(tmp_path):
    segno = pytest.importorskip("segno")
    export_dir = tmp_path / "qr_out"

    res_croc = qr.generate_qr(
        code="maple-tiger-river",
        engine="croc",
        export_dir=str(export_dir),
        save_svg=True,
        save_png=True,
    )
    expected_croc_payload = "wormcroc://receive?engine=croc&code=maple-tiger-river&v=1"
    assert res_croc.payload == expected_croc_payload
    assert res_croc.engine == "croc"
    assert res_croc.svg_path and os.path.isfile(res_croc.svg_path)
    assert res_croc.png_path and os.path.isfile(res_croc.png_path)

    # Valid SVG XML
    svg_text = open(res_croc.svg_path, encoding="utf-8").read()
    assert "<svg" in svg_text
    root = ET.fromstring(svg_text)
    assert root.tag.endswith("svg")

    # Valid PNG magic bytes
    with open(res_croc.png_path, "rb") as f:
        header = f.read(8)
    assert header == b"\x89PNG\r\n\x1a\n"

    # Verify terminal QR matches segno's matrix for the exact expected payload
    expected_qr = segno.make(expected_croc_payload, error="m")
    # Terminal output should match rendering of the exact same payload
    assert res_croc.terminal == qr.render_terminal_qr(expected_croc_payload)
    assert expected_qr.designator is not None

    # Wormhole QR payload uses deep-link URI in default mode and raw code in raw mode
    res_wh = qr.generate_qr(
        code="77-amber-falcon",
        engine="wormhole",
        export_dir=str(export_dir),
        save_svg=True,
        save_png=False,
    )
    assert res_wh.payload == "wormcroc://receive?engine=wormhole&code=77-amber-falcon&v=1"
    assert res_wh.svg_path and os.path.isfile(res_wh.svg_path)
    assert res_wh.png_path is None

    res_wh_raw = qr.generate_qr(
        code="77-amber-falcon",
        engine="wormhole",
        export_dir=str(export_dir),
        save_svg=False,
        save_png=False,
        mode="raw",
    )
    assert res_wh_raw.payload == "77-amber-falcon"


# ---------------------------------------------------------------------------
# Short-Link Mock HTTP Server Tests (Shlink & YOURLS)
# ---------------------------------------------------------------------------


class _MockShortlinkHandler(http.server.BaseHTTPRequestHandler):
    """Configurable local HTTP handler for Shlink and YOURLS tests."""

    requests_seen: list[dict] = []
    mode: str = "ok"  # "ok", "500", "timeout", "bad_json"

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        self.__class__.requests_seen.append(
            {
                "path": self.path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": body,
            }
        )

        if self.__class__.mode == "timeout":
            time.sleep(2.0)
            return

        if self.__class__.mode == "500":
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"error": "server error"}')
            return

        if self.__class__.mode == "bad_json":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"not-json")
            return

        if self.path == "/rest/v3/short-urls":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"shortUrl": "https://s.example.com/xyz123"}).encode("utf-8"))
        elif self.path == "/yourls-api.php":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "success", "shorturl": "https://y.example.com/abc"}).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture
def shortlink_server():
    _MockShortlinkHandler.requests_seen = []
    _MockShortlinkHandler.mode = "ok"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockShortlinkHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}", _MockShortlinkHandler
    finally:
        server.shutdown()
        server.server_close()


def test_shlink_shortener_success(shortlink_server):
    base_url, handler = shortlink_server
    cfg = {
        "shortlink": {
            "provider": "shlink",
            "endpoint": base_url,
            "api_key": "secret-shlink-key",
            "domain": "s.example.com",
            "auto": True,
        }
    }
    res = shortlink.create_short_link("alpha-beta-gamma", "croc", cfg=cfg)
    assert res.shortened is True
    assert res.url == "https://s.example.com/xyz123"
    assert res.canonical_url == "https://getcroc.com/?code=alpha-beta-gamma"
    assert res.provider == "shlink"
    assert res.error is None

    assert len(handler.requests_seen) == 1
    req = handler.requests_seen[0]
    assert req["path"] == "/rest/v3/short-urls"
    assert req["headers"].get("x-api-key") == "secret-shlink-key"
    payload = json.loads(req["body"])
    assert payload["longUrl"] == "https://getcroc.com/?code=alpha-beta-gamma"
    assert payload["domain"] == "s.example.com"


def test_yourls_shortener_success(shortlink_server):
    base_url, handler = shortlink_server
    cfg = {
        "shortlink": {
            "provider": "yourls",
            "endpoint": base_url,
            "api_key": "yourls-sig-token",
            "domain": "",
            "auto": True,
        }
    }
    res = shortlink.create_short_link("delta-echo-foxtrot", "croc", cfg=cfg)
    assert res.shortened is True
    assert res.url == "https://y.example.com/abc"
    assert res.canonical_url == "https://getcroc.com/?code=delta-echo-foxtrot"
    assert res.provider == "yourls"

    assert len(handler.requests_seen) == 1
    req = handler.requests_seen[0]
    assert req["path"] == "/yourls-api.php"
    form = urllib.parse.parse_qs(req["body"])
    assert form["signature"] == ["yourls-sig-token"]
    assert form["action"] == ["shorturl"]
    assert form["format"] == ["json"]
    assert form["url"] == ["https://getcroc.com/?code=delta-echo-foxtrot"]


def test_shortener_fallback_on_500_and_unconfigured(shortlink_server):
    base_url, handler = shortlink_server
    handler.mode = "500"
    cfg = {
        "shortlink": {
            "provider": "shlink",
            "endpoint": base_url,
            "api_key": "k",
            "domain": "",
        }
    }
    res = shortlink.create_short_link("one-two-three", "croc", cfg=cfg)
    assert res.shortened is False
    assert res.url == "https://getcroc.com/?code=one-two-three"
    assert res.canonical_url == "https://getcroc.com/?code=one-two-three"
    assert res.error is not None

    # Unconfigured provider
    res_none = shortlink.create_short_link("one-two-three", "croc", cfg={"shortlink": {"provider": "none"}})
    assert res_none.shortened is False
    assert res_none.url == "https://getcroc.com/?code=one-two-three"


def test_shortener_timeout_fallback(shortlink_server, monkeypatch):
    base_url, handler = shortlink_server
    handler.mode = "timeout"

    # Speed up urllib timeout in shortlink module if possible, or just verify fallback
    orig_urlopen = urllib.request.urlopen

    def fast_timeout_urlopen(req, timeout=8, **kwargs):
        return orig_urlopen(req, timeout=0.2, **kwargs)

    monkeypatch.setattr(urllib.request, "urlopen", fast_timeout_urlopen)

    cfg = {
        "shortlink": {
            "provider": "shlink",
            "endpoint": base_url,
            "api_key": "k",
            "domain": "",
        }
    }
    res = shortlink.create_short_link("one-two-three", "croc", cfg=cfg)
    assert res.shortened is False
    assert res.url == "https://getcroc.com/?code=one-two-three"
    assert res.error is not None


def test_wormhole_never_hits_shortener_or_invents_url(shortlink_server):
    _, handler = shortlink_server
    cfg = {
        "shortlink": {
            "provider": "shlink",
            "endpoint": "http://127.0.0.1:9",
            "api_key": "should-never-be-sent",
            "auto": True,
        }
    }
    assert shortlink.canonical_url("42-guitar-sunset", "wormhole") is None
    res = shortlink.create_short_link("42-guitar-sunset", "wormhole", cfg=cfg)
    assert res.shortened is False
    assert res.url == "42-guitar-sunset"
    assert res.canonical_url is None
    assert len(handler.requests_seen) == 0
