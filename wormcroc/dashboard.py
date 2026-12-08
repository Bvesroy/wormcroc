"""Lightweight stdlib terminal progress, status, history, and device dashboard."""

from __future__ import annotations

import shutil
import sys
import time
from typing import Any, Callable, Iterable, Mapping, Sequence

from .utils import Style


def format_bytes(num_bytes: int | float | None) -> str:
    """Format a byte count into a human-readable string."""
    if num_bytes is None:
        return "-"
    val = float(num_bytes)
    if val < 0:
        return "-"
    units = ("B", "KB", "MB", "GB", "TB", "PB")
    idx = 0
    while val >= 1024.0 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(val)} B"
    return f"{val:.1f} {units[idx]}"


def format_speed(bps: int | float | None) -> str:
    """Format bytes per second into a human-readable transfer rate."""
    if bps is None or float(bps) <= 0:
        return "-"
    return f"{format_bytes(bps)}/s"


def format_duration(seconds: int | float | None) -> str:
    """Format a duration in seconds into a compact string."""
    if seconds is None:
        return "-"
    secs = int(max(0, round(float(seconds))))
    if secs < 60:
        return f"{secs}s"
    mins, secs = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {secs:02d}s"
    hours, mins = divmod(mins, 60)
    return f"{hours}h {mins:02d}m"


def progress_bar(done: int | float, total: int | float, width: int = 20) -> str:
    """Render an ASCII/Unicode progress bar with percentage."""
    if width < 4:
        width = 4
    if total <= 0:
        pct = 0.0
        filled = 0
    else:
        pct = max(0.0, min(1.0, float(done) / float(total)))
        filled = int(round(pct * width))
    bar = "#" * filled + "-" * (width - filled)
    return f"[{bar}] {pct * 100:5.1f}%"


def _truncate(text: str, max_len: int) -> str:
    if max_len <= 0:
        return ""
    if len(text) <= max_len:
        return text
    if max_len <= 3:
        return text[:max_len]
    return text[: max_len - 3] + "..."


def _get(obj: Any, *keys: str, default: Any = None) -> Any:
    """Extract first matching key or attribute from a mapping or object."""
    for key in keys:
        if isinstance(obj, Mapping):
            if key in obj and obj[key] is not None:
                return obj[key]
        elif hasattr(obj, key):
            val = getattr(obj, key)
            if val is not None:
                return val
    return default


def render_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    title: str | None = None,
    empty_msg: str = "(none)",
    max_col_width: int = 40,
) -> str:
    """Render a clean aligned plain-text table using stdlib only."""
    lines: list[str] = []
    if title:
        lines.append(Style.bold(title))

    str_headers = [str(h) for h in headers]
    str_rows = [[_truncate(str(cell if cell is not None else "-"), max_col_width) for cell in r] for r in rows]

    if not str_rows:
        lines.append(f"  {Style.dim(empty_msg)}")
        return "\n".join(lines)

    widths = [len(h) for h in str_headers]
    for r in str_rows:
        for i, cell in enumerate(r):
            if i < len(widths):
                widths[i] = max(widths[i], len(cell))

    header_line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(str_headers))
    sep_line = "  ".join("-" * widths[i] for i in range(len(str_headers)))
    lines.append(Style.bold(header_line))
    lines.append(Style.dim(sep_line))

    for r in str_rows:
        padded = [
            (r[i] if i < len(r) else "").ljust(widths[i])
            for i in range(len(str_headers))
        ]
        lines.append("  ".join(padded))
    return "\n".join(lines)


def _format_state(state: str) -> str:
    s = (state or "unknown").lower()
    if s in ("completed", "done", "success", "healthy", "online", "ready", "trusted"):
        return Style.green(state)
    if s in ("active", "running", "transferring", "sending", "receiving"):
        return Style.cyan(state)
    if s in ("paused", "pending", "queued", "retrying", "waiting"):
        return Style.yellow(state)
    if s in ("failed", "error", "cancelled", "canceled", "offline", "unhealthy"):
        return Style.red(state)
    return state


