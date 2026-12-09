"""End-to-end CLI and live loopback transfer tests for wormcroc 2.0."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SINGLE_FILE = REPO_ROOT / "wormcroc.py"


# ---------------------------------------------------------------------------
# Single-file CLI smoke tests
# ---------------------------------------------------------------------------


def test_single_file_cli_version_doctor_qr_config(tmp_path):
    assert SINGLE_FILE.is_file(), "wormcroc.py must exist"
    env = os.environ.copy()
    env["WORMCROC_CONFIG"] = str(tmp_path / "cfg.json")

    # --version
    r_ver = subprocess.run([sys.executable, str(SINGLE_FILE), "--version"], env=env, capture_output=True, text=True)
    assert r_ver.returncode == 0
    assert "wormcroc" in r_ver.stdout.lower()

    # doctor --no-net
    r_doc = subprocess.run(
        [sys.executable, str(SINGLE_FILE), "doctor", "--no-net"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r_doc.returncode == 0
    assert "python" in r_doc.stdout.lower()

    # config set / get / list
    r_set = subprocess.run(
        [sys.executable, str(SINGLE_FILE), "config", "set", "preferred_engine", "wormhole"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r_set.returncode == 0
    r_get = subprocess.run(
        [sys.executable, str(SINGLE_FILE), "config", "get", "preferred_engine"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r_get.returncode == 0
    assert "wormhole" in r_get.stdout

    # qr subcommand (skip if segno not installed)
    try:
        import segno  # noqa: F401
    except ImportError:
        pytest.skip("segno not installed")

    svg_out = tmp_path / "cli_test.svg"
    r_qr = subprocess.run(
        [sys.executable, str(SINGLE_FILE), "qr", "alpha-bravo-charlie", "--svg", str(svg_out)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r_qr.returncode == 0
    assert svg_out.is_file()
    assert "<svg" in svg_out.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Live Loopback Transfer Tests
# ---------------------------------------------------------------------------


def _run_loopback_transfer(send_cmd: list[str], recv_cmd: list[str], env: dict[str, str], timeout: int = 45):
    sender = subprocess.Popen(
        send_cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Give sender enough time to register on the relay/mailbox
        time.sleep(4.5)
        receiver = subprocess.run(
            recv_cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        send_out, send_err = sender.communicate(timeout=timeout)
        return sender.returncode, send_out, send_err, receiver.returncode, receiver.stdout, receiver.stderr
    finally:
        if sender.poll() is None:
            sender.kill()
            sender.wait()


@pytest.mark.skipif(shutil.which("croc") is None, reason="croc binary not installed")
def test_e2e_croc_single_file_and_folder_with_spaces(tmp_path):
    env = os.environ.copy()
    env["WORMCROC_CONFIG"] = str(tmp_path / "cfg.json")

    # 1. Single file
    src_file = tmp_path / "hello croc.txt"
    src_file.write_text("croc loopback payload 123\n", encoding="utf-8")
    dest1 = tmp_path / "dest1"
    dest1.mkdir()

    code1 = f"e2e-croc-{os.getpid()}-file"
    s_rc, s_out, s_err, r_rc, r_out, r_err = _run_loopback_transfer(
        [sys.executable, str(SINGLE_FILE), "send", "--croc", "--no-qr", "--code", code1, str(src_file)],
        [sys.executable, str(SINGLE_FILE), "get", "--croc", "-o", str(dest1), code1],
        env=env,
    )
    assert s_rc == 0, f"croc send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0, f"croc get failed:\n{r_out}\n{r_err}"
    assert (dest1 / "hello croc.txt").read_text(encoding="utf-8") == "croc loopback payload 123\n"

    # 2. Folder with spaces
    src_dir = tmp_path / "My Croc Folder"
    src_dir.mkdir()
    (src_dir / "nested file.txt").write_text("nested ok", encoding="utf-8")
    dest2 = tmp_path / "dest2"
    dest2.mkdir()

    code2 = f"e2e-croc-{os.getpid()}-dir"
    s_rc, s_out, s_err, r_rc, r_out, r_err = _run_loopback_transfer(
        [sys.executable, str(SINGLE_FILE), "send", "--croc", "--no-qr", "--code", code2, str(src_dir)],
        [sys.executable, str(SINGLE_FILE), "get", "--croc", "-o", str(dest2), code2],
        env=env,
    )
    assert s_rc == 0, f"croc folder send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0, f"croc folder get failed:\n{r_out}\n{r_err}"
    assert (dest2 / "My Croc Folder" / "nested file.txt").read_text(encoding="utf-8") == "nested ok"


@pytest.mark.skipif(shutil.which("wormhole") is None, reason="wormhole binary not installed")
def test_e2e_wormhole_file_multifile_and_text(tmp_path):
    env = os.environ.copy()
    env["WORMCROC_CONFIG"] = str(tmp_path / "cfg.json")

    # 1. Single file
    f1 = tmp_path / "wh_single.txt"
    f1.write_text("wormhole single file", encoding="utf-8")
    dest1 = tmp_path / "wh_dest1"
    dest1.mkdir()

    code1 = f"{(os.getpid() % 800) + 100}-apple-river"
    s_rc, s_out, s_err, r_rc, r_out, r_err = _run_loopback_transfer(
        [sys.executable, str(SINGLE_FILE), "send", "--wormhole", "--no-qr", "--code", code1, str(f1)],
        [sys.executable, str(SINGLE_FILE), "get", "--wormhole", "-o", str(dest1), code1],
        env=env,
    )
    assert s_rc == 0, f"wormhole send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0, f"wormhole get failed:\n{r_out}\n{r_err}"
    assert (dest1 / "wh_single.txt").read_text(encoding="utf-8") == "wormhole single file"

    # 2. Multi-file (auto-zipped by wormcroc)
    f2 = tmp_path / "wh_a.txt"
    f3 = tmp_path / "wh_b.txt"
    f2.write_text("part a", encoding="utf-8")
    f3.write_text("part b", encoding="utf-8")
    dest2 = tmp_path / "wh_dest2"
    dest2.mkdir()

    code2 = f"{(os.getpid() % 800) + 101}-baker-stone"
    s_rc, s_out, s_err, r_rc, r_out, r_err = _run_loopback_transfer(
        [sys.executable, str(SINGLE_FILE), "send", "--wormhole", "--no-qr", "--code", code2, str(f2), str(f3)],
        [sys.executable, str(SINGLE_FILE), "get", "--wormhole", "-o", str(dest2), code2],
        env=env,
    )
    assert s_rc == 0, f"wormhole multi-file send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0, f"wormhole multi-file get failed:\n{r_out}\n{r_err}"
    assert any(name.endswith(".zip") for name in os.listdir(dest2))

    # 3. Text message
    dest3 = tmp_path / "wh_dest3"
    dest3.mkdir()
    code3 = f"{(os.getpid() % 800) + 102}-cedar-cloud"
    s_rc, s_out, s_err, r_rc, r_out, r_err = _run_loopback_transfer(
        [sys.executable, str(SINGLE_FILE), "send", "--wormhole", "--no-qr", "--code", code3, "--text", "hello wormhole text"],
        [sys.executable, str(SINGLE_FILE), "get", "--wormhole", "-o", str(dest3), code3],
        env=env,
    )
    assert s_rc == 0, f"wormhole text send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0, f"wormhole text get failed:\n{r_out}\n{r_err}"
    assert "hello wormhole text" in (r_out + r_err)
