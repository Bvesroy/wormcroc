"""Tests for the npm Termux path: bin/wormcroc.js shim + scripts/postinstall.js.

Simulates a fresh Termux (com.termux PREFIX, no python3 on PATH, a fake
`pkg` that "installs" Python by dropping a shim in $PREFIX/bin) and proves:
- `wormcroc --version` auto-provisions Python via pkg and then works
- WORMCROC_NO_AUTO_INSTALL=1 disables that and prints Termux instructions
- the npm postinstall creates the $PREFIX/share/wormcroc/venv layout the
  shim probes, and is a no-op off Termux
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SHIM = REPO_ROOT / "bin" / "wormcroc.js"
POSTINSTALL = REPO_ROOT / "scripts" / "postinstall.js"

pytestmark = pytest.mark.skipif(
    os.name == "nt" or shutil.which("node") is None or shutil.which("sh") is None,
    reason="POSIX sh + node required",
)


def _fake_termux(tmp_path: Path):
    """Build a fake Termux layout. Returns (env, pkg_calls_log).

    $PREFIX/bin deliberately stays OFF PATH (only the mock-bin dir holding
    `pkg` is on PATH), so the shim/postinstall can only find the installed
    python via their explicit $PREFIX probes -- exactly the fresh-Termux
    failure this guards against.
    """
    root = tmp_path / "data" / "data" / "com.termux" / "files"
    prefix = root / "usr"
    (prefix / "bin").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    mock_bin = tmp_path / "mock_bin"
    mock_bin.mkdir()
    # The fake pkg / python3 shims run with PATH=mock_bin only, so give them
    # the POSIX tools they need by symlink (no python3, deliberately).
    for tool in ("sh", "cat", "chmod", "mkdir", "ln"):
        found = shutil.which(tool)
        if found:
            os.symlink(found, mock_bin / tool)
    pkg_calls = tmp_path / "pkg-calls.log"
    real_py = sys.executable

    pkg = mock_bin / "pkg"
    pkg.write_text(
        "#!/bin/sh\n"
        f'echo "pkg $@" >> "{pkg_calls}"\n'
        f'cat > "{prefix}/bin/python3" <<\'PYEOF\'\n'
        "#!/bin/sh\n"
        'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then\n'
        '  mkdir -p "$3/bin"\n'
        f'  ln -sf "{real_py}" "$3/bin/python"\n'
        "  exit 0\n"
        "fi\n"
        'if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then\n'
        "  exit 0\n"
        "fi\n"
        f'exec "{real_py}" "$@"\n'
        "PYEOF\n"
        f'chmod +x "{prefix}/bin/python3"\n',
        encoding="utf-8",
    )
    pkg.chmod(0o755)

    env = {
        "HOME": str(home),
        "PATH": str(mock_bin),
        "PREFIX": str(prefix),
        "TERMUX_VERSION": "0.118.0",
    }
    return env, pkg_calls


def _run_node(script: Path, args, env):
    return subprocess.run(
        [shutil.which("node"), str(script), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_shim_auto_provisions_python_on_fresh_termux(tmp_path):
    env, pkg_calls = _fake_termux(tmp_path)
    res = _run_node(SHIM, ["--version"], env)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert res.stdout.strip().startswith("wormcroc ")
    assert pkg_calls.exists()
    assert "install -y python" in pkg_calls.read_text(encoding="utf-8")


def test_shim_no_auto_install_opt_out(tmp_path):
    env, pkg_calls = _fake_termux(tmp_path)
    env["WORMCROC_NO_AUTO_INSTALL"] = "1"
    res = _run_node(SHIM, ["--version"], env)
    assert res.returncode != 0
    assert "pkg install python" in (res.stdout + res.stderr)
    assert not pkg_calls.exists()


def test_postinstall_provisions_engines_on_termux(tmp_path):
    """npm postinstall must provision croc (+magic-wormhole) like install.sh,
    not just Python: a fresh Termux otherwise dies on first receive with
    'croc is not installed or not on PATH' (user-reported regression)."""
    env, pkg_calls = _fake_termux(tmp_path)
    res = _run_node(POSTINSTALL, [], env)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    calls = pkg_calls.read_text(encoding="utf-8")
    assert "install -y croc" in calls
    # wormhole goes through the fake python shim's pip (exit 0 in harness);
    # the postinstall log line proves the attempt was made.
    assert "magic-wormhole" in (res.stdout + res.stderr)


def test_postinstall_provisions_python_and_venv_on_termux(tmp_path):
    env, pkg_calls = _fake_termux(tmp_path)
    res = _run_node(POSTINSTALL, [], env)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert pkg_calls.exists()
    assert "install -y python" in pkg_calls.read_text(encoding="utf-8")
    venv_py = Path(env["PREFIX"]) / "share" / "wormcroc" / "venv" / "bin" / "python"
    assert venv_py.exists(), "postinstall must create the venv the shim probes"


def test_postinstall_is_noop_off_termux(tmp_path):
    env, pkg_calls = _fake_termux(tmp_path)
    env.pop("TERMUX_VERSION")
    env["PREFIX"] = "/usr/local"
    res = _run_node(POSTINSTALL, [], env)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert not pkg_calls.exists()


def test_postinstall_is_termux_detection():
    env = os.environ.copy()
    env["PREFIX"] = "/data/data/com.termux/files/usr"
    env.pop("TERMUX_VERSION", None)
    code = (
        f"const m = require({str(POSTINSTALL)!r});"
        "process.stdout.write(String(m.isTermux(process.env)))"
    )
    res = subprocess.run(
        [shutil.which("node"), "-e", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0
    assert res.stdout.strip() == "true"