def _normalize_routes(routes: Any) -> list[dict[str, Any]]:
    if not routes:
        return []
    if isinstance(routes, Mapping):
        if "engine" in routes:
            return [dict(routes)]
        out: list[dict[str, Any]] = []
        for k, v in routes.items():
            if isinstance(v, Mapping):
                item = dict(v)
                item.setdefault("engine", k)
                out.append(item)
            else:
                out.append({"engine": k, "status": str(v)})
        return out
    out_list: list[dict[str, Any]] = []
    for r in routes:
        if isinstance(r, Mapping):
            out_list.append(dict(r))
        else:
            out_list.append(
                {
                    "engine": _get(r, "engine", "name", default="-"),
                    "status": _get(r, "status", default="ready" if _get(r, "available", default=True) else "unavailable"),
                    "score": _get(r, "score"),
                    "reason": _get(r, "reason", "note", default="-"),
                }
            )
    return out_list


def render_dashboard(
    transfers: Iterable[Any] | None = None,
    routes: Any = None,
    *,
    width: int | None = None,
    title: str = "wormcroc dashboard",
) -> str:
    """Render a live progress & status dashboard for transfers and routes."""
    term_width = width or shutil.get_terminal_size((88, 24)).columns
    bar_line = "=" * min(max(40, term_width), 100)

    transfer_list = list(transfers or [])
    route_list = _normalize_routes(routes)

    active_count = 0
    pending_count = 0
    done_count = 0
    failed_count = 0
    for t in transfer_list:
        st = str(_get(t, "state", "status", default="pending")).lower()
        if st in ("active", "running", "transferring", "sending", "receiving"):
            active_count += 1
        elif st in ("pending", "queued", "paused", "retrying"):
            pending_count += 1
        elif st in ("completed", "done", "success"):
            done_count += 1
        elif st in ("failed", "error", "cancelled", "canceled"):
            failed_count += 1

    sections: list[str] = [
        Style.bold(title),
        Style.dim(bar_line),
        (
            f"Transfers: {len(transfer_list)} total | "
            f"{Style.cyan(f'{active_count} active')} | "
            f"{Style.yellow(f'{pending_count} queued/paused')} | "
            f"{Style.green(f'{done_count} done')} | "
            f"{Style.red(f'{failed_count} failed')}"
        ),
        "",
    ]

    t_rows: list[list[str]] = []
    for t in transfer_list:
        tid = str(_get(t, "id", "transfer_id", default="-"))[:12]
        name = str(_get(t, "file_name", "filename", "path", "source_path", default="-"))
        direction = str(_get(t, "direction", default="-"))
        engine = str(_get(t, "engine", default="-"))
        state = str(_get(t, "state", "status", default="pending"))
        prio = _get(t, "priority", default="-")
        done_b = _get(t, "bytes_transferred", "transferred_bytes", default=0) or 0
        total_b = _get(t, "total_bytes", "size_bytes", "file_size", default=0) or 0
        speed = _get(t, "speed_bps", "rate_bps")
        eta = _get(t, "eta_seconds", "eta")

        prog = progress_bar(done_b, total_b, width=16) if total_b else "-"
        size_str = f"{format_bytes(done_b)}/{format_bytes(total_b)}" if total_b else format_bytes(done_b)
        t_rows.append(
            [
                tid,
                direction,
                name,
                engine,
                str(prio),
                _format_state(state),
                prog,
                size_str,
                format_speed(speed),
                format_duration(eta),
            ]
        )

    sections.append(
        render_table(
            ["ID", "DIR", "FILE", "ENGINE", "PRIO", "STATE", "PROGRESS", "SIZE", "SPEED", "ETA"],
            t_rows,
            title="Transfers",
            empty_msg="no active or queued transfers",
            max_col_width=28,
        )
    )

    sections.append("")
    r_rows: list[list[str]] = []
    for r in route_list:
        eng = str(_get(r, "engine", "name", default="-"))
        avail = _get(r, "available")
        status = _get(r, "status")
        if status is None:
            status = "ready" if avail is not False else "unavailable"
        score = _get(r, "score")
        latency = _get(r, "latency_ms")
        reason = str(_get(r, "reason", "note", default="-"))
        r_rows.append(
            [
                eng,
                _format_state(str(status)),
                f"{score:.2f}" if isinstance(score, (int, float)) else (str(score) if score is not None else "-"),
                f"{latency:.1f}ms" if isinstance(latency, (int, float)) else "-",
                reason,
            ]
        )

    sections.append(
        render_table(
            ["ENGINE", "STATUS", "SCORE", "LATENCY", "REASON"],
            r_rows,
            title="Routes",
            empty_msg="no route telemetry",
            max_col_width=44,
        )
    )

    return "\n".join(sections)


