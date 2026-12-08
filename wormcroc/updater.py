from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from . import __version__
from .config import load_config
from .utils import REPO, Style, die, say

DEFAULT_MIRRORS = [
    "https://raw.githubusercontent.com/Bvesroy/wormcroc/main",
    "https://gitlab.com/Bvesroy/wormcroc/-/raw/main",
]


def sha256_bytes(data: bytes) -> str:
    """Return lowercase hexadecimal SHA-256 digest of data."""
    return hashlib.sha256(data).hexdigest()


def verify_checksum(data: bytes, filename: str, sums_text: str) -> bool:
    """Verify data against a sha256sum-formatted manifest."""
    actual = sha256_bytes(data).lower()
    target_names = {filename, f"./{filename}", os.path.basename(filename)}
    for raw_line in sums_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, fname = parts[0].strip().lower(), parts[1].strip()
        if fname.startswith("*"):
            fname = fname[1:]
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            if fname in target_names:
                return digest == actual
    return False


def _build_mirror_list(mirrors: list[str] | None) -> list[str]:
    env_mirror = os.environ.get("WORMCROC_MIRROR_URL", "").strip()
    raw_list: list[str] = []
    if env_mirror:
        raw_list.append(env_mirror)
    raw_list.extend(mirrors if mirrors is not None else DEFAULT_MIRRORS)

    deduped: list[str] = []
    seen: set[str] = set()
    for m in raw_list:
        cleaned = m.strip().rstrip("/")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            deduped.append(cleaned)
    return deduped


def fetch_with_fallback(
    rel_path: str,
    mirrors: list[str] | None = None,
    timeout: int = 20,
    retries: int = 2,
) -> tuple[bytes, str]:
    """Fetch rel_path from mirrors with retries and fallback.

    Returns (data, mirror_url_used). Raises RuntimeError if all mirrors fail.
    """
    mirror_list = _build_mirror_list(mirrors)
    if not mirror_list:
        raise RuntimeError("no mirrors configured")

    rel = rel_path.lstrip("/")
    errors: list[str] = []
    attempts = max(1, retries)

    for mirror in mirror_list:
        url = f"{mirror}/{rel}"
        for attempt in range(attempts):
            if attempt > 0:
                time.sleep(0.5 * attempt)
            try:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": f"wormcroc/{__version__}"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = resp.read()
                if not data:
                    raise ValueError("empty response")
                return data, mirror
            except Exception as exc:
                errors.append(f"{url} (attempt {attempt + 1}/{attempts}): {exc}")

    raise RuntimeError("all mirrors failed:\n  " + "\n  ".join(errors))


def cmd_update(args, cfg: dict | None = None) -> int:
    """Self-update wormcroc with mirror fallback, SHA-256 verification, and rollback."""
    cfg = cfg if cfg is not None else load_config()
    mirrors = cfg.get("mirrors") or DEFAULT_MIRRORS
    allow_unverified = bool(getattr(args, "allow_unverified", False))
    force = bool(getattr(args, "force", False))

    try:
        new_bytes, mirror_used = fetch_with_fallback("wormcroc.py", mirrors=mirrors)
    except Exception as exc:
        die(f"could not download update: {exc}")

    say(f"  downloaded from {mirror_used}")

    try:
        sums_bytes, _ = fetch_with_fallback("SHA256SUMS", mirrors=[mirror_used])
    except Exception as exc:
        if not allow_unverified:
            die(
                f"checksum verification failed (could not fetch SHA256SUMS from {mirror_used}): {exc}"
            )
        say("  " + Style.yellow("WARN") + f" SHA256SUMS unavailable ({exc}); continuing (--allow-unverified)")
    else:
        sums_text = sums_bytes.decode("utf-8", "replace")
        if not verify_checksum(new_bytes, "wormcroc.py", sums_text):
            die("checksum verification failed for wormcroc.py (download may be corrupted)")
        say("  " + Style.green("OK") + "  SHA-256 checksum verified")

    new_text = new_bytes.decode("utf-8")
    m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', new_text, re.M)
    remote = m.group(1) if m else "?"
    if remote == __version__ and not force:
        say(f"  already up to date ({__version__})")
        return 0

    target = os.path.realpath(os.path.abspath(sys.argv[0]))
    if target.endswith(".pyc") or not os.access(target, os.W_OK):
        die(
            f"cannot write to {target}\n  reinstall instead: curl -fsSL {REPO}/raw/main/install.sh | sh"
        )

    try:
        compile(new_text, target, "exec")
    except SyntaxError as exc:
        die(f"downloaded update has invalid Python syntax: {exc}")

    target_dir = os.path.dirname(target) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".wormcroc-update-", suffix=".py", dir=target_dir)
    backup = target + ".bak"
    replaced = False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        shutil.copy2(target, backup)
        os.replace(tmp_path, target)
        replaced = True
        os.chmod(target, 0o755)

        proc = subprocess.run(
            [sys.executable, target, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            err = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
            raise RuntimeError(f"post-update smoke test failed: {err}")
    except Exception as exc:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        if replaced and os.path.exists(backup):
            try:
                shutil.copy2(backup, target)
            except OSError:
                pass
        die(f"update failed (rolled back): {exc}")

    say(Style.green(f"  updated {__version__} -> {remote}  ({target})"))
    return 0
