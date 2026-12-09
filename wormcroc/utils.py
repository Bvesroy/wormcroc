"""Shared UI, platform, clipboard, and path-repair helpers for wormcroc."""

from __future__ import annotations

import difflib
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.parse

REPO = "https://github.com/Bvesroy/wormcroc"
WINDOWS = os.name == "nt"
IS_TERMUX = os.environ.get("PREFIX", "").startswith("/data/data/com.termux")

if WINDOWS:
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


class Style:
    """ANSI terminal styling helper that respects NO_COLOR and TTY state."""

    on = bool(sys.stdout.isatty()) and not os.environ.get("NO_COLOR")

    @staticmethod
    def _c(code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if Style.on else text

    @staticmethod
    def bold(t: str) -> str:
        return Style._c("1", t)

    @staticmethod
    def dim(t: str) -> str:
        return Style._c("2", t)

    @staticmethod
    def cyan(t: str) -> str:
        return Style._c("36", t)

    @staticmethod
    def green(t: str) -> str:
        return Style._c("32", t)

    @staticmethod
    def yellow(t: str) -> str:
        return Style._c("33", t)

    @staticmethod
    def red(t: str) -> str:
        return Style._c("31", t)

    @staticmethod
    def magenta(t: str) -> str:
        return Style._c("35", t)


def say(*a) -> None:
    """Print a line immediately to stdout."""
    print(*a, flush=True)


def die(msg: str, code: int = 1) -> None:
    """Print an error message to stderr and exit."""
    print(Style.red("error: ") + msg, file=sys.stderr, flush=True)
    sys.exit(code)


def rule(ch: str = "─", width: int = 66) -> str:
    """Return a dimmed horizontal divider."""
    return Style.dim(ch * width)


def big_code(code: str) -> str:
    """Render a prominent boxed transfer code."""
    bar = "─" * (len(code) + 6)
    lines = [
        "",
        Style.green("  ┌" + bar + "┐"),
        Style.green("  │   ") + Style.bold(code) + Style.green("   │"),
        Style.green("  └" + bar + "┘"),
        "",
    ]
    return "\n".join(lines)


def have(binary: str) -> bool:
    """Return True if *binary* is executable on PATH."""
    return shutil.which(binary) is not None


def os_label() -> str:
    """Return a normalized platform label: termux, windows, macos, or linux."""
    if IS_TERMUX:
        return "termux"
    if WINDOWS:
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def copy_to_clipboard(text: str) -> str | None:
    """Copy *text* to the system clipboard and return the tool name, or None."""
    if not text:
        return None
    if WINDOWS:
        candidates = [["clip"]]
    elif sys.platform == "darwin":
        candidates = [["pbcopy"]]
    else:
        candidates = [
            ["wl-copy"],
            ["xclip", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--input"],
            ["termux-clipboard-set"],
            ["clip.exe"],
        ]
    for cmd in candidates:
        if not have(cmd[0]):
            continue
        try:
            p = subprocess.run(
                cmd,
                input=text.encode("utf-8", "replace"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
            )
            if p.returncode == 0:
                return cmd[0]
        except Exception:
            continue
    return None


def human_bytes(n: float) -> str:
    """Format a byte count into a human-readable string."""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"


def path_size(p: str) -> int:
    """Return total byte size of a file or directory tree."""
    try:
        if os.path.isdir(p):
            total = 0
            for root, _dirs, files in os.walk(p):
                for f in files:
                    try:
                        total += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
            return total
        return os.path.getsize(p)
    except OSError:
        return 0


_SHELL_ESC = re.compile(r"\\([ \\'\"()\[\]{}&$#!*?<>|;~`])")


def _path_candidates(raw: str) -> list[str]:
    """Generate plausible filesystem path candidates from a raw terminal drop."""
    seen: set[str] = set()
    out: list[str] = []

    def add(v: str) -> None:
        v = v.strip().replace("\u00a0", " ")
        if v and v not in seen:
            seen.add(v)
            out.append(v)

    add(raw)
    a = raw.strip()

    # file:// URLs (and file:///C:/... on Windows)
    if a.lower().startswith("file:"):
        parsed = urllib.parse.urlparse(a)
        p = urllib.parse.unquote(parsed.path)
        netloc = urllib.parse.unquote(parsed.netloc)
        if re.match(r"^/[A-Za-z]:", p):
            p = p[1:]
        if netloc and netloc not in ("", "localhost"):
            if re.match(r"^[A-Za-z]:$", netloc):
                p = f"{netloc}{p}"
            elif re.match(r"^[A-Za-z]:[\\/]", netloc) and not p:
                p = netloc
            else:
                p = f"//{netloc}{p}"
        add(p)

    # PowerShell drag-and-drop: & 'C:\path\file.pdf'
    if a.startswith("& "):
        a = a[2:].strip()
        add(a)

    # wrapping quotes
    while len(a) >= 2 and a[0] == a[-1] and a[0] in "'\"":
        a = a[1:-1].strip()
        add(a)

    # POSIX backslash escapes (Terminal.app drag)
    if "\\" in a:
        add(_SHELL_ESC.sub(r"\1", a))

    # Windows: doubled backslashes from a JSON-ish paste
    if "\\\\" in a:
        add(a.replace("\\\\", "\\"))

    # $HOME / ${HOME} -> ~
    for v in list(out):
        if v.startswith("$HOME/") or v.startswith("${HOME}/"):
            add(v.replace("${HOME}", "~").replace("$HOME", "~"))

    return out


def resolve_paths(raws: list[str]) -> tuple[list[str], list[str]]:
    """Return (existing_paths, missing_raws) after repairing drag-and-drop paths."""
    good: list[str] = []
    bad: list[str] = []
    for raw in raws:
        picked = None
        for cand in _path_candidates(raw):
            expanded = os.path.expanduser(os.path.expandvars(cand))
            if os.path.exists(expanded):
                picked = os.path.abspath(expanded)
                break
        if picked:
            if picked not in good:
                good.append(picked)
        else:
            bad.append(raw)
    return good, bad


def suggest_path(raw: str) -> str | None:
    """Best-effort 'did you mean' for a path the OS could not find."""
    guess = os.path.expanduser(os.path.expandvars(raw.strip().strip("'\"")))
    guess = guess.replace("\\ ", " ")
    parent, name = os.path.split(guess)
    parent = parent or "."
    if not os.path.isdir(parent):
        return None
    try:
        names = os.listdir(parent)
    except OSError:
        return None
    close = difflib.get_close_matches(name, names, n=1, cutoff=0.5)
    if close:
        return os.path.join(parent, close[0])
    return None


def describe_missing(raw: str) -> str:
    """Format a helpful error message for a missing file or directory."""
    hint = suggest_path(raw)
    msg = f"no such file or directory: {raw}"
    if hint:
        msg += f"\n  did you mean: {hint}"
    else:
        msg += (
            "\n  if you dragged a file in, quote it yourself: "
            + ('"C:\\path\\with space.pdf"' if WINDOWS else "'/path/with space.pdf'")
        )
    return msg


def parse_file_args(line_or_list: str | list[str]) -> list[str]:
    """Split a typed/dragged line into paths without breaking quoted names."""
    if isinstance(line_or_list, str):
        try:
            parts = shlex.split(line_or_list, posix=not WINDOWS)
        except ValueError:
            parts = line_or_list.split()
    else:
        parts = list(line_or_list)
    return [p for p in parts if p]


def prompt(msg: str = "  wormcroc › ") -> str | None:
    """Prompt the user for input, returning None on EOF or Ctrl+C."""
    try:
        return input(msg)
    except (EOFError, KeyboardInterrupt):
        print()
        return None
