"""Tests for receive destination selection, collision handling, staging cleanup, and updater mirror fallback."""

from __future__ import annotations

import hashlib
import http.server
import os
import subprocess
import threading
import types

import pytest

from wormcroc import receive, updater


# ---------------------------------------------------------------------------
# Destination Selection
# ---------------------------------------------------------------------------


def test_choose_destination_explicit_dir(tmp_path):
    target = tmp_path / "custom_out"
    chosen = receive.choose_destination(str(target), cfg={}, interactive=False)
    assert chosen == os.path.abspath(target)
    assert os.path.isdir(chosen)


def test_choose_destination_configured_default(tmp_path):
    default_dir = tmp_path / "my_downloads"
    cfg = {"default_receive_dir": str(default_dir)}
    chosen = receive.choose_destination(None, cfg=cfg, interactive=False)
    assert chosen == os.path.abspath(default_dir)
    assert os.path.isdir(chosen)


def test_choose_destination_interactive_choices(tmp_path, monkeypatch):
    dl_dir = tmp_path / "dl"
    cwd_dir = tmp_path / "cwd"
    custom_dir = tmp_path / "custom"
    dl_dir.mkdir()
    cwd_dir.mkdir()

    cfg = {"default_receive_dir": str(dl_dir)}
    monkeypatch.chdir(cwd_dir)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)

    # Choice 1: Default downloads
    monkeypatch.setattr("builtins.input", lambda _p="": "1")
    assert receive.choose_destination(None, cfg=cfg, interactive=True) == os.path.abspath(dl_dir)

    # Choice 2: CWD
    monkeypatch.setattr("builtins.input", lambda _p="": "2")
    assert receive.choose_destination(None, cfg=cfg, interactive=True) == os.path.abspath(cwd_dir)

    # Choice 3: Custom dir
    answers = iter(["3", str(custom_dir)])
    monkeypatch.setattr("builtins.input", lambda _p="": next(answers))
    chosen = receive.choose_destination(None, cfg=cfg, interactive=True)
    assert chosen == os.path.abspath(custom_dir)
    assert os.path.isdir(chosen)


# ---------------------------------------------------------------------------
# Collision Resolution
# ---------------------------------------------------------------------------


def test_resolve_collision_rename_skip_overwrite_ask(tmp_path, monkeypatch):
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "report.txt").write_text("orig", encoding="utf-8")
    (dest / "report (1).txt").write_text("one", encoding="utf-8")

    # rename -> report (2).txt
    renamed = receive.resolve_collision(str(dest), "report.txt", policy="rename")
    assert renamed == os.path.join(str(dest), "report (2).txt")

    # skip -> None
    skipped = receive.resolve_collision(str(dest), "report.txt", policy="skip")
    assert skipped is None

    # overwrite -> original path
    overwritten = receive.resolve_collision(str(dest), "report.txt", policy="overwrite")
    assert overwritten == os.path.join(str(dest), "report.txt")

    # ask -> interactive user selects overwrite / skip / rename
    monkeypatch.setattr("builtins.input", lambda _p="": "o")
    assert receive.resolve_collision(str(dest), "report.txt", policy="ask", interactive=True) == os.path.join(
        str(dest), "report.txt"
    )
    monkeypatch.setattr("builtins.input", lambda _p="": "s")
    assert receive.resolve_collision(str(dest), "report.txt", policy="ask", interactive=True) is None
    monkeypatch.setattr("builtins.input", lambda _p="": "r")
    assert receive.resolve_collision(str(dest), "report.txt", policy="ask", interactive=True) == os.path.join(
        str(dest), "report (2).txt"
    )


# ---------------------------------------------------------------------------
# Staging Directory Cleanup on Interrupted Transfer
# ---------------------------------------------------------------------------


def test_do_recv_cleans_staging_dir_on_failure(tmp_path, monkeypatch, isolated_config):
    dest_dir = tmp_path / "recv_dest"
    dest_dir.mkdir()
    # Pre-existing file must remain untouched
    existing = dest_dir / "keep.txt"
    existing.write_text("safe", encoding="utf-8")

    monkeypatch.setattr(receive, "engine_binary", lambda e: e)
    monkeypatch.setattr(receive, "croc_uses_env_secret", lambda: True)

    def fake_run(cmd, env=None, cwd=None, **kwargs):
        # Simulate partial file written into staging dir before failure
        if cwd and os.path.isdir(cwd):
            with open(os.path.join(cwd, "partial.tmp"), "wb") as f:
                f.write(b"incomplete")
        return subprocess.CompletedProcess(cmd, returncode=1)

    monkeypatch.setattr(subprocess, "run", fake_run)

    rc = receive.do_recv(
        "apple-banana-cherry",
        engine="croc",
        dest=str(dest_dir),
        yes=True,
        interactive=False,
    )
    assert rc == 1
    assert existing.read_text(encoding="utf-8") == "safe"
    # No leftover .wormcroc-staging-* directories or partial.tmp in dest_dir
    leftovers = os.listdir(dest_dir)
    assert leftovers == ["keep.txt"]


