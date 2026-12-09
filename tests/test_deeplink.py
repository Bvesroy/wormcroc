"""Tests for one-scan QR-to-terminal deep-link URI handling and OS URL handlers."""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from wormcroc import deeplink
from wormcroc.config import DEFAULT_CONFIG


# ---------------------------------------------------------------------------
# 1. build_receive_uri & parse_receive_uri
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("engine", ["croc", "wormhole"])
@pytest.mark.parametrize("transfer_type", [None, "file", "text", "folder"])
def test_build_and_parse_receive_uri_roundtrip(engine, transfer_type):
    code = "42-delta-foxtrot"
    uri = deeplink.build_receive_uri(code, engine, transfer_type=transfer_type)
    assert uri.startswith("wormcroc://receive?")
    assert f"engine={engine}" in uri
    assert f"code={code}" in uri
    assert "v=1" in uri

    intent = deeplink.parse_receive_uri(uri)
    assert intent.engine == engine
    assert intent.code == code
    assert intent.transfer_type == transfer_type
    assert intent.version == "1"


def test_build_receive_uri_landing_base_uses_fragment():
    url = deeplink.build_receive_uri(
        "7-amber-river",
        "croc",
        transfer_type="file",
        landing_base="https://bvesroy.github.io/wormcroc/r/",
    )
    assert url == "https://bvesroy.github.io/wormcroc/r/#engine=croc&code=7-amber-river&v=1&type=file"
    assert "?" not in url


# ---------------------------------------------------------------------------
# 2. Malicious QR parameters & injection attempts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_uri",
    [
        "wormcroc://receive?engine=croc&code=a-b-c;rm -rf /",
        "wormcroc://receive?engine=croc&code=a-b-c;rm%20-rf%20/",
        "wormcroc://receive?engine=croc&code=$(whoami)-test",
        "wormcroc://receive?engine=croc&code=`id`-test",
        "wormcroc://receive?engine=croc&code=../etc/passwd",
        "wormcroc://receive?engine=bash&code=1-alpha-bravo",
        "wormcroc://receive?engine=croc&code=1-alpha-bravo&cmd=evil",
        "javascript:alert(1)",
        "http://evil.example/receive?engine=croc&code=1-alpha-bravo",
        "wormcroc://send?engine=croc&code=1-alpha-bravo",
        "wormcroc://receive?engine=croc&code=",
        "wormcroc://receive?engine=croc&code=singleword",
        "wormcroc://receive?engine=croc&code=1-2-3-4-5-6-7-8-9-10-11-12-13-14",
        "wormcroc://receive?engine=croc&code=1-alpha-bravo&v=2",
        "wormcroc://receive?engine=croc&code=1-alpha-bravo&type=exec",
        "wormcroc://receive?engine=croc&code=1-alpha-bravo&engine=wormhole",
        "wormcroc://receive?engine=croc&code=1-alpha-bravo#frag",
        "wormcroc://user@receive?engine=croc&code=1-alpha-bravo",
        "wormcroc://receive?engine=croc&code=1-alpha\nbravo",
        "",
    ],
)
def test_parse_receive_uri_rejects_malicious_and_malformed(bad_uri):
    with pytest.raises(ValueError):
        deeplink.parse_receive_uri(bad_uri)


@pytest.mark.parametrize(
    "bad_code",
    [
        "",
        "singleword",
        "a-b-c;rm -rf /",
        "$(whoami)-a",
        "`id`-a",
        "../etc/passwd",
        "1-alpha\nbravo",
    ],
)
def test_build_receive_uri_rejects_malformed_codes(bad_code):
    with pytest.raises(ValueError):
        deeplink.build_receive_uri(bad_code, "croc")


def test_build_receive_uri_rejects_invalid_engine():
    with pytest.raises(ValueError):
        deeplink.build_receive_uri("1-alpha-bravo", "bash")


# ---------------------------------------------------------------------------
# 3. detect_terminal, handler_status, and register_url_handler
# ---------------------------------------------------------------------------


def test_detect_terminal_linux(monkeypatch):
    monkeypatch.delenv("PREFIX", raising=False)
    monkeypatch.setattr(deeplink, "_platform_name", lambda: "linux")
    monkeypatch.setattr(
        deeplink.shutil,
        "which",
        lambda name: "/usr/bin/gnome-terminal" if name == "gnome-terminal" else None,
    )
    assert deeplink.detect_terminal() == ["gnome-terminal", "--"]


