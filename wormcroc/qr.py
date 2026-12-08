# -*- coding: utf-8 -*-
"""
Local QR code generation for wormcroc.

Uses the pure-Python `segno` library so transfer codes and URLs never leave
the local machine.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from .config import load_config
from .deeplink import build_receive_uri
from .engines import clean_code, detect_engine
from .utils import Style, die, say


@dataclass
class QRResult:
    """Result of generating a local QR code."""

    payload: str
    terminal: str
    svg_path: str | None
    png_path: str | None
    engine: str
    code: str


def _require_segno():
    """Import and return `segno`, raising a clear error if not installed."""
    try:
        import segno
    except ImportError as exc:
        raise RuntimeError(
            "segno is required for QR code generation. Install it with: pip install segno"
        ) from exc
    return segno


def qr_payload(
    code: str,
    engine: str,
    url: str | None = None,
    mode: str = "uri",
    landing_url: str | None = None,
    transfer_type: str | None = None,
) -> str:
    """Return the exact payload to encode in a QR code."""
    if url:
        return url
    if mode == "https" and landing_url:
        return build_receive_uri(
            code,
            engine,
            transfer_type=transfer_type,
            landing_base=landing_url,
        )
    if mode in ("uri", "https"):
        return build_receive_uri(code, engine, transfer_type=transfer_type)
    if mode == "raw":
        if engine == "croc":
            return f"https://getcroc.com/?code={code}"
        if engine == "wormhole":
            return code
        return code
    raise ValueError(f"unsupported QR mode: {mode!r}")


def default_qr_export_dir() -> str:
    """Return the default directory for exported QR code files."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Local"
        )
        return os.path.join(base, "wormcroc", "qr")
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return os.path.join(xdg_data, "wormcroc", "qr")


def _sanitize_filename_part(value: str) -> str:
    """Sanitize a transfer code for safe use in a filename."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-")
    return cleaned or "code"


def render_terminal_qr(payload: str) -> str:
    """
    Render a compact Unicode half-block QR code with a 2-module quiet zone.

    Uses black modules on a white background when ANSI colors are enabled so
    phone cameras can scan reliably on both dark and light terminal themes.
    """
    segno = _require_segno()
    qr = segno.make(payload, error="m")
    raw_matrix = [list(row) for row in qr.matrix]
    if not raw_matrix:
        return ""

    quiet = 2
    width = len(raw_matrix[0]) + quiet * 2
    light_row = [0] * width
    padded = [light_row[:] for _ in range(quiet)]
    for row in raw_matrix:
        padded.append(([0] * quiet) + [1 if cell else 0 for cell in row] + ([0] * quiet))
    padded.extend(light_row[:] for _ in range(quiet))

    if len(padded) % 2 == 1:
        padded.append(light_row[:])

    blocks = {
        (1, 1): "█",
        (1, 0): "▀",
        (0, 1): "▄",
        (0, 0): " ",
    }

    lines: list[str] = []
    use_ansi = Style.on
    for idx in range(0, len(padded), 2):
        top_row = padded[idx]
        bot_row = padded[idx + 1]
        chars = "".join(blocks[(t, b)] for t, b in zip(top_row, bot_row))
        if use_ansi:
            lines.append(f"  \033[30;47m{chars}\033[0m")
        else:
            lines.append(f"  {chars}")
    return "\n".join(lines)


def generate_qr(
    code: str,
    engine: str,
    export_dir: str | None = None,
    save_svg: bool = True,
    save_png: bool = False,
    url: str | None = None,
    svg_path: str | None = None,
    png_path: str | None = None,
    mode: str = "uri",
    landing_url: str | None = None,
    transfer_type: str | None = None,
) -> QRResult:
    """Generate a terminal QR code and optionally export SVG/PNG files locally."""
    segno = _require_segno()
    payload = qr_payload(
        code,
        engine,
        url=url,
        mode=mode,
        landing_url=landing_url,
        transfer_type=transfer_type,
    )
    qr = segno.make(payload, error="m")
    terminal = render_terminal_qr(payload)

    target_dir = export_dir or default_qr_export_dir()
    safe_code = _sanitize_filename_part(code)

    out_svg: str | None = None
    if save_svg or svg_path:
        out_svg = svg_path or os.path.join(target_dir, f"wormcroc-{safe_code}.svg")
        os.makedirs(os.path.dirname(os.path.abspath(out_svg)), exist_ok=True)
        qr.save(out_svg, scale=6, border=2)

    out_png: str | None = None
    if save_png or png_path:
        out_png = png_path or os.path.join(target_dir, f"wormcroc-{safe_code}.png")
        os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
        qr.save(out_png, scale=8, border=2)

    return QRResult(
        payload=payload,
        terminal=terminal,
        svg_path=out_svg,
        png_path=out_png,
        engine=engine,
        code=code,
    )


def cmd_qr(args, cfg: dict | None = None) -> int:
    """CLI handler for `wormcroc qr <code>`."""
    cfg = cfg if cfg is not None else load_config()
    raw_code = getattr(args, "code", "") or ""
    code = clean_code(raw_code)
    if not code:
        die("Please provide a transfer code for `wormcroc qr <code>`.")

    engine = getattr(args, "engine", None)
    if not engine:
        engine = detect_engine(code)
    if not engine:
        pref = cfg.get("preferred_engine", "ask")
        engine = pref if pref in ("croc", "wormhole") else "croc"

    svg_arg = getattr(args, "svg", None)
    png_arg = getattr(args, "png", None)
    no_terminal = bool(getattr(args, "no_terminal", False))

    qr_format = str(cfg.get("qr_format", "svg")).lower()
    save_svg = bool(svg_arg) or qr_format in ("svg", "both")
    save_png = bool(png_arg) or qr_format in ("png", "both")
    export_dir = cfg.get("qr_export_dir") or None
    mode = getattr(args, "mode", None) or cfg.get("qr_mode", "uri")
    landing_url = (
        getattr(args, "landing_url", None)
        or cfg.get("landing_url")
        or os.environ.get("WORMCROC_LANDING_URL")
        or None
    )

    try:
        result = generate_qr(
            code=code,
            engine=engine,
            export_dir=export_dir,
            save_svg=save_svg,
            save_png=save_png,
            svg_path=svg_arg,
            png_path=png_arg,
            mode=mode,
            landing_url=landing_url,
        )
    except (RuntimeError, ValueError) as exc:
        die(str(exc))

    if not no_terminal:
        say()
        say(result.terminal)
        say()

    say(f"  Engine  : {Style.cyan(result.engine)}")
    say(f"  Payload : {Style.bold(result.payload)}")
    say(f"  Receive : {Style.green('wormcroc get ' + result.code)}")
    if result.engine == "croc":
        say(f"  Browser : {Style.dim(f'https://getcroc.com/?code={result.code}')}")
    if result.svg_path:
        say(f"  SVG     : {result.svg_path}")
    if result.png_path:
        say(f"  PNG     : {result.png_path}")
    return 0