# ---------------------------------------------------------------------------
# Updater Mirror Fallback, SHA256SUMS Verification, & Rollback
# ---------------------------------------------------------------------------


def _make_static_handler(files: dict[str, bytes], status: int = 200):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):
            if status != 200:
                self.send_response(status)
                self.end_headers()
                self.wfile.write(b"error")
                return
            rel = self.path.lstrip("/")
            if rel in files:
                data = files[rel]
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()

    return Handler


def _serve(handler_cls):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    host, port = srv.server_address
    return srv, f"http://{host}:{port}"


def test_updater_mirror_fallback_and_sha256_verification(tmp_path, monkeypatch, isolated_config):
    good_script = b'#!/usr/bin/env python3\n__version__ = "9.9.9"\nimport sys\nif "--version" in sys.argv: print("wormcroc 9.9.9")\n'
    good_sha = hashlib.sha256(good_script).hexdigest()
    sums = f"{good_sha}  wormcroc.py\n".encode("utf-8")

    # Primary returns 500; mirror serves valid wormcroc.py + SHA256SUMS
    srv1, url1 = _serve(_make_static_handler({}, status=500))
    srv2, url2 = _serve(_make_static_handler({"wormcroc.py": good_script, "SHA256SUMS": sums}, status=200))

    target = tmp_path / "wormcroc.py"
    target.write_text('#!/usr/bin/env python3\n__version__ = "2.0.0"\n', encoding="utf-8")

    try:
        monkeypatch.setattr(updater, "__file__", str(target))
        monkeypatch.setattr(
            "wormcroc.cli.__file__" if hasattr(updater, "__file__") else "sys.argv",
            [str(target)],
            raising=False,
        )
        cfg = {"mirrors": [url1, url2]}
        args = types.SimpleNamespace(force=True, target=str(target))
        # Patch target resolution if cmd_update inspects sys.argv[0] or __file__
        monkeypatch.setattr("sys.argv", [str(target)])
        rc = updater.cmd_update(args, cfg=cfg)
        assert rc == 0
        assert '__version__ = "9.9.9"' in target.read_text(encoding="utf-8")
    finally:
        srv1.shutdown()
        srv1.server_close()
        srv2.shutdown()
        srv2.server_close()


def test_updater_rejects_corrupted_download(tmp_path, monkeypatch, isolated_config):
    good_script = b'#!/usr/bin/env python3\n__version__ = "9.9.9"\n'
    corrupted_script = b'#!/usr/bin/env python3\n__version__ = "9.9.9" # tampered\n'
    wrong_sha = hashlib.sha256(good_script).hexdigest()
    sums = f"{wrong_sha}  wormcroc.py\n".encode("utf-8")

    srv, url = _serve(_make_static_handler({"wormcroc.py": corrupted_script, "SHA256SUMS": sums}, status=200))
    target = tmp_path / "wormcroc.py"
    orig_content = '#!/usr/bin/env python3\n__version__ = "2.0.0"\n'
    target.write_text(orig_content, encoding="utf-8")

    try:
        monkeypatch.setattr("sys.argv", [str(target)])
        cfg = {"mirrors": [url]}
        args = types.SimpleNamespace(force=True, target=str(target))
        with pytest.raises(SystemExit) as exc_info:
            updater.cmd_update(args, cfg=cfg)
        assert exc_info.value.code != 0
        assert target.read_text(encoding="utf-8") == orig_content
    finally:
        srv.shutdown()
        srv.server_close()


def test_updater_rolls_back_on_post_update_failure(tmp_path, monkeypatch, isolated_config):
    # Valid Python syntax, valid SHA256SUMS, but `--version` exits non-zero!
    bad_runtime_script = b'#!/usr/bin/env python3\n__version__ = "9.9.9"\nimport sys\nsys.exit(42)\n'
    sha = hashlib.sha256(bad_runtime_script).hexdigest()
    sums = f"{sha}  wormcroc.py\n".encode("utf-8")

    srv, url = _serve(_make_static_handler({"wormcroc.py": bad_runtime_script, "SHA256SUMS": sums}, status=200))
    target = tmp_path / "wormcroc.py"
    orig_content = '#!/usr/bin/env python3\n__version__ = "2.0.0"\n'
    target.write_text(orig_content, encoding="utf-8")

    try:
        monkeypatch.setattr("sys.argv", [str(target)])
        cfg = {"mirrors": [url]}
        args = types.SimpleNamespace(force=True, target=str(target))
        with pytest.raises(SystemExit) as exc_info:
            updater.cmd_update(args, cfg=cfg)
        assert exc_info.value.code != 0
        # Must have rolled back to the original content
        assert target.read_text(encoding="utf-8") == orig_content
    finally:
        srv.shutdown()
        srv.server_close()