def test_register_and_status_linux(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PREFIX", raising=False)
    monkeypatch.setattr(deeplink, "_platform_name", lambda: "linux")
    monkeypatch.setattr(
        deeplink.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"xterm", "wormcroc"} else None,
    )

    before = deeplink.handler_status()
    assert before["platform"] == "linux"
    assert before["registered"] is False

    res = deeplink.register_url_handler(wormcroc_bin="/usr/local/bin/wormcroc")
    assert res["platform"] == "linux"
    assert res["registered"] is True
    desktop_file = Path(res["target"])
    assert desktop_file.is_file()
    content = desktop_file.read_text(encoding="utf-8")
    assert "MimeType=x-scheme-handler/wormcroc;" in content
    assert "Exec=/usr/local/bin/wormcroc launch-uri %u" in content

    after = deeplink.handler_status()
    assert after["registered"] is True
    assert after["terminal"] == ["xterm", "-e"]


def test_register_and_status_termux_consent(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("PREFIX", "/data/data/com.termux/files/usr")
    monkeypatch.setattr(
        deeplink.shutil,
        "which",
        lambda name: "/data/data/com.termux/files/usr/bin/am" if name == "am" else None,
    )

    props = tmp_path / ".termux" / "termux.properties"

    # Without consent: must NOT write termux.properties
    no_consent = deeplink.register_url_handler(consent_termux=False)
    assert no_consent["platform"] == "termux"
    assert no_consent["registered"] is False
    assert no_consent["needs_consent"] is True
    assert not props.exists()
    assert deeplink.handler_status()["registered"] is False

    # With consent: writes allow-external-apps = true idempotently
    with_consent = deeplink.register_url_handler(consent_termux=True)
    assert with_consent["registered"] is True
    assert with_consent["needs_consent"] is False
    assert props.is_file()
    assert "allow-external-apps = true" in props.read_text(encoding="utf-8")
    assert deeplink.handler_status()["registered"] is True

    # Calling again remains idempotent (single setting line)
    deeplink.register_url_handler(consent_termux=True)
    lines = [ln for ln in props.read_text(encoding="utf-8").splitlines() if "allow-external-apps" in ln]
    assert len(lines) == 1


def test_register_and_status_macos_bundle_structure(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("PREFIX", raising=False)
    monkeypatch.setattr(deeplink, "_platform_name", lambda: "macos")

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd and cmd[0] == "osacompile":
            app_out = Path(cmd[cmd.index("-o") + 1])
            contents = app_out / "Contents"
            contents.mkdir(parents=True, exist_ok=True)
            with open(contents / "Info.plist", "wb") as f:
                plistlib.dump({"CFBundleName": "applet"}, f)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(deeplink.subprocess, "run", fake_run)

    before = deeplink.handler_status()
    assert before["platform"] == "macos"
    assert before["registered"] is False

    res = deeplink.register_url_handler(wormcroc_bin="/usr/local/bin/wormcroc")
    assert res["platform"] == "macos"
    assert res["registered"] is True
    assert any(c[0] == "osacompile" for c in calls)

    app_bundle = Path(res["target"])
    plist_path = app_bundle / "Contents" / "Info.plist"
    assert plist_path.is_file()
    with open(plist_path, "rb") as f:
        plist = plistlib.load(f)
    assert plist["CFBundleIdentifier"] == "com.wormcroc.handler"
    url_types = plist.get("CFBundleURLTypes") or []
    assert any("wormcroc" in (entry.get("CFBundleURLSchemes") or []) for entry in url_types)

    after = deeplink.handler_status()
    assert after["registered"] is True
    assert Path(after["target"]) == app_bundle


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS osacompile test only runs on Darwin")
def test_register_and_status_macos_osacompile_bundle(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PREFIX", raising=False)

    before = deeplink.handler_status()
    assert before["platform"] == "macos"
    assert before["registered"] is False

    try:
        res = deeplink.register_url_handler(wormcroc_bin="/usr/local/bin/wormcroc")
    except subprocess.CalledProcessError as exc:
        if "-2741" in (exc.stderr or ""):
            pytest.skip("osacompile cannot load StandardAdditions.osax in sandboxed environment")
        raise

    assert res["platform"] == "macos"
    assert res["registered"] is True

    app_bundle = Path(res["target"])
    plist_path = app_bundle / "Contents" / "Info.plist"
    assert app_bundle.is_dir()
    assert plist_path.is_file()

    with open(plist_path, "rb") as f:
        plist = plistlib.load(f)
    assert plist["CFBundleIdentifier"] == "com.wormcroc.handler"
    url_types = plist.get("CFBundleURLTypes") or []
    assert any("wormcroc" in (entry.get("CFBundleURLSchemes") or []) for entry in url_types)

    after = deeplink.handler_status()
    assert after["registered"] is True
    assert Path(after["target"]) == app_bundle


# ---------------------------------------------------------------------------
# 4. handle_receive_uri (unit / mocked do_recv)
# ---------------------------------------------------------------------------


def test_handle_receive_uri_invalid_uri_returns_nonzero(capsys):
    rc = deeplink.handle_receive_uri("wormcroc://receive?engine=bash&code=bad;cmd")
    assert rc == 1
    captured = capsys.readouterr()
    assert "invalid wormcroc uri" in captured.err.lower()


def test_handle_receive_uri_missing_engine_returns_nonzero(capsys):
    rc = deeplink.handle_receive_uri("wormcroc://receive?code=1-alpha-bravo")
    assert rc == 1
    captured = capsys.readouterr()
    assert "invalid engine" in captured.err.lower()


def test_handle_receive_uri_calls_do_recv_automatically(tmp_path, monkeypatch, isolated_config):
    from wormcroc import receive

    calls = []

    def fake_do_recv(code, engine=None, dest=None, yes=False, cfg=None, interactive=False):
        calls.append(
            {
                "code": code,
                "engine": engine,
                "dest": dest,
                "yes": yes,
                "cfg": cfg,
                "interactive": interactive,
            }
        )
        return 0

    monkeypatch.setattr(receive, "do_recv", fake_do_recv)
    recv_dir = tmp_path / "recv"
    recv_dir.mkdir()
    cfg = {**DEFAULT_CONFIG, "default_receive_dir": str(recv_dir)}

    uri = deeplink.build_receive_uri("99-echo-tango", "wormhole", transfer_type="file")
    rc = deeplink.handle_receive_uri(uri, cfg=cfg, hold=False)
    assert rc == 0
    assert len(calls) == 1
    assert calls[0]["code"] == "99-echo-tango"
    assert calls[0]["engine"] == "wormhole"
    assert calls[0]["dest"] is None
    assert calls[0]["yes"] is True
    assert calls[0]["interactive"] is False


# ---------------------------------------------------------------------------
# 5. Live E2E handle_receive_uri loopback transfers
# ---------------------------------------------------------------------------


def _run_deeplink_loopback(engine: str, src_file: Path, recv_dir: Path, code: str, tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    single_file = repo_root / "wormcroc.py"
    env = os.environ.copy()
    env["WORMCROC_CONFIG"] = str(tmp_path / "cfg.json")

    send_cmd = [
        sys.executable,
        str(single_file) if single_file.is_file() else "-m",
    ]
    if not single_file.is_file():
        send_cmd.append("wormcroc")
    send_cmd.extend(["send", f"--{engine}", "--no-qr", "--code", code, str(src_file)])

    sender = subprocess.Popen(
        send_cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        time.sleep(2.0)
        cfg = {**DEFAULT_CONFIG, "default_receive_dir": str(recv_dir)}
        uri = deeplink.build_receive_uri(code, engine, transfer_type="file")
        r_rc = deeplink.handle_receive_uri(uri, cfg=cfg, hold=False)
        s_out, s_err = sender.communicate(timeout=45)
        return sender.returncode, s_out, s_err, r_rc
    finally:
        if sender.poll() is None:
            sender.kill()
            sender.wait()


@pytest.mark.skipif(shutil.which("croc") is None, reason="croc binary not installed")
def test_e2e_handle_receive_uri_croc_loopback(tmp_path):
    src_file = tmp_path / "deeplink_croc.txt"
    src_file.write_text("one-scan croc payload\n", encoding="utf-8")
    recv_dir = tmp_path / "recv_croc"
    recv_dir.mkdir()

    code = f"dl-croc-{os.getpid()}-file"
    s_rc, s_out, s_err, r_rc = _run_deeplink_loopback("croc", src_file, recv_dir, code, tmp_path)
    assert s_rc == 0, f"croc send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0
    assert (recv_dir / "deeplink_croc.txt").read_text(encoding="utf-8") == "one-scan croc payload\n"


@pytest.mark.skipif(shutil.which("wormhole") is None, reason="wormhole binary not installed")
def test_e2e_handle_receive_uri_wormhole_loopback(tmp_path):
    src_file = tmp_path / "deeplink_wh.txt"
    src_file.write_text("one-scan wormhole payload\n", encoding="utf-8")
    recv_dir = tmp_path / "recv_wh"
    recv_dir.mkdir()

    code = f"{os.getpid() % 900 + 100}-deeplink-wormhole"
    s_rc, s_out, s_err, r_rc = _run_deeplink_loopback("wormhole", src_file, recv_dir, code, tmp_path)
    assert s_rc == 0, f"wormhole send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0
    assert (recv_dir / "deeplink_wh.txt").read_text(encoding="utf-8") == "one-scan wormhole payload\n"
