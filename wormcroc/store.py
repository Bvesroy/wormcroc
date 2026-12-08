"""Lightweight SQLite checkpoint, history, device, and schedule store."""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .utils import WINDOWS


def default_db_path() -> Path:
    """Return the path to the wormcroc SQLite database."""
    override = os.environ.get("WORMCROC_DB", "").strip()
    if override:
        if override == ":memory:":
            return Path(":memory:")
        return Path(os.path.expanduser(override))
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "wormcroc" / "wormcroc.db"
    return Path.home() / ".local" / "share" / "wormcroc" / "wormcroc.db"


MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (
        1,
        "Initial wormcroc v2 schema",
        [
            """
            CREATE TABLE IF NOT EXISTS transfers (
                id TEXT PRIMARY KEY,
                direction TEXT NOT NULL DEFAULT 'send',
                engine TEXT NOT NULL DEFAULT '',
                code TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'pending',
                priority INTEGER NOT NULL DEFAULT 2,
                source_path TEXT NOT NULL DEFAULT '',
                dest_path TEXT NOT NULL DEFAULT '',
                recipient TEXT NOT NULL DEFAULT '',
                total_bytes INTEGER NOT NULL DEFAULT 0,
                transferred_bytes INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                completed_at REAL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_transfers_state_prio ON transfers(state, priority, created_at)",
            """
            CREATE TABLE IF NOT EXISTS transfer_files (
                id TEXT PRIMARY KEY,
                transfer_id TEXT NOT NULL REFERENCES transfers(id) ON DELETE CASCADE,
                rel_path TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                hash_alg TEXT NOT NULL DEFAULT '',
                file_hash TEXT NOT NULL DEFAULT '',
                sha256 TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'pending',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                UNIQUE(transfer_id, rel_path)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS transfer_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transfer_id TEXT NOT NULL REFERENCES transfers(id) ON DELETE CASCADE,
                file_id TEXT REFERENCES transfer_files(id) ON DELETE CASCADE,
                file_key TEXT NOT NULL DEFAULT '',
                chunk_index INTEGER NOT NULL,
                offset_bytes INTEGER NOT NULL DEFAULT 0,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                hash_alg TEXT NOT NULL DEFAULT '',
                chunk_hash TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL,
                UNIQUE(transfer_id, file_key, chunk_index)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_chunks_transfer_state ON transfer_chunks(transfer_id, state, chunk_index)",
            """
            CREATE TABLE IF NOT EXISTS devices (
                device_id TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                host TEXT NOT NULL DEFAULT '',
                port INTEGER NOT NULL DEFAULT 0,
                protocol TEXT NOT NULL DEFAULT '',
                fingerprint TEXT NOT NULL DEFAULT '',
                capabilities_json TEXT NOT NULL DEFAULT '{}',
                last_seen REAL NOT NULL,
                created_at REAL NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS trusted_devices (
                device_id TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                public_fingerprint TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                trusted_at REAL NOT NULL,
                revoked_at REAL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS engine_profiles (
                engine TEXT PRIMARY KEY,
                binary_path TEXT NOT NULL DEFAULT '',
                version TEXT NOT NULL DEFAULT '',
                avg_mbps REAL NOT NULL DEFAULT 0.0,
                reliability_score REAL NOT NULL DEFAULT 1.0,
                supports_resume INTEGER NOT NULL DEFAULT 0,
                supports_lan INTEGER NOT NULL DEFAULT 0,
                supports_offline INTEGER NOT NULL DEFAULT 0,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                updated_at REAL NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS network_routes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_host TEXT NOT NULL DEFAULT '',
                engine TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'auto',
                score REAL NOT NULL DEFAULT 0.0,
                latency_ms REAL,
                reason TEXT NOT NULL DEFAULT '',
                multipath_supported INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS benchmark_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                engine TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                throughput_mbps REAL NOT NULL DEFAULT 0.0,
                disk_read_mbps REAL NOT NULL DEFAULT 0.0,
                disk_write_mbps REAL NOT NULL DEFAULT 0.0,
                hash_alg TEXT NOT NULL DEFAULT '',
                hash_mbps REAL NOT NULL DEFAULT 0.0,
                peak_rss_bytes INTEGER NOT NULL DEFAULT 0,
                cpu_seconds REAL NOT NULL DEFAULT 0.0,
                duration_seconds REAL NOT NULL DEFAULT 0.0,
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_benchmarks_engine_time ON benchmark_results(engine, created_at)",
            """
            CREATE TABLE IF NOT EXISTS transfer_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transfer_id TEXT,
                direction TEXT NOT NULL DEFAULT 'send',
                engine TEXT NOT NULL DEFAULT '',
                peer TEXT NOT NULL DEFAULT '',
                filename TEXT NOT NULL DEFAULT '',
                size_bytes INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'completed',
                sha256 TEXT NOT NULL DEFAULT '',
                hash_alg TEXT NOT NULL DEFAULT '',
                file_hash TEXT NOT NULL DEFAULT '',
                duration_seconds REAL NOT NULL DEFAULT 0.0,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_history_created ON transfer_history(created_at DESC)",
            """
            CREATE TABLE IF NOT EXISTS schedules (
                id TEXT PRIMARY KEY,
                transfer_spec_json TEXT NOT NULL,
                run_at REAL,
                interval_seconds REAL,
                when_device TEXT NOT NULL DEFAULT '',
                when_network TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_run_at REAL,
                next_run_at REAL,
                created_at REAL NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL DEFAULT 'info',
                category TEXT NOT NULL DEFAULT 'general',
                message TEXT NOT NULL,
                transfer_id TEXT,
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at DESC)",
            """
            CREATE TABLE IF NOT EXISTS invitations (
                token_hash TEXT PRIMARY KEY,
                invitation_id TEXT NOT NULL UNIQUE,
                sender_device_id TEXT NOT NULL DEFAULT '',
                recipient_device_id TEXT NOT NULL DEFAULT '',
                transfer_id TEXT,
                expires_at REAL NOT NULL,
                consumed_at REAL,
                revoked_at REAL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_invitations_expires ON invitations(expires_at)",
        ],
    ),
]


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _json_dumps(data: Any) -> str:
    return json.dumps(data if data is not None else {}, sort_keys=True)


class Store:
    """Thread-safe SQLite store with WAL mode, foreign keys, and migrations."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        raw = db_path if db_path is not None else default_db_path()
        self.is_memory = str(raw) == ":memory:"
        self.db_path = Path(":memory:") if self.is_memory else Path(os.path.expanduser(str(raw)))
        self._lock = threading.RLock()

        if not self.is_memory:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        self._configure_connection()
        self._migrate()

    def _configure_connection(self) -> None:
        with self._lock:
            if not self.is_memory:
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=30000")
            self.integrity_check()

    def integrity_check(self) -> bool:
        """Run ``PRAGMA integrity_check`` and raise RuntimeError if corrupted."""
        with self._lock:
            rows = self._conn.execute("PRAGMA integrity_check").fetchall()
            if len(rows) != 1 or rows[0][0] != "ok":
                details = ", ".join(str(r[0]) for r in rows)
                raise RuntimeError(f"SQLite integrity_check failed: {details}")
            return True

    def schema_version(self) -> int:
        """Return the highest applied schema migration version."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM schema_version"
            ).fetchone()
            return int(row[0]) if row else 0

    def _migrate(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY,
                    applied_at REAL NOT NULL,
                    description TEXT NOT NULL DEFAULT ''
                )
                """
            )
            current = self.schema_version()
            for version, description, statements in MIGRATIONS:
                if version <= current:
                    continue
                with self.transaction() as conn:
                    for stmt in statements:
                        conn.execute(stmt)
                    conn.execute(
                        "INSERT INTO schema_version (version, applied_at, description) VALUES (?, ?, ?)",
                        (version, time.time(), description),
                    )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute a block inside an atomic SQLite transaction."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        """Execute a single SQL statement atomically."""
        with self._lock:
            if self._conn.in_transaction:
                return self._conn.execute(sql, params)
            with self.transaction() as conn:
                return conn.execute(sql, params)

    def query_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        """Fetch a single row as a dict, or None."""
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return _row_to_dict(row)

    def query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """Fetch all matching rows as a list of dicts."""
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Transfers & Chunks
    # ------------------------------------------------------------------

    def create_transfer(
        self,
        *,
        transfer_id: str | None = None,
        direction: str = "send",
        engine: str = "",
        code: str = "",
        state: str = "pending",
        priority: int = 2,
        source_path: str = "",
        dest_path: str = "",
        recipient: str = "",
        total_bytes: int = 0,
        transferred_bytes: int = 0,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert a new transfer record and return it."""
        tid = transfer_id or uuid.uuid4().hex
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO transfers (
                    id, direction, engine, code, state, priority,
                    source_path, dest_path, recipient, total_bytes,
                    transferred_bytes, error, metadata_json,
                    created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)
                """,
                (
                    tid,
                    direction,
                    engine,
                    code,
                    state,
                    int(priority),
                    source_path,
                    dest_path,
                    recipient,
                    int(total_bytes),
                    int(transferred_bytes),
                    _json_dumps(metadata),
                    now,
                    now,
                    now if state in ("completed", "failed", "cancelled") else None,
                ),
            )
        row = self.get_transfer(tid)
        assert row is not None
        return row

    def get_transfer(self, transfer_id: str) -> dict[str, Any] | None:
        """Return a transfer row by ID."""
        return self.query_one("SELECT * FROM transfers WHERE id = ?", (transfer_id,))

    def list_transfers(
        self,
        *,
        state: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List transfers ordered by priority and creation time."""
        if state is not None:
            return self.query_all(
                "SELECT * FROM transfers WHERE state = ? ORDER BY priority ASC, created_at ASC LIMIT ?",
                (state, int(limit)),
            )
        return self.query_all(
            "SELECT * FROM transfers ORDER BY priority ASC, created_at ASC LIMIT ?",
            (int(limit),),
        )

    def update_transfer_state(
        self,
        transfer_id: str,
        state: str,
        *,
        transferred_bytes: int | None = None,
        error: str | None = None,
        code: str | None = None,
        engine: str | None = None,
        priority: int | None = None,
        metadata: dict[str, Any] | None = None,
        completed_at: float | None = None,
    ) -> dict[str, Any] | None:
        """Atomically update a transfer's state and optional progress fields."""
        now = time.time()
        fields = ["state = ?", "updated_at = ?"]
        params: list[Any] = [state, now]

        if transferred_bytes is not None:
            fields.append("transferred_bytes = ?")
            params.append(int(transferred_bytes))
        if error is not None:
            fields.append("error = ?")
            params.append(error)
        if code is not None:
            fields.append("code = ?")
            params.append(code)
        if engine is not None:
            fields.append("engine = ?")
            params.append(engine)
        if priority is not None:
            fields.append("priority = ?")
            params.append(int(priority))
        if metadata is not None:
            fields.append("metadata_json = ?")
            params.append(_json_dumps(metadata))
        if completed_at is not None:
            fields.append("completed_at = ?")
            params.append(float(completed_at))
        elif state in ("completed", "failed", "cancelled"):
            fields.append("completed_at = COALESCE(completed_at, ?)")
            params.append(now)

        params.append(transfer_id)
        with self.transaction() as conn:
            conn.execute(
                f"UPDATE transfers SET {', '.join(fields)} WHERE id = ?",
                tuple(params),
            )
        return self.get_transfer(transfer_id)

    def upsert_chunk(
        self,
        transfer_id: str,
        chunk_index: int,
        *,
        file_id: str | None = None,
        file_key: str = "",
        offset_bytes: int = 0,
        size_bytes: int = 0,
        hash_alg: str = "",
        chunk_hash: str = "",
        state: str = "pending",
        increment_attempts: bool = False,
    ) -> dict[str, Any]:
        """Atomically insert or update a chunk checkpoint."""
        now = time.time()
        effective_key = file_key or (file_id or "")
        attempts_inc = 1 if increment_attempts else 0
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO transfer_chunks (
                    transfer_id, file_id, file_key, chunk_index,
                    offset_bytes, size_bytes, hash_alg, chunk_hash,
                    state, attempts, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(transfer_id, file_key, chunk_index) DO UPDATE SET
                    file_id = COALESCE(excluded.file_id, transfer_chunks.file_id),
                    offset_bytes = excluded.offset_bytes,
                    size_bytes = excluded.size_bytes,
                    hash_alg = CASE WHEN excluded.hash_alg != '' THEN excluded.hash_alg ELSE transfer_chunks.hash_alg END,
                    chunk_hash = CASE WHEN excluded.chunk_hash != '' THEN excluded.chunk_hash ELSE transfer_chunks.chunk_hash END,
                    state = excluded.state,
                    attempts = transfer_chunks.attempts + ?,
                    updated_at = excluded.updated_at
                """,
                (
                    transfer_id,
                    file_id,
                    effective_key,
                    int(chunk_index),
                    int(offset_bytes),
                    int(size_bytes),
                    hash_alg,
                    chunk_hash,
                    state,
                    attempts_inc,
                    now,
                    attempts_inc,
                ),
            )
        row = self.query_one(
            "SELECT * FROM transfer_chunks WHERE transfer_id = ? AND file_key = ? AND chunk_index = ?",
            (transfer_id, effective_key, int(chunk_index)),
        )
        assert row is not None
        return row

    def get_pending_chunks(
        self,
        transfer_id: str,
        *,
        file_id: str | None = None,
        file_key: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return unfinished chunks for *transfer_id* ordered by chunk_index."""
        clauses = ["transfer_id = ?", "state NOT IN ('completed', 'verified')"]
        params: list[Any] = [transfer_id]
        if file_id is not None:
            clauses.append("file_id = ?")
            params.append(file_id)
        if file_key is not None:
            clauses.append("file_key = ?")
            params.append(file_key)
        return self.query_all(
            f"SELECT * FROM transfer_chunks WHERE {' AND '.join(clauses)} ORDER BY chunk_index ASC",
            tuple(params),
        )

    # ------------------------------------------------------------------
    # History, Benchmarks & Events
    # ------------------------------------------------------------------

    def record_history(
        self,
        *,
        transfer_id: str | None = None,
        direction: str = "send",
        engine: str = "",
        peer: str = "",
        filename: str = "",
        size_bytes: int = 0,
        status: str = "completed",
        sha256: str = "",
        hash_alg: str = "",
        file_hash: str = "",
        duration_seconds: float = 0.0,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a completed or failed transfer in ``transfer_history``."""
        now = time.time()
        with self.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO transfer_history (
                    transfer_id, direction, engine, peer, filename,
                    size_bytes, status, sha256, hash_alg, file_hash,
                    duration_seconds, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transfer_id,
                    direction,
                    engine,
                    peer,
                    filename,
                    int(size_bytes),
                    status,
                    sha256,
                    hash_alg,
                    file_hash,
                    float(duration_seconds),
                    _json_dumps(metadata),
                    now,
                ),
            )
            row_id = cur.lastrowid
        row = self.query_one("SELECT * FROM transfer_history WHERE id = ?", (row_id,))
        assert row is not None
        return row

    def search_history(
        self,
        query: str = "",
        *,
        direction: str | None = None,
        engine: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Search ``transfer_history`` with optional text and field filters."""
        clauses: list[str] = []
        params: list[Any] = []

        if query.strip():
            like = f"%{query.strip()}%"
            clauses.append(
                "(filename LIKE ? OR peer LIKE ? OR engine LIKE ? OR COALESCE(transfer_id, '') LIKE ? OR status LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        if direction is not None:
            clauses.append("direction = ?")
            params.append(direction)
        if engine is not None:
            clauses.append("engine = ?")
            params.append(engine)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(limit))
        return self.query_all(
            f"SELECT * FROM transfer_history {where} ORDER BY created_at DESC, id DESC LIMIT ?",
            tuple(params),
        )

    def export_history(
        self,
        fmt: str = "json",
        *,
        query: str = "",
        limit: int = 1000,
    ) -> str:
        """Export matching ``transfer_history`` rows as JSON or CSV."""
        rows = self.search_history(query=query, limit=limit)
        norm = fmt.strip().lower()
        if norm == "json":
            return json.dumps(rows, indent=2)
        if norm == "csv":
            buf = io.StringIO()
            fieldnames = [
                "id",
                "transfer_id",
                "direction",
                "engine",
                "peer",
                "filename",
                "size_bytes",
                "status",
                "sha256",
                "hash_alg",
                "file_hash",
                "duration_seconds",
                "metadata_json",
                "created_at",
            ]
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
            return buf.getvalue()
        raise ValueError(f"unsupported export format: {fmt!r}")

    def record_benchmark(
        self,
        engine: str,
        *,
        size_bytes: int = 0,
        throughput_mbps: float = 0.0,
        disk_read_mbps: float = 0.0,
        disk_write_mbps: float = 0.0,
        hash_alg: str = "",
        hash_mbps: float = 0.0,
        peak_rss_bytes: int = 0,
        cpu_seconds: float = 0.0,
        duration_seconds: float = 0.0,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store a benchmark measurement in ``benchmark_results``."""
        now = time.time()
        with self.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO benchmark_results (
                    engine, size_bytes, throughput_mbps, disk_read_mbps,
                    disk_write_mbps, hash_alg, hash_mbps, peak_rss_bytes,
                    cpu_seconds, duration_seconds, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    engine,
                    int(size_bytes),
                    float(throughput_mbps),
                    float(disk_read_mbps),
                    float(disk_write_mbps),
                    hash_alg,
                    float(hash_mbps),
                    int(peak_rss_bytes),
                    float(cpu_seconds),
                    float(duration_seconds),
                    _json_dumps(details),
                    now,
                ),
            )
            row_id = cur.lastrowid
        row = self.query_one("SELECT * FROM benchmark_results WHERE id = ?", (row_id,))
        assert row is not None
        return row

    def log_event(
        self,
        message: str,
        *,
        level: str = "info",
        category: str = "general",
        transfer_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append an event entry to ``events``."""
        now = time.time()
        with self.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO events (level, category, message, transfer_id, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (level, category, message, transfer_id, _json_dumps(details), now),
            )
            row_id = cur.lastrowid
        row = self.query_one("SELECT * FROM events WHERE id = ?", (row_id,))
        assert row is not None
        return row

    def cleanup_old_records(self, days: int = 90) -> dict[str, int]:
        """Delete old completed/expired records older than *days* and return counts."""
        cutoff = time.time() - (max(0, int(days)) * 86400)
        counts: dict[str, int] = {}
        with self.transaction() as conn:
            counts["events"] = conn.execute(
                "DELETE FROM events WHERE created_at < ?",
                (cutoff,),
            ).rowcount
            counts["network_routes"] = conn.execute(
                "DELETE FROM network_routes WHERE created_at < ?",
                (cutoff,),
            ).rowcount
            counts["benchmark_results"] = conn.execute(
                "DELETE FROM benchmark_results WHERE created_at < ?",
                (cutoff,),
            ).rowcount
            counts["transfer_history"] = conn.execute(
                "DELETE FROM transfer_history WHERE created_at < ?",
                (cutoff,),
            ).rowcount
            counts["invitations"] = conn.execute(
                "DELETE FROM invitations WHERE expires_at < ? OR (consumed_at IS NOT NULL AND consumed_at < ?) OR (revoked_at IS NOT NULL AND revoked_at < ?)",
                (cutoff, cutoff, cutoff),
            ).rowcount
            counts["transfers"] = conn.execute(
                "DELETE FROM transfers WHERE state IN ('completed', 'failed', 'cancelled') AND COALESCE(completed_at, updated_at) < ?",
                (cutoff,),
            ).rowcount
        return counts


# ----------------------------------------------------------------------
# Module-level convenience wrappers
# ----------------------------------------------------------------------

_DEFAULT_STORE: Store | None = None
_DEFAULT_LOCK = threading.Lock()


def get_store(db_path: str | Path | None = None) -> Store:
    """Return a Store for *db_path*, or the shared default Store."""
    if db_path is not None:
        return Store(db_path)
    global _DEFAULT_STORE
    with _DEFAULT_LOCK:
        target = default_db_path()
        if _DEFAULT_STORE is None or _DEFAULT_STORE.db_path != target:
            if _DEFAULT_STORE is not None:
                _DEFAULT_STORE.close()
            _DEFAULT_STORE = Store(target)
        return _DEFAULT_STORE


@contextmanager
def _use_store(store: Store | None = None, db_path: str | Path | None = None) -> Iterator[Store]:
    """Yield an explicit Store, a temporary Store for *db_path*, or the default Store."""
    if store is not None:
        yield store
        return
    if db_path is not None:
        with Store(db_path) as tmp:
            yield tmp
        return
    yield get_store()


def create_transfer(*, store: Store | None = None, db_path: str | Path | None = None, **kwargs: Any) -> dict[str, Any]:
    with _use_store(store, db_path) as s:
        return s.create_transfer(**kwargs)


def update_transfer_state(
    transfer_id: str,
    state: str,
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
    **kwargs: Any,
) -> dict[str, Any] | None:
    with _use_store(store, db_path) as s:
        return s.update_transfer_state(transfer_id, state, **kwargs)


def upsert_chunk(
    transfer_id: str,
    chunk_index: int,
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    with _use_store(store, db_path) as s:
        return s.upsert_chunk(transfer_id, chunk_index, **kwargs)


def get_pending_chunks(
    transfer_id: str,
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    with _use_store(store, db_path) as s:
        return s.get_pending_chunks(transfer_id, **kwargs)


def record_history(*, store: Store | None = None, db_path: str | Path | None = None, **kwargs: Any) -> dict[str, Any]:
    with _use_store(store, db_path) as s:
        return s.record_history(**kwargs)


def search_history(
    query: str = "",
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    with _use_store(store, db_path) as s:
        return s.search_history(query=query, **kwargs)


def export_history(
    fmt: str = "json",
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
    **kwargs: Any,
) -> str:
    with _use_store(store, db_path) as s:
        return s.export_history(fmt=fmt, **kwargs)


def record_benchmark(
    engine: str,
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    with _use_store(store, db_path) as s:
        return s.record_benchmark(engine, **kwargs)


def log_event(
    message: str,
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    with _use_store(store, db_path) as s:
        return s.log_event(message, **kwargs)


def cleanup_old_records(
    days: int = 90,
    *,
    store: Store | None = None,
    db_path: str | Path | None = None,
) -> dict[str, int]:
    with _use_store(store, db_path) as s:
        return s.cleanup_old_records(days=days)
