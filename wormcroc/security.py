"""Device identity, trust management, single-use invitations, and path/secret safety."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .utils import WINDOWS

DEFAULT_INVITATION_TTL_SECONDS = 300

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Bearer tokens
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{6,}", re.IGNORECASE), r"\1[REDACTED]"),
    # HTTP header style
    (re.compile(r"(X-Api-Key\s*[:=]\s*)[^\s,;\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    # URL user:pass@host
    (
        re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^:@/\s]+):([^@/\s]+)@"),
        r"\1[REDACTED]:[REDACTED]@",
    ),
    # Query string secrets
    (
        re.compile(
            r"([?&](?:api_key|apikey|token|secret|password|passwd|signature|auth)=)[^&\s]+",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # JSON / key=value / env var secrets
    (
        re.compile(
            r"([\"']?(?:api_key|secret_key|password|passwd|secret|token|signature|"
            r"private_key|auth_token|daemon_token|CROC_PASS|WORMCROC_SHORTLINK_TOKEN)"
            r"[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def identity_path() -> Path:
    """Return the path to the persistent local device identity file."""
    override = os.environ.get("WORMCROC_IDENTITY", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    if WINDOWS:
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "wormcroc" / "identity.json"
    return Path.home() / ".config" / "wormcroc" / "identity.json"


def _compute_fingerprint(secret_key: str) -> str:
    """Derive a deterministic public fingerprint from a local secret key."""
    digest = hashlib.sha256(f"wormcroc-identity-v1:{secret_key}".encode("utf-8")).hexdigest()
    return f"sha256:{digest[:32]}"


def _enforce_private_perms(path: Path, is_dir: bool = False) -> None:
    if WINDOWS:
        return
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError:
        pass


def load_or_create_identity(
    path: Path | None = None,
    device_name: str | None = None,
) -> dict[str, Any]:
    """Load the persistent device identity or create it with ``0600`` permissions."""
    target = Path(path) if path is not None else identity_path()
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if (
                isinstance(data, dict)
                and data.get("device_id")
                and data.get("public_fingerprint")
                and data.get("secret_key")
            ):
                _enforce_private_perms(target, is_dir=False)
                return data
        except Exception:
            pass

    target.parent.mkdir(parents=True, exist_ok=True)
    _enforce_private_perms(target.parent, is_dir=True)

    secret_key = secrets.token_hex(32)
    identity: dict[str, Any] = {
        "device_id": f"wc-{secrets.token_hex(12)}",
        "device_name": device_name or socket.gethostname() or "wormcroc-device",
        "public_fingerprint": _compute_fingerprint(secret_key),
        "secret_key": secret_key,
        "algorithm": "hmac-sha256",
        "created_at": _utc_now_iso(),
    }

    tmp_path = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp_path.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    _enforce_private_perms(tmp_path, is_dir=False)
    os.replace(tmp_path, target)
    _enforce_private_perms(target, is_dir=False)
    return identity


def sign_payload(payload: str | bytes, secret_key: str) -> str:
    """Sign *payload* with *secret_key* using HMAC-SHA256."""
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    return hmac.new(secret_key.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def verify_payload(payload: str | bytes, signature: str, secret_key: str) -> bool:
    """Verify an HMAC-SHA256 *signature* in constant time."""
    if not signature or not secret_key:
        return False
    expected = sign_payload(payload, secret_key)
    return hmac.compare_digest(expected, signature)


def _default_db_path() -> Path:
    override = os.environ.get("WORMCROC_DB", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "wormcroc" / "wormcroc.db"
    return Path.home() / ".local" / "share" / "wormcroc" / "wormcroc.db"


def _ensure_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trusted_devices (
            device_id TEXT PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            public_fingerprint TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            trusted_at REAL NOT NULL,
            revoked_at REAL
        )
        """
    )
    conn.execute(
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
        """
    )
    conn.commit()


@contextmanager
def _db_conn(store: Any = None) -> Iterator[tuple[sqlite3.Connection, bool]]:
    """Yield ``(conn, managed_tx)`` from *store*, ``wormcroc.store``, or default DB path.

    When ``managed_tx`` is True, the caller is already inside an outer
    transaction (such as ``Store.transaction()``) and must not issue
    ``BEGIN``/``COMMIT``/``ROLLBACK`` directly.
    """
    if isinstance(store, sqlite3.Connection):
        _ensure_tables(store)
        yield store, False
        return

    if store is None:
        try:
            from .store import get_store

            store = get_store()
        except Exception:
            store = None

    if store is not None:
        tx_fn = getattr(store, "transaction", None)
        if callable(tx_fn):
            with tx_fn() as conn:
                yield conn, True
            return
        for attr in ("conn", "_conn"):
            maybe = getattr(store, attr, None)
            if isinstance(maybe, sqlite3.Connection):
                _ensure_tables(maybe)
                yield maybe, False
                return
        connect_fn = getattr(store, "connect", None)
        if callable(connect_fn):
            with connect_fn() as conn:
                _ensure_tables(conn)
                yield conn, False
            return

    db_path = _default_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _ensure_tables(conn)
        yield conn, False
    finally:
        conn.close()


def trust_device(
    device_id: str,
    public_fingerprint: str,
    device_name: str = "",
    notes: str = "",
    store: Any = None,
) -> dict[str, Any]:
    """Explicitly trust a remote device in SQLite ``trusted_devices``."""
    if not device_id or not device_id.strip():
        raise ValueError("device_id must not be empty")
    if not public_fingerprint or not public_fingerprint.strip():
        raise ValueError("public_fingerprint must not be empty")

    now = time.time()
    did = device_id.strip()
    with _db_conn(store) as (conn, managed):
        conn.execute(
            """
            INSERT INTO trusted_devices (
                device_id, name, public_fingerprint, notes, trusted_at, revoked_at
            )
            VALUES (?, ?, ?, ?, ?, NULL)
            ON CONFLICT(device_id) DO UPDATE SET
                name = excluded.name,
                public_fingerprint = excluded.public_fingerprint,
                notes = excluded.notes,
                trusted_at = excluded.trusted_at,
                revoked_at = NULL
            """,
            (did, device_name.strip(), public_fingerprint.strip(), notes, now),
        )
        if not managed:
            conn.commit()
        row = conn.execute(
            "SELECT device_id, name, public_fingerprint, notes, trusted_at, revoked_at "
            "FROM trusted_devices WHERE device_id = ?",
            (did,),
        ).fetchone()
    if row is None:
        return {}
    out = dict(row)
    out["device_name"] = out["name"]
    return out


def revoke_device(device_id: str, store: Any = None) -> bool:
    """Revoke a device in ``trusted_devices``. Returns True if an active trust was revoked."""
    if not device_id or not device_id.strip():
        return False
    now = time.time()
    with _db_conn(store) as (conn, managed):
        cur = conn.execute(
            "UPDATE trusted_devices SET revoked_at = ? "
            "WHERE device_id = ? AND revoked_at IS NULL",
            (now, device_id.strip()),
        )
        if not managed:
            conn.commit()
        return cur.rowcount > 0


def list_trusted_devices(
    include_revoked: bool = False,
    store: Any = None,
) -> list[dict[str, Any]]:
    """Return explicitly trusted devices (excluding revoked unless *include_revoked*)."""
    sql = (
        "SELECT device_id, name, public_fingerprint, notes, trusted_at, revoked_at "
        "FROM trusted_devices "
    )
    if not include_revoked:
        sql += "WHERE revoked_at IS NULL "
    sql += "ORDER BY trusted_at DESC"
    with _db_conn(store) as (conn, _):
        rows = conn.execute(sql).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["device_name"] = item["name"]
        out.append(item)
    return out


def is_trusted(
    device_id: str,
    public_fingerprint: str | None = None,
    store: Any = None,
) -> bool:
    """Return True iff *device_id* is actively trusted (and matches *public_fingerprint* if given)."""
    if not device_id or not device_id.strip():
        return False
    with _db_conn(store) as (conn, _):
        row = conn.execute(
            "SELECT public_fingerprint FROM trusted_devices "
            "WHERE device_id = ? AND revoked_at IS NULL",
            (device_id.strip(),),
        ).fetchone()
    if row is None:
        return False
    if public_fingerprint is not None:
        return hmac.compare_digest(str(row["public_fingerprint"]), public_fingerprint.strip())
    return True


def _hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_invitation(
    sender_device_id: str,
    recipient_device_id: str = "",
    transfer_id: str = "",
    ttl_seconds: int = DEFAULT_INVITATION_TTL_SECONDS,
    store: Any = None,
) -> dict[str, Any]:
    """Create an expiring, single-use transfer invitation backed by SQLite ``invitations``."""
    if not sender_device_id or not sender_device_id.strip():
        raise ValueError("sender_device_id must not be empty")
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")

    now = time.time()
    expires_at = now + float(ttl_seconds)
    invitation_id = f"inv-{secrets.token_hex(8)}"
    token = f"wcinv_{secrets.token_urlsafe(24)}"
    token_hash = _hash_invitation_token(token)

    with _db_conn(store) as (conn, managed):
        conn.execute(
            """
            INSERT INTO invitations (
                invitation_id, token_hash, sender_device_id, recipient_device_id,
                transfer_id, created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL)
            """,
            (
                invitation_id,
                token_hash,
                sender_device_id.strip(),
                recipient_device_id.strip(),
                transfer_id.strip() or None,
                now,
                expires_at,
            ),
        )
        if not managed:
            conn.commit()

    return {
        "invitation_id": invitation_id,
        "token": token,
        "sender_device_id": sender_device_id.strip(),
        "recipient_device_id": recipient_device_id.strip(),
        "transfer_id": transfer_id.strip(),
        "created_at": now,
        "expires_at": expires_at,
    }


def validate_invitation(
    token: str,
    recipient_device_id: str | None = None,
    store: Any = None,
) -> dict[str, Any]:
    """Validate an invitation token without consuming it.

    Checks existence, revocation, expiration, single-use status, and recipient binding.
    """
    if not token or not token.strip():
        return {"valid": False, "reason": "empty token"}

    token_hash = _hash_invitation_token(token.strip())
    with _db_conn(store) as (conn, _):
        row = conn.execute(
            "SELECT invitation_id, sender_device_id, recipient_device_id, transfer_id, "
            "created_at, expires_at, consumed_at, revoked_at "
            "FROM invitations WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()

    if row is None:
        return {"valid": False, "reason": "unknown invitation"}
    if row["revoked_at"] is not None:
        return {"valid": False, "reason": "invitation revoked"}
    if row["consumed_at"] is not None:
        return {"valid": False, "reason": "invitation already consumed"}
    if time.time() > float(row["expires_at"]):
        return {"valid": False, "reason": "invitation expired"}

    bound_recipient = str(row["recipient_device_id"] or "")
    if bound_recipient:
        if not recipient_device_id or not hmac.compare_digest(bound_recipient, recipient_device_id.strip()):
            return {"valid": False, "reason": "recipient mismatch"}

    return {
        "valid": True,
        "reason": None,
        "invitation_id": row["invitation_id"],
        "sender_device_id": row["sender_device_id"],
        "recipient_device_id": bound_recipient,
        "transfer_id": row["transfer_id"],
        "expires_at": row["expires_at"],
    }


def consume_invitation(
    token: str,
    recipient_device_id: str | None = None,
    store: Any = None,
) -> dict[str, Any]:
    """Atomically validate and consume a single-use invitation (prevents replay)."""
    if not token or not token.strip():
        return {"consumed": False, "reason": "empty token"}

    token_hash = _hash_invitation_token(token.strip())
    now = time.time()
    with _db_conn(store) as (conn, managed):
        if not managed:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT invitation_id, sender_device_id, recipient_device_id, transfer_id, "
            "expires_at, consumed_at, revoked_at "
            "FROM invitations WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            if not managed:
                conn.rollback()
            return {"consumed": False, "reason": "unknown invitation"}
        if row["revoked_at"] is not None:
            if not managed:
                conn.rollback()
            return {"consumed": False, "reason": "invitation revoked"}
        if row["consumed_at"] is not None:
            if not managed:
                conn.rollback()
            return {"consumed": False, "reason": "invitation already consumed"}
        if now > float(row["expires_at"]):
            if not managed:
                conn.rollback()
            return {"consumed": False, "reason": "invitation expired"}

        bound_recipient = str(row["recipient_device_id"] or "")
        if bound_recipient:
            if not recipient_device_id or not hmac.compare_digest(bound_recipient, recipient_device_id.strip()):
                if not managed:
                    conn.rollback()
                return {"consumed": False, "reason": "recipient mismatch"}

        cur = conn.execute(
            "UPDATE invitations SET consumed_at = ? "
            "WHERE invitation_id = ? AND consumed_at IS NULL AND revoked_at IS NULL",
            (now, row["invitation_id"]),
        )
        if cur.rowcount != 1:
            if not managed:
                conn.rollback()
            return {"consumed": False, "reason": "invitation already consumed"}
        if not managed:
            conn.commit()

    return {
        "consumed": True,
        "reason": None,
        "invitation_id": row["invitation_id"],
        "sender_device_id": row["sender_device_id"],
        "recipient_device_id": bound_recipient,
        "transfer_id": row["transfer_id"],
        "consumed_at": now,
    }


def revoke_invitation(invitation_id: str, store: Any = None) -> bool:
    """Revoke an unconsumed invitation by ``invitation_id``."""
    if not invitation_id or not invitation_id.strip():
        return False
    now = time.time()
    with _db_conn(store) as (conn, managed):
        cur = conn.execute(
            "UPDATE invitations SET revoked_at = ? "
            "WHERE invitation_id = ? AND revoked_at IS NULL",
            (now, invitation_id.strip()),
        )
        if not managed:
            conn.commit()
        return cur.rowcount > 0


def redact_secrets(text: str) -> str:
    """Redact tokens, passwords, API keys, and credentialed URLs from *text*."""
    if not text:
        return text
    out = text
    for pattern, replacement in _SECRET_PATTERNS:
        out = pattern.sub(replacement, out)
    return out


def validate_destination_path(
    base_dir: str | os.PathLike[str],
    rel_path: str | os.PathLike[str],
) -> Path:
    """Resolve *rel_path* inside *base_dir*, blocking traversal and symlink escapes.

    Raises ``ValueError`` if *rel_path* is empty, absolute, contains ``..``
    components, or traverses/resolves outside *base_dir* via symlinks.
    """
    rel_str = os.fspath(rel_path)
    if not rel_str or not rel_str.strip():
        raise ValueError("destination path must not be empty")
    if "\x00" in rel_str:
        raise ValueError("destination path contains null byte")
    if os.path.isabs(rel_str) or rel_str.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel_str):
        raise ValueError(f"absolute destination paths are not allowed: {rel_str!r}")

    normalized_parts = [p for p in re.split(r"[/\\]+", rel_str) if p and p != "."]
    if not normalized_parts:
        raise ValueError(f"destination path resolves to base directory: {rel_str!r}")
    if any(part == ".." for part in normalized_parts):
        raise ValueError(f"path traversal ('..') is not allowed: {rel_str!r}")

    base = Path(base_dir).resolve(strict=False)
    cur = base
    for part in normalized_parts:
        cur = cur / part
        if cur.is_symlink():
            target = cur.resolve(strict=False)
            try:
                target.relative_to(base)
            except ValueError as exc:
                raise ValueError(f"symlink escape blocked for {rel_str!r}") from exc

    resolved = cur.resolve(strict=False)
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"destination path escapes base directory: {rel_str!r}") from exc

    if resolved == base:
        raise ValueError(f"destination path must point inside base directory: {rel_str!r}")
    return resolved
