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


def test_e2e_custom_receiving_codes_croc_and_wormhole(tmp_path):
    if shutil.which("croc") is None or shutil.which("wormhole") is None:
        pytest.skip("both croc and wormhole required")

    import json as _json

    env = os.environ.copy()
    env["WORMCROC_CONFIG"] = str(tmp_path / "cfg.json")

    # 1. Create custom codes for both croc and wormhole via `wormcroc code`
    r_code = subprocess.run(
        [sys.executable, str(SINGLE_FILE), "code", "--both", "--json", f"e2e custom {os.getpid()}"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert r_code.returncode == 0, r_code.stderr
    codes = _json.loads(r_code.stdout)["codes"]
    croc_code = codes["croc"]
    wh_code = codes["wormhole"]
    assert croc_code == f"e2e-custom-{os.getpid()}"
    assert wh_code.endswith(f"-e2e-custom-{os.getpid()}")

    # 2. Live croc transfer using --custom-code
    src_croc = tmp_path / "custom_croc.txt"
    src_croc.write_text("custom croc ok\n", encoding="utf-8")
    dest_croc = tmp_path / "dest_croc"
    dest_croc.mkdir()

    s_rc, s_out, s_err, r_rc, r_out, r_err = _run_loopback_transfer(
        [sys.executable, str(SINGLE_FILE), "send", "--croc", "--no-qr", "--custom-code", croc_code, str(src_croc)],
        [sys.executable, str(SINGLE_FILE), "get", "--croc", "-o", str(dest_croc), croc_code],
        env=env,
    )
    assert s_rc == 0, f"croc custom send failed:\n{s_out}\n{s_err}"
    assert r_rc == 0, f"croc custom get failed:\n{r_out}\n{r_err}"
    assert (dest_croc / "custom_croc.txt").read_text(encoding="utf-8") == "custom croc ok\n"

    # 3. Live wormhole transfer using auto-detected custom code
    src_wh = tmp_path / "custom_wh.txt"
    src_wh.write_text("custom wormhole ok\n", encoding="utf-8")
    dest_wh = tmp_path / "dest_wh"
    dest_wh.mkdir()

    s_rc2, s_out2, s_err2, r_rc2, r_out2, r_err2 = _run_loopback_transfer(
        [sys.executable, str(SINGLE_FILE), "send", "--wormhole", "--no-qr", "--custom-code", wh_code, str(src_wh)],
        [sys.executable, str(SINGLE_FILE), "get", "-o", str(dest_wh), wh_code],
        env=env,
    )
    assert s_rc2 == 0, f"wormhole custom send failed:\n{s_out2}\n{s_err2}"
    assert r_rc2 == 0, f"wormhole custom get failed:\n{r_out2}\n{r_err2}"
    assert (dest_wh / "custom_wh.txt").read_text(encoding="utf-8") == "custom wormhole ok\n"
