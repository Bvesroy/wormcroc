"""Persistent priority transfer queue, multi-recipient fan-out, and schedule manager."""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from enum import IntEnum
from pathlib import Path
from typing import Any, Sequence

from .store import Store, get_store


class Priority(IntEnum):
    """Transfer queue priority levels (lower integer = higher priority)."""

    CRITICAL = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3


def coerce_priority(value: Priority | int | str) -> Priority:
    """Convert an int, string name, or Priority into a Priority enum value."""
    if isinstance(value, Priority):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Priority(max(0, min(3, value)))
    if isinstance(value, str):
        key = value.strip().upper()
        if key in Priority.__members__:
            return Priority[key]
        try:
            return Priority(max(0, min(3, int(key))))
        except ValueError as exc:
            raise ValueError(f"invalid priority: {value!r}") from exc
    raise ValueError(f"invalid priority: {value!r}")


_DURATION_RE = re.compile(r"^\+?(\d+(?:\.\d+)?)\s*(s|sec|secs|m|min|mins|h|hr|hrs|d|day|days)?$", re.I)


def parse_duration_seconds(spec: int | float | str) -> float:
    """Parse a duration like '30m', '2h', '1d', or numeric seconds into float seconds."""
    if isinstance(spec, (int, float)) and not isinstance(spec, bool):
        val = float(spec)
        if val <= 0:
            raise ValueError("duration must be > 0")
        return val
    text = str(spec).strip()
    m = _DURATION_RE.match(text)
    if not m:
        raise ValueError(f"invalid duration: {spec!r}")
    num = float(m.group(1))
    unit = (m.group(2) or "s").lower()
    mult = {
        "s": 1.0,
        "sec": 1.0,
        "secs": 1.0,
        "m": 60.0,
        "min": 60.0,
        "mins": 60.0,
        "h": 3600.0,
        "hr": 3600.0,
        "hrs": 3600.0,
        "d": 86400.0,
        "day": 86400.0,
        "days": 86400.0,
    }[unit]
    val = num * mult
    if val <= 0:
        raise ValueError("duration must be > 0")
    return val