def render_history(rows: Iterable[Any] | None = None) -> str:
    """Render a formatted transfer history table."""
    table_rows: list[list[str]] = []
    for r in rows or []:
        ts = str(_get(r, "created_at", "timestamp", "completed_at", default="-"))
        tid = str(_get(r, "transfer_id", "id", default="-"))[:12]
        direction = str(_get(r, "direction", default="-"))
        name = str(_get(r, "file_name", "filename", "path", default="-"))
        size_b = _get(r, "size_bytes", "total_bytes", "bytes_transferred")
        engine = str(_get(r, "engine", default="-"))
        state = str(_get(r, "status", "state", default="-"))
        peer = str(_get(r, "peer", "recipient", "device_name", default="-"))
        dur = _get(r, "duration_seconds", "duration_s")
        table_rows.append(
            [
                ts,
                tid,
                direction,
                name,
                format_bytes(size_b),
                engine,
                _format_state(state),
                peer,
                format_duration(dur),
            ]
        )

    return render_table(
        ["TIME", "ID", "DIR", "FILE", "SIZE", "ENGINE", "STATUS", "PEER", "DURATION"],
        table_rows,
        title="Transfer History",
        empty_msg="no transfer history",
        max_col_width=32,
    )


def render_devices(devices: Iterable[Any] | None = None) -> str:
    """Render a formatted discovered/trusted devices table."""
    table_rows: list[list[str]] = []
    for d in devices or []:
        did = str(_get(d, "device_id", "id", default="-"))[:16]
        name = str(_get(d, "device_name", "name", "alias", default="-"))
        host = str(_get(d, "host", "ip", "address", default="-"))
        port = _get(d, "port", default="-")
        trusted = _get(d, "trusted", "is_trusted", default=False)
        trust_str = Style.green("yes") if trusted else Style.dim("no")
        proto = str(_get(d, "protocol", "source", "engine", default="-"))
        seen = str(_get(d, "last_seen", "updated_at", default="-"))
        table_rows.append([did, name, host, str(port), trust_str, proto, seen])

    return render_table(
        ["DEVICE ID", "NAME", "HOST", "PORT", "TRUSTED", "SOURCE", "LAST SEEN"],
        table_rows,
        title="Devices",
        empty_msg="no devices discovered",
        max_col_width=28,
    )


def live_dashboard(
    fetch_fn: Callable[[], tuple[Iterable[Any], Any]],
    *,
    interval: float = 0.5,
    max_iterations: int | None = None,
    stream: Any = None,
) -> None:
    """Continuously render the dashboard to *stream* until interrupted or *max_iterations*."""
    out = stream or sys.stdout
    is_tty = bool(getattr(out, "isatty", lambda: False)())
    iteration = 0
    while max_iterations is None or iteration < max_iterations:
        transfers, routes = fetch_fn()
        frame = render_dashboard(transfers, routes)
        if is_tty:
            out.write("\033[2J\033[H")
        out.write(frame + "\n")
        out.flush()
        iteration += 1
        if max_iterations is not None and iteration >= max_iterations:
            break
        time.sleep(max(0.05, interval))
