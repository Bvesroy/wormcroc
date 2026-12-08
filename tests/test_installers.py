"""Tests for install.sh syntax, mirror fallback, SHA-256 verification, and missing Python handling."""

from __future__ import annotations

import hashlib
import http.server
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "install.sh"


def _make_mirror_handler(files: dict[str, bytes]):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):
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


@pytest.mark.skipif(shutil.which("sh") is None, reason="POSIX sh not available")
def test_install_sh_syntax():
    res = subprocess.run(["sh", "-n", str(INSTALL_SH)], capture_output=True, text=True)
    assert res.returncode == 0, f"sh -n failed:\n{res.stderr}"


@pytest.mark.skipif(os.name == "nt" or shutil.which("sh") is None, reason="POSIX shell required")
def test_install_sh_mirror_fallback_and_sha256_verification(tmp_path):
    """Run install.sh against a local HTTP mirror with mocked curl failing GitHub."""
    # Prepare a minimal valid wormcroc.py payload for the mirror
    fake_wormcroc = (
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "if '--version' in sys.argv:\n"
        "    print('wormcroc 2.0.0')\n"
        "    sys.exit(0)\n"
        "if 'doctor' in sys.argv:\n"
        "    print('doctor ok')\n"
        "    sys.exit(0)\n"
    ).encode("utf-8")
    sha = hashlib.sha256(fake_wormcroc).hexdigest()
    sums = f"{sha}  wormcroc.py\n".encode("utf-8")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _make_mirror_handler({
        "wormcroc.py": fake_wormcroc,
        "SHA256SUMS": sums,
    }))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    host, port = srv.server_address
    mirror_url = f"http://{host}:{port}"

    try:
        bin_dir = tmp_path / "install_bin"
        bin_dir.mkdir()
        home_dir = tmp_path / "home"
        home_dir.mkdir()
        mock_bin = tmp_path / "mock_bin"
        mock_bin.mkdir()

        # Mock curl: fail any github.com / raw.githubusercontent.com request,
        # otherwise delegate to Python urllib to fetch from our local mirror.
        real_py = sys.executable
        mock_curl = mock_bin / "curl"
        mock_curl.write_text(
            f"""#!/bin/sh
out=""
url=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
case "$url" in
  *github.com*|*githubusercontent.com*) exit 22 ;;
esac
"{real_py}" -c "import sys, urllib.request; data = urllib.request.urlopen(sys.argv[1]).read(); open(sys.argv[2], 'wb').write(data) if sys.argv[2] else sys.stdout.buffer.write(data)" "$url" "$out"
""",
            encoding="utf-8",
        )
        mock_curl.chmod(0o755)

        env = os.environ.copy()
        env["HOME"] = str(home_dir)
        env["WORMCROC_BIN"] = str(bin_dir)
        env["WORMCROC_MIRROR_URL"] = mirror_url
        env["WORMCROC_NO_PATH"] = "1"
        env["WORMCROC_INSTALL_ENGINES"] = "none"
        env["PATH"] = f"{mock_bin}:{os.path.dirname(real_py)}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"

        res = subprocess.run(
            ["sh", str(INSTALL_SH)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert res.returncode == 0, f"install.sh failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        installed = bin_dir / "wormcroc"
        assert installed.is_file()

        # Verify corrupted SHA256SUMS causes install.sh to reject and fail
        bad_sums = f"{'0' * 64}  wormcroc.py\n".encode("utf-8")
        srv2 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _make_mirror_handler({
            "wormcroc.py": fake_wormcroc,
            "SHA256SUMS": bad_sums,
        }))
        t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
        t2.start()
        h2, p2 = srv2.server_address
        try:
            env["WORMCROC_MIRROR_URL"] = f"http://{h2}:{p2}"
            bin_dir2 = tmp_path / "install_bin_bad"
            bin_dir2.mkdir()
            env["WORMCROC_BIN"] = str(bin_dir2)
            res_bad = subprocess.run(
                ["sh", str(INSTALL_SH)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert res_bad.returncode != 0
            assert not (bin_dir2 / "wormcroc").exists()
        finally:
            srv2.shutdown()
            srv2.server_close()
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.skipif(os.name == "nt" or shutil.which("sh") is None, reason="POSIX shell required")
def test_install_sh_missing_python_error(tmp_path):
    """When no binary is available and python3/python are missing, install.sh exits with a clear error."""
    # Empty mirror (404 for standalone binary -> falls back to Python mode)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _make_mirror_handler({}))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    host, port = srv.server_address

    try:
        # Build a restricted PATH with standard POSIX tools + failing curl, but NO python/python3
        restricted_bin = tmp_path / "no_py_bin"
        restricted_bin.mkdir()
        for tool in ("sh", "uname", "mkdir", "chmod", "mv", "rm", "cat", "head", "grep", "printf", "sed", "tr", "cut", "awk", "mktemp"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, restricted_bin / tool)

        mock_curl = restricted_bin / "curl"
        mock_curl.write_text("#!/bin/sh\nexit 22\n", encoding="utf-8")
        mock_curl.chmod(0o755)

        env = {
            "HOME": str(tmp_path / "home"),
            "PATH": str(restricted_bin),
            "WORMCROC_BIN": str(tmp_path / "bin"),
            "WORMCROC_MIRROR_URL": f"http://{host}:{port}",
            "WORMCROC_NO_PATH": "1",
            "WORMCROC_INSTALL_ENGINES": "none",
        }
        (tmp_path / "home").mkdir()
        res = subprocess.run(
            ["sh", str(INSTALL_SH)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert res.returncode != 0
        combined = (res.stdout + res.stderr).lower()
        assert "python" in combined
    finally:
        srv.shutdown()
        srv.server_close()