def parse_timestamp(spec: int | float | str, *, now: float | None = None) -> float:
    """Parse a Unix timestamp, relative '+10m' offset, or ISO-8601 datetime string."""
    if isinstance(spec, (int, float)) and not isinstance(spec, bool):
        return float(spec)
    text = str(spec).strip()
    if text.startswith("+"):
        base = time.time() if now is None else float(now)
        return base + parse_duration_seconds(text)
    try:
        return float(text)
    except ValueError:
        pass
    iso = text.replace("Z", "+00:00")
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _parse_metadata(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    raw = row.get("metadata_json") or "{}"
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


class TransferQueue:
    """Persistent priority queue backed by ``store.py`` SQLite ``transfers`` table."""

    def __init__(self, store: Store | None = None, *, db_path: str | Path | None = None) -> None:
        self._owns_store = store is None
        self.store = store if store is not None else get_store(db_path)

    def close(self) -> None:
        """Close the underlying Store if this queue created it."""
        if self._owns_store:
            self.store.close()

    def enqueue(
        self,
        source_path: str = "",
        *,
        direction: str = "send",
        engine: str = "",
        code: str = "",
        priority: Priority | int | str = Priority.NORMAL,
        dest_path: str = "",
        recipient: str = "",
        total_bytes: int = 0,
        metadata: dict[str, Any] | None = None,
        transfer_id: str | None = None,
    ) -> dict[str, Any]:
        """Add a transfer to the persistent queue with ``pending`` state."""
        prio = int(coerce_priority(priority))
        return self.store.create_transfer(
            transfer_id=transfer_id,
            direction=direction,
            engine=engine,
            code=code,
            state="pending",
            priority=prio,
            source_path=source_path,
            dest_path=dest_path,
            recipient=recipient,
            total_bytes=total_bytes,
            metadata=metadata,
        )

    def next_pending(self) -> dict[str, Any] | None:
        """Return the highest-priority pending transfer (ordered by priority, then created_at)."""
        return self.store.query_one(
            "SELECT * FROM transfers WHERE state = 'pending' ORDER BY priority ASC, created_at ASC LIMIT 1"
        )

    def get(self, transfer_id: str) -> dict[str, Any] | None:
        """Fetch a single transfer by ID."""
        return self.store.get_transfer(transfer_id)

    def list_queue(self, *, state: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """List queued transfers ordered by priority then creation time."""
        return self.store.list_transfers(state=state, limit=limit)

    def pause(self, transfer_id: str) -> dict[str, Any] | None:
        """Pause a pending or active transfer."""
        row = self.store.get_transfer(transfer_id)
        if not row:
            return None
        if row["state"] in ("completed", "cancelled"):
            return row
        return self.store.update_transfer_state(transfer_id, "paused")

    def resume(self, transfer_id: str) -> dict[str, Any] | None:
        """Resume a paused transfer back to ``pending``."""
        row = self.store.get_transfer(transfer_id)
        if not row:
            return None
        if row["state"] != "paused":
            return row
        return self.store.update_transfer_state(transfer_id, "pending")

    def cancel(self, transfer_id: str) -> dict[str, Any] | None:
        """Cancel a transfer unless it is already completed."""
        row = self.store.get_transfer(transfer_id)
        if not row:
            return None
        if row["state"] == "completed":
            return row
        return self.store.update_transfer_state(transfer_id, "cancelled")

    def retry(self, transfer_id: str, *, recipient: str | None = None) -> dict[str, Any] | None:
        """Re-queue a failed or cancelled transfer (or a specific fan-out recipient)."""
        if recipient is not None:
            return self.retry_recipient(transfer_id, recipient)
        row = self.store.get_transfer(transfer_id)
        if not row:
            return None
        meta = _parse_metadata(row)
        meta["retry_count"] = int(meta.get("retry_count", 0)) + 1
        return self.store.update_transfer_state(
            transfer_id,
            "pending",
            error="",
            metadata=meta,
        )

    def reprioritize(self, transfer_id: str, priority: Priority | int | str) -> dict[str, Any] | None:
        """Change a transfer's priority without altering its current state."""
        row = self.store.get_transfer(transfer_id)
        if not row:
            return None
        prio = int(coerce_priority(priority))
        return self.store.update_transfer_state(transfer_id, row["state"], priority=prio)

    def mark_active(self, transfer_id: str) -> dict[str, Any] | None:
        """Mark a transfer as ``active``."""
        return self.store.update_transfer_state(transfer_id, "active")

    def mark_completed(self, transfer_id: str, *, transferred_bytes: int | None = None) -> dict[str, Any] | None:
        """Mark a transfer as ``completed``."""
        return self.store.update_transfer_state(
            transfer_id,
            "completed",
            transferred_bytes=transferred_bytes,
            error="",
        )

    def mark_failed(self, transfer_id: str, *, error: str = "") -> dict[str, Any] | None:
        """Mark a transfer as ``failed`` with an error message."""
        return self.store.update_transfer_state(transfer_id, "failed", error=error)

    # ------------------------------------------------------------------
    # Multi-recipient fan-out
    # ------------------------------------------------------------------

    def enqueue_multi_recipient(
        self,
        source_path: str,
        recipients: Sequence[str],
        *,
        direction: str = "send",
        engine: str = "",
        priority: Priority | int | str = Priority.NORMAL,
        dest_path: str = "",
        total_bytes: int = 0,
        metadata: dict[str, Any] | None = None,
        group_id: str | None = None,
    ) -> dict[str, Any]:
        """Fan out a transfer to multiple recipients with independent per-recipient tracking."""
        clean_recipients = [r.strip() for r in recipients if r and r.strip()]
        if not clean_recipients:
            raise ValueError("at least one recipient is required")

        gid = group_id or f"grp-{uuid.uuid4().hex[:12]}"
        base_meta = dict(metadata or {})
        children: list[dict[str, Any]] = []
        total = len(clean_recipients)

        for idx, rec in enumerate(clean_recipients):
            child_meta = {
                **base_meta,
                "group_id": gid,
                "fanout_index": idx,
                "fanout_total": total,
            }
            child = self.enqueue(
                source_path,
                direction=direction,
                engine=engine,
                priority=priority,
                dest_path=dest_path,
                recipient=rec,
                total_bytes=total_bytes,
                metadata=child_meta,
            )
            children.append(child)

        return {
            "group_id": gid,
            "source_path": source_path,
            "total_recipients": total,
            "transfers": children,
        }

    def get_multi_recipient_status(self, group_id: str) -> dict[str, Any]:
        """Return aggregated and per-recipient status for a fan-out group."""
        rows = self.store.query_all(
            "SELECT * FROM transfers WHERE metadata_json LIKE ? ORDER BY created_at ASC",
            (f'%"group_id": "{group_id}"%',),
        )
        matched = [r for r in rows if _parse_metadata(r).get("group_id") == group_id]
        by_recipient: dict[str, dict[str, Any]] = {}
        counts: dict[str, int] = {}
        for r in matched:
            st = r["state"]
            counts[st] = counts.get(st, 0) + 1
            by_recipient[r["recipient"]] = {
                "transfer_id": r["id"],
                "state": st,
                "error": r["error"],
                "transferred_bytes": r["transferred_bytes"],
                "total_bytes": r["total_bytes"],
            }
        return {
            "group_id": group_id,
            "total": len(matched),
            "counts": counts,
            "recipients": by_recipient,
            "transfers": matched,
        }

    def retry_recipient(self, group_id: str, recipient: str) -> dict[str, Any] | None:
        """Independently retry a single recipient's transfer within a fan-out group."""
        status = self.get_multi_recipient_status(group_id)
        entry = status["recipients"].get(recipient)
        if not entry:
            return None
        return self.retry(entry["transfer_id"])


class ScheduleManager:
    """Persists and evaluates scheduled transfers in SQLite ``schedules`` table."""

    def __init__(self, store: Store | None = None, *, db_path: str | Path | None = None) -> None:
        self._owns_store = store is None
        self.store = store if store is not None else get_store(db_path)

    def close(self) -> None:
        """Close the underlying Store if this manager created it."""
        if self._owns_store:
            self.store.close()

    def add_schedule(
        self,
        transfer_spec: dict[str, Any],
        *,
        run_at: int | float | str | None = None,
        every_seconds: int | float | str | None = None,
        when_device: str = "",
        when_network: str = "",
        enabled: bool = True,
        schedule_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Persist a scheduled transfer (--at, --every, --when-device, --when-network)."""
        cur_now = time.time() if now is None else float(now)
        sid = schedule_id or f"sched-{uuid.uuid4().hex[:12]}"
        parsed_run_at = parse_timestamp(run_at, now=cur_now) if run_at is not None else None
        parsed_every = parse_duration_seconds(every_seconds) if every_seconds is not None else None

        if parsed_run_at is None and parsed_every is None and not when_device and not when_network:
            raise ValueError("schedule requires at least one of run_at, every_seconds, when_device, or when_network")

        if parsed_run_at is not None:
            next_run = parsed_run_at
        elif parsed_every is not None:
            next_run = cur_now + parsed_every
        else:
            next_run = None

        with self.store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO schedules (
                    id, transfer_spec_json, run_at, interval_seconds,
                    when_device, when_network, enabled, last_run_at, next_run_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    sid,
                    json.dumps(transfer_spec, sort_keys=True),
                    parsed_run_at,
                    parsed_every,
                    when_device.strip(),
                    when_network.strip(),
                    1 if enabled else 0,
                    next_run,
                    cur_now,
                ),
            )
        row = self.get_schedule(sid)
        assert row is not None
        return row

    def get_schedule(self, schedule_id: str) -> dict[str, Any] | None:
        """Fetch a schedule by ID, with decoded ``transfer_spec``."""
        row = self.store.query_one("SELECT * FROM schedules WHERE id = ?", (schedule_id,))
        if row:
            row["transfer_spec"] = json.loads(row["transfer_spec_json"])
        return row

    def list_schedules(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        """List all persisted schedules."""
        if enabled_only:
            rows = self.store.query_all("SELECT * FROM schedules WHERE enabled = 1 ORDER BY created_at ASC")
        else:
            rows = self.store.query_all("SELECT * FROM schedules ORDER BY created_at ASC")
        for r in rows:
            r["transfer_spec"] = json.loads(r["transfer_spec_json"])
        return rows

    def set_enabled(self, schedule_id: str, enabled: bool) -> bool:
        """Enable or disable a schedule."""
        with self.store.transaction() as conn:
            cur = conn.execute(
                "UPDATE schedules SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, schedule_id),
            )
            return cur.rowcount > 0

    def remove_schedule(self, schedule_id: str) -> bool:
        """Delete a schedule by ID."""
        with self.store.transaction() as conn:
            cur = conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            return cur.rowcount > 0

    def evaluate_due(
        self,
        *,
        now: float | None = None,
        available_devices: Sequence[str] | None = None,
        active_networks: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate enabled schedules and return those that are due, updating their next run."""
        cur_now = time.time() if now is None else float(now)
        avail_devs = {d.strip().lower() for d in (available_devices or []) if d}
        avail_nets = {n.strip().lower() for n in (active_networks or []) if n}

        due_specs: list[dict[str, Any]] = []
        rows = self.list_schedules(enabled_only=True)

        for row in rows:
            sid = row["id"]
            next_run = row.get("next_run_at")
            interval = row.get("interval_seconds")
            req_dev = (row.get("when_device") or "").strip().lower()
            req_net = (row.get("when_network") or "").strip().lower()

            if next_run is not None and cur_now < float(next_run):
                continue
            if req_dev and req_dev not in avail_devs:
                continue
            if req_net and req_net not in avail_nets:
                continue

            spec = dict(row["transfer_spec"])
            due_specs.append(
                {
                    "schedule_id": sid,
                    "transfer_spec": spec,
                    **spec,
                }
            )

            with self.store.transaction() as conn:
                if interval is not None:
                    new_next = cur_now + float(interval)
                    conn.execute(
                        "UPDATE schedules SET last_run_at = ?, next_run_at = ? WHERE id = ?",
                        (cur_now, new_next, sid),
                    )
                else:
                    conn.execute(
                        "UPDATE schedules SET last_run_at = ?, next_run_at = NULL, enabled = 0 WHERE id = ?",
                        (cur_now, sid),
                    )

        return due_specs
