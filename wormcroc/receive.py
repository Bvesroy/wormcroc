from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

import time
from .adapters import get_default_registry
from .chunking import verify_file
from .config import default_downloads_dir, load_config
from .store import record_history
from .engines import (
    INSTALL_HINTS,
    clean_code,
    croc_uses_env_secret,
    detect_engine,
    engine_binary,
    ensure_engine,
    install_hint,
    select_engine,
)
from .utils import Style, die, prompt, resolve_paths, rule, say


def _expand_dir_path(raw: str) -> str:
    """Expand user/env vars and strip wrapping quotes from a directory path."""
    good, _ = resolve_paths([raw])
    if good:
        return good[0]
    cleaned = raw.strip().strip("'\"")
    return os.path.abspath(os.path.expanduser(os.path.expandvars(cleaned)))


def choose_destination(
    explicit_dest: str | None,
    cfg: dict,
    interactive: bool = False,
) -> str:
    """Determine and ensure the destination directory for received files."""
    if explicit_dest:
        dest = _expand_dir_path(explicit_dest)
        os.makedirs(dest, exist_ok=True)
        return os.path.abspath(dest)

    raw_default = cfg.get("default_receive_dir") or default_downloads_dir()
    default_dir = _expand_dir_path(raw_default)

    if not interactive or not sys.stdin.isatty():
        os.makedirs(default_dir, exist_ok=True)
        return os.path.abspath(default_dir)

    cwd = os.path.abspath(os.getcwd())
    say("  " + Style.bold("Save received file(s) to:"))
    say(f"   {Style.bold('1')}  Default downloads  {Style.dim(default_dir)}")
    say(f"   {Style.bold('2')}  Current directory  {Style.dim(cwd)}")
    say(f"   {Style.bold('3')}  Enter or paste a custom directory")

    choice = prompt("  destination [1] › ")
    if choice is None:
        chosen = default_dir
    else:
        c = choice.strip()
        if c in ("", "1"):
            chosen = default_dir
        elif c == "2":
            chosen = cwd
        elif c == "3":
            custom = prompt("  custom directory › ")
            if custom is None or not custom.strip():
                chosen = default_dir
            else:
                chosen = _expand_dir_path(custom)
        elif os.sep in c or c.startswith(("~", ".", "$")):
            chosen = _expand_dir_path(c)
        else:
            chosen = default_dir

    os.makedirs(chosen, exist_ok=True)
    return os.path.abspath(chosen)


def resolve_collision(
    dest_dir: str,
    filename: str,
    policy: str = "rename",
    interactive: bool = False,
) -> str | None:
    """Resolve a filename collision in dest_dir according to policy."""
    target = os.path.join(dest_dir, filename)
    if not os.path.exists(target):
        return target

    pol = (policy or "rename").lower()
    if pol == "overwrite":
        return target
    if pol == "skip":
        return None
    if pol == "ask" and interactive:
        ans = prompt(
            f"  {filename} already exists: [r]ename / [o]verwrite / [s]kip (default: r) › "
        )
        ans_clean = (ans or "r").strip().lower()
        if ans_clean.startswith("o"):
            return target
        if ans_clean.startswith("s"):
            return None

    stem, ext = os.path.splitext(filename)
    n = 1
    while True:
        candidate = os.path.join(dest_dir, f"{stem} ({n}){ext}")
        if not os.path.exists(candidate):
            return candidate
        n += 1


def do_recv(
    code: str,
    engine: str | None = None,
    dest: str | None = None,
    yes: bool = True,
    cfg: dict | None = None,
    interactive: bool = False,
    overwrite_policy: str | None = None,
) -> int:
    """Receive files or text using croc or magic-wormhole into a safe staging dir."""
    cfg = cfg if cfg is not None else load_config()
    code = clean_code(code)
    if not code:
        die("no code given")

    engine = engine or detect_engine(code) or select_engine(None, cfg, interactive=interactive)
    dest_dir = choose_destination(dest, cfg, interactive=interactive)
    abs_dest = os.path.abspath(dest_dir)
    policy = overwrite_policy or cfg.get("overwrite_policy", "rename")

    say("")
    say(f"  {Style.bold('wormcroc')} " + Style.dim(f"· {engine}") + "  ←  " + Style.cyan(code))
    say("  " + Style.dim(f"saving to {abs_dest}"))
    say(rule())
    say("")

    staging_dir = tempfile.mkdtemp(prefix=".wormcroc-staging-", dir=abs_dest)
    rc = 1
    t0 = time.monotonic()
    try:
        try:
            if engine == "croc":
                ensure_engine("croc")
                cmd = [engine_binary("croc")] + (["--yes"] if yes else [])
                env = dict(os.environ)
                if croc_uses_env_secret():
                    env["CROC_SECRET"] = code
                else:
                    cmd.append(code)
                rc = subprocess.run(cmd, cwd=staging_dir, env=env).returncode
            elif engine == "wormhole":
                ensure_engine("wormhole")
                cmd = [engine_binary("wormhole"), "receive"]
                if yes:
                    cmd.append("--accept-file")
                cmd += ["-o", staging_dir, code]
                rc = subprocess.run(cmd).returncode
            else:
                adapter = get_default_registry().get(engine)
                if adapter is None or not adapter.is_available():
                    die(f"{engine} is not installed or unavailable")
                res = adapter.receive(code, dest=staging_dir)
                rc = 0 if res.ok else 1
        except KeyboardInterrupt:
            say("\n  cancelled")
            rc = 130
        except FileNotFoundError:
            hint = install_hint(engine) if engine in INSTALL_HINTS else "install the matching transfer engine"
            die(f"{engine} is not installed or not on PATH\n  {hint}")

        if rc != 0:
            say(
                Style.yellow(
                    f"  transfer interrupted or failed (exit code {rc}); partial files cleaned up"
                )
            )
            try:
                record_history(
                    direction="receive",
                    engine=engine,
                    filename=code,
                    status="failed",
                    duration_seconds=round(time.monotonic() - t0, 3),
                )
            except Exception:
                pass
            return rc

        saved_paths: list[str] = []
        total_bytes = 0
        file_hash = ""
        hash_alg = ""
        for name in sorted(os.listdir(staging_dir)):
            src_path = os.path.join(staging_dir, name)
            target_path = resolve_collision(
                abs_dest, name, policy=policy, interactive=interactive
            )
            if target_path is None:
                say("  " + Style.dim(f"skipped {name} (already exists)"))
                continue
            if os.path.exists(target_path):
                if os.path.isdir(target_path):
                    shutil.rmtree(target_path)
                else:
                    os.remove(target_path)
            shutil.move(src_path, target_path)
            saved_paths.append(target_path)
            if os.path.isfile(target_path):
                total_bytes += os.path.getsize(target_path)
                try:
                    vinfo = verify_file(target_path)
                    file_hash = vinfo.get("primary_hash", "")
                    hash_alg = vinfo.get("algorithm", "")
                except Exception:
                    pass

        for p in saved_paths:
            say("  " + Style.green("saved: ") + p)
        try:
            record_history(
                direction="receive",
                engine=engine,
                filename=", ".join(os.path.basename(p) for p in saved_paths) or code,
                size_bytes=total_bytes,
                status="completed",
                hash_alg=hash_alg,
                file_hash=file_hash,
                duration_seconds=round(time.monotonic() - t0, 3),
            )
        except Exception:
            pass
        return 0
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)
