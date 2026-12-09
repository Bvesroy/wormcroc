"""Reproducible local I/O, hashing, resource, and engine loopback benchmarks."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
try:
    import resource
except ImportError:  # Windows
    resource = None  # type: ignore[assignment]
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator

from .utils import WINDOWS, have, human_bytes

_DEFAULT_CHUNK_SIZE = 1024 * 1024  # 1 MiB


def deterministic_bytes(size_bytes: int, chunk_size: int = _DEFAULT_CHUNK_SIZE) -> Iterator[bytes]:
    """Yield *size_bytes* of reproducible deterministic non-zero bytes."""
    if size_bytes <= 0:
        return
    seed_block = hashlib.sha256(b"wormcroc-benchmark-seed-v1").digest()
    # Expand a 64 KiB deterministic pattern block once for fast streaming.
    unit = b"".join(
        hashlib.sha256(seed_block + i.to_bytes(4, "big")).digest()
        for i in range(64)
    )  # 2048 bytes
    pattern = unit * max(1, (min(chunk_size, 65536) + len(unit) - 1) // len(unit))
    pattern = pattern[: min(chunk_size, 65536)]

    remaining = int(size_bytes)
    while remaining > 0:
        to_emit = min(remaining, chunk_size)
        if to_emit <= len(pattern):
            yield pattern[:to_emit]
        else:
            reps, rem = divmod(to_emit, len(pattern))
            buf = pattern * reps
            if rem:
                buf += pattern[:rem]
            yield buf
        remaining -= to_emit


def _mbps(num_bytes: int, elapsed_s: float) -> float:
    """Convert bytes and seconds into Megabytes/sec (MB/s, 10^6 bytes) and Mbps."""
    if elapsed_s <= 0:
        return 0.0
    return round((num_bytes * 8.0) / (elapsed_s * 1_000_000.0), 3)


def _mibs(num_bytes: int, elapsed_s: float) -> float:
    """Convert bytes and seconds into MiB/s."""
    if elapsed_s <= 0:
        return 0.0
    return round(num_bytes / (elapsed_s * 1024.0 * 1024.0), 3)


def measure_disk_io(size_bytes: int, chunk_size: int = _DEFAULT_CHUNK_SIZE) -> dict[str, Any]:
    """Measure real local disk sequential write (with fsync) and read throughput."""
    if size_bytes <= 0:
        raise ValueError("size_bytes must be positive")

    fd, tmp_path = tempfile.mkstemp(prefix="wormcroc-bench-", suffix=".bin")
    os.close(fd)
    try:
        t0 = time.perf_counter()
        with open(tmp_path, "wb") as f:
            for chunk in deterministic_bytes(size_bytes, chunk_size=chunk_size):
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        write_s = max(time.perf_counter() - t0, 1e-9)

        t1 = time.perf_counter()
        bytes_read = 0
        with open(tmp_path, "rb") as f:
            while True:
                buf = f.read(chunk_size)
                if not buf:
                    break
                bytes_read += len(buf)
        read_s = max(time.perf_counter() - t1, 1e-9)

        return {
            "size_bytes": size_bytes,
            "bytes_read": bytes_read,
            "write_s": round(write_s, 6),
            "write_mbps": _mbps(size_bytes, write_s),
            "write_mibs": _mibs(size_bytes, write_s),
            "read_s": round(read_s, 6),
            "read_mbps": _mbps(bytes_read, read_s),
            "read_mibs": _mibs(bytes_read, read_s),
        }
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def measure_hashing(size_bytes: int, chunk_size: int = _DEFAULT_CHUNK_SIZE) -> dict[str, Any]:
    """Measure real SHA-256 and BLAKE3 (or BLAKE2b fallback) hashing throughput."""
    if size_bytes <= 0:
        raise ValueError("size_bytes must be positive")

    # Pre-materialize chunks up to 4 MiB or stream deterministically to isolate hash speed
    chunks = list(deterministic_bytes(size_bytes, chunk_size=chunk_size))

    t0 = time.perf_counter()
    sha = hashlib.sha256()
    for c in chunks:
        sha.update(c)
    sha_digest = sha.hexdigest()
    sha_s = max(time.perf_counter() - t0, 1e-9)

    blake3_mod = None
    try:
        import blake3 as _blake3  # type: ignore

        blake3_mod = _blake3
    except ImportError:
        blake3_mod = None

    if blake3_mod is not None:
        primary_algo = "blake3"
        t1 = time.perf_counter()
        h = blake3_mod.blake3()
        for c in chunks:
            h.update(c)
        primary_digest = h.hexdigest()
        primary_s = max(time.perf_counter() - t1, 1e-9)
    else:
        primary_algo = "blake2b"
        t1 = time.perf_counter()
        h = hashlib.blake2b()
        for c in chunks:
            h.update(c)
        primary_digest = h.hexdigest()
        primary_s = max(time.perf_counter() - t1, 1e-9)

    return {
        "size_bytes": size_bytes,
        "primary_algorithm": primary_algo,
        "blake3_installed": blake3_mod is not None,
        "primary_s": round(primary_s, 6),
        "primary_mbps": _mbps(size_bytes, primary_s),
        "primary_mibs": _mibs(size_bytes, primary_s),
        "primary_digest": primary_digest,
        "sha256_s": round(sha_s, 6),
        "sha256_mbps": _mbps(size_bytes, sha_s),
        "sha256_mibs": _mibs(size_bytes, sha_s),
        "sha256_digest": sha_digest,
    }


def _windows_peak_rss_bytes() -> int:
    """Best-effort peak RSS bytes on Windows via GetProcessMemoryInfo."""
    try:
        import ctypes
        from ctypes import wintypes

        class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        proc = ctypes.windll.kernel32.GetCurrentProcess()  # type: ignore[attr-defined]
        if ctypes.windll.psapi.GetProcessMemoryInfo(proc, ctypes.byref(counters), counters.cb):  # type: ignore[attr-defined]
            return int(counters.PeakWorkingSetSize)
    except Exception:
        pass
    return 0


def _rss_bytes(ru_maxrss: int) -> int:
    """Normalize resource.getrusage().ru_maxrss to bytes (bytes on macOS, KiB on Linux)."""
    if sys.platform == "darwin":
        return int(ru_maxrss)
    return int(ru_maxrss) * 1024


def measure_localsend_loopback(size_bytes: int) -> dict[str, Any]:
    """Run a genuine LocalSend v2 HTTP loopback transfer on 127.0.0.1 and verify SHA-256."""
    expected_sha = hashlib.sha256()
    payload_chunks = list(deterministic_bytes(size_bytes, chunk_size=_DEFAULT_CHUNK_SIZE))
    for c in payload_chunks:
        expected_sha.update(c)
    expected_digest = expected_sha.hexdigest()

    received_state: dict[str, Any] = {
        "bytes": 0,
        "sha256": "",
        "session_id": "bench-session-1",
        "file_id": "bench-file-1",
        "token": "bench-token-1",
    }

    class _LocalSendBenchHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/localsend/v2/prepare-upload":
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length) if length > 0 else b""
                resp = json.dumps(
                    {
                        "sessionId": received_state["session_id"],
                        "files": {received_state["file_id"]: received_state["token"]},
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            if parsed.path == "/api/localsend/v2/upload":
                length = int(self.headers.get("Content-Length", "0"))
                h = hashlib.sha256()
                remaining = length
                total = 0
                while remaining > 0:
                    block = self.rfile.read(min(remaining, 262144))
                    if not block:
                        break
                    h.update(block)
                    total += len(block)
                    remaining -= len(block)
                received_state["bytes"] = total
                received_state["sha256"] = h.hexdigest()
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalSendBenchHandler)
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        t0 = time.perf_counter()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            prep_body = json.dumps(
                {
                    "info": {"alias": "wormcroc-bench", "version": "2.0"},
                    "files": {
                        "bench-file-1": {
                            "id": "bench-file-1",
                            "fileName": "benchmark.bin",
                            "size": size_bytes,
                            "fileType": "application/octet-stream",
                            "sha256": expected_digest,
                        }
                    },
                }
            ).encode("utf-8")
            conn.request(
                "POST",
                "/api/localsend/v2/prepare-upload",
                body=prep_body,
                headers={"Content-Type": "application/json"},
            )
            prep_resp = conn.getresponse()
            prep_data = json.loads(prep_resp.read().decode("utf-8"))
            sid = prep_data["sessionId"]
            tok = prep_data["files"]["bench-file-1"]

            upload_path = (
                f"/api/localsend/v2/upload?sessionId={urllib.parse.quote(sid)}"
                f"&fileId=bench-file-1&token={urllib.parse.quote(tok)}"
            )
            conn.putrequest("POST", upload_path)
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Content-Length", str(size_bytes))
            conn.endheaders()
            for chunk in payload_chunks:
                conn.send(chunk)
            up_resp = conn.getresponse()
            _ = up_resp.read()
            if up_resp.status != 200:
                raise RuntimeError(f"LocalSend loopback upload failed with HTTP {up_resp.status}")
        finally:
            conn.close()
        elapsed_s = max(time.perf_counter() - t0, 1e-9)
    finally:
        server.shutdown()
        server.server_close()
        srv_thread.join(timeout=2.0)

    verified = (
        received_state["bytes"] == size_bytes
        and received_state["sha256"] == expected_digest
    )
    return {
        "engine": "localsend",
        "available": True,
        "status": "measured",
        "bytes_transferred": received_state["bytes"],
        "duration_s": round(elapsed_s, 6),
        "throughput_mbps": _mbps(received_state["bytes"], elapsed_s),
        "throughput_mibs": _mibs(received_state["bytes"], elapsed_s),
        "verified": verified,
        "protocol": "localsend-v2-http-loopback",
    }


def _check_engine_available(engine: str, registry: Any = None) -> bool:
    if registry is not None:
        adapter = None
        if hasattr(registry, "get") and callable(registry.get):
            try:
                adapter = registry.get(engine)
            except Exception:
                adapter = None
        elif isinstance(registry, dict):
            adapter = registry.get(engine)
        if adapter is not None:
            is_avail = getattr(adapter, "is_available", None)
            if callable(is_avail):
                try:
                    return bool(is_avail())
                except Exception:
                    return False
            if isinstance(adapter, dict):
                return bool(adapter.get("available", False))

    if engine == "localsend":
        return True
    if engine == "lightning":
        return have("lightning-p2p") or have("lightning")
    return have(engine)


def _default_db_path() -> Path:
    override = os.environ.get("WORMCROC_DB", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "wormcroc" / "wormcroc.db"
    return Path.home() / ".local" / "share" / "wormcroc" / "wormcroc.db"


def _persist_benchmark(result: dict[str, Any], store: Any = None) -> str | None:
    """Persist benchmark results into SQLite ``benchmark_results``."""
    # 1. Use store.record_benchmark if provided
    if store is not None and hasattr(store, "record_benchmark") and callable(store.record_benchmark):
        try:
            store.record_benchmark(result)
            return "store.record_benchmark"
        except Exception:
            pass

    # 2. Try importing wormcroc.store if no explicit store was given
    if store is None:
        try:
            from . import store as store_mod  # type: ignore

            if hasattr(store_mod, "record_benchmark") and callable(store_mod.record_benchmark):
                store_mod.record_benchmark(result)
                return "wormcroc.store"
        except Exception:
            pass

    # 3. Direct SQLite fallback (supports store as Path/str/Connection or default DB)
    close_conn = False
    conn: sqlite3.Connection | None = None
    db_label: str | None = None
    try:
        if isinstance(store, sqlite3.Connection):
            conn = store
            db_label = ":memory:"
        else:
            db_path = Path(store) if isinstance(store, (str, Path)) else _default_db_path()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(db_path))
            close_conn = True
            db_label = str(db_path)

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS benchmark_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                engine TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                disk_write_mbps REAL,
                disk_read_mbps REAL,
                hash_algorithm TEXT,
                hash_mbps REAL,
                sha256_mbps REAL,
                loopback_mbps REAL,
                peak_rss_bytes INTEGER,
                cpu_total_s REAL,
                payload_json TEXT NOT NULL
            )
            """
        )
        disk = result.get("disk", {})
        hashing = result.get("hashing", {})
        res = result.get("resources", {})
        engines_map = result.get("engines", {})
        payload = json.dumps(result)
        ts = float(result.get("timestamp", time.time()))
        size_bytes = int(result.get("size_bytes", 0))

        if engines_map:
            for eng_name, eng_data in engines_map.items():
                conn.execute(
                    """
                    INSERT INTO benchmark_results (
                        created_at, engine, size_bytes, disk_write_mbps, disk_read_mbps,
                        hash_algorithm, hash_mbps, sha256_mbps, loopback_mbps,
                        peak_rss_bytes, cpu_total_s, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ts,
                        eng_name,
                        size_bytes,
                        disk.get("write_mbps"),
                        disk.get("read_mbps"),
                        hashing.get("primary_algorithm"),
                        hashing.get("primary_mbps"),
                        hashing.get("sha256_mbps"),
                        eng_data.get("throughput_mbps"),
                        res.get("peak_rss_bytes"),
                        res.get("cpu_total_s"),
                        payload,
                    ),
                )
        else:
            conn.execute(
                """
                INSERT INTO benchmark_results (
                    created_at, engine, size_bytes, disk_write_mbps, disk_read_mbps,
                    hash_algorithm, hash_mbps, sha256_mbps, loopback_mbps,
                    peak_rss_bytes, cpu_total_s, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    "system",
                    size_bytes,
                    disk.get("write_mbps"),
                    disk.get("read_mbps"),
                    hashing.get("primary_algorithm"),
                    hashing.get("primary_mbps"),
                    hashing.get("sha256_mbps"),
                    None,
                    res.get("peak_rss_bytes"),
                    res.get("cpu_total_s"),
                    payload,
                ),
            )
        conn.commit()
        return db_label
    except Exception:
        return None
    finally:
        if close_conn and conn is not None:
            conn.close()


def format_benchmark_summary(result: dict[str, Any]) -> str:
    """Format a structured benchmark result dict into a readable terminal summary."""
    disk = result.get("disk", {})
    hashing = result.get("hashing", {})
    res = result.get("resources", {})
    engines = result.get("engines", {})

    lines = [
        f"wormcroc benchmark ({human_bytes(result.get('size_bytes', 0))}, deterministic bytes)",
        f"  Disk Write : {disk.get('write_mbps', 0):.1f} Mbps ({disk.get('write_mibs', 0):.1f} MiB/s) in {disk.get('write_s', 0):.3f}s",
        f"  Disk Read  : {disk.get('read_mbps', 0):.1f} Mbps ({disk.get('read_mibs', 0):.1f} MiB/s) in {disk.get('read_s', 0):.3f}s",
        f"  Hash ({hashing.get('primary_algorithm', 'blake2b')}): {hashing.get('primary_mbps', 0):.1f} Mbps ({hashing.get('primary_mibs', 0):.1f} MiB/s)",
        f"  Hash (sha256) : {hashing.get('sha256_mbps', 0):.1f} Mbps ({hashing.get('sha256_mibs', 0):.1f} MiB/s)",
        f"  Peak RSS RAM  : {res.get('peak_rss_mb', 0):.2f} MiB",
        f"  CPU Time      : user={res.get('cpu_user_s', 0):.3f}s sys={res.get('cpu_sys_s', 0):.3f}s total={res.get('cpu_total_s', 0):.3f}s",
        "  Engine Loopback:",
    ]
    for name, info in engines.items():
        status = info.get("status", "unknown")
        mbps = info.get("throughput_mbps")
        if mbps is not None:
            lines.append(
                f"    - {name:<10}: {mbps:.1f} Mbps ({info.get('throughput_mibs', 0):.1f} MiB/s) [{status}]"
            )
        else:
            lines.append(f"    - {name:<10}: {status}")
    return "\n".join(lines)


def run_benchmark(
    engines: list[str] | tuple[str, ...] | None = None,
    size_bytes: int = 10 * 1024 * 1024,
    registry: Any = None,
    store: Any = None,
) -> dict[str, Any]:
    """Run real local disk, hashing, resource, and engine loopback benchmarks."""
    if size_bytes <= 0:
        raise ValueError("size_bytes must be positive")

    target_engines = list(engines) if engines is not None else [
        "localsend",
        "croc",
        "wormhole",
        "fsend",
        "lightning",
    ]

    ru_start = resource.getrusage(resource.RUSAGE_SELF) if resource is not None else None
    cpu_start = time.process_time()
    t_total_start = time.perf_counter()

    disk_res = measure_disk_io(size_bytes)
    hash_res = measure_hashing(size_bytes)

    engine_results: dict[str, dict[str, Any]] = {}
    for eng in target_engines:
        avail = _check_engine_available(eng, registry=registry)
        if eng == "localsend" and avail:
            engine_results[eng] = measure_localsend_loopback(size_bytes)
        elif not avail:
            engine_results[eng] = {
                "engine": eng,
                "available": False,
                "status": "unavailable",
                "throughput_mbps": None,
                "throughput_mibs": None,
            }
        else:
            engine_results[eng] = {
                "engine": eng,
                "available": True,
                "status": "available_not_benchmarked",
                "throughput_mbps": None,
                "throughput_mibs": None,
            }

    total_s = max(time.perf_counter() - t_total_start, 1e-9)
    if resource is not None and ru_start is not None:
        ru_end = resource.getrusage(resource.RUSAGE_SELF)
        cpu_user_s = round(max(0.0, ru_end.ru_utime - ru_start.ru_utime), 6)
        cpu_sys_s = round(max(0.0, ru_end.ru_stime - ru_start.ru_stime), 6)
        cpu_total_s = round(cpu_user_s + cpu_sys_s, 6)
        peak_rss_bytes = _rss_bytes(ru_end.ru_maxrss)
    else:
        cpu_user_s = round(max(0.0, time.process_time() - cpu_start), 6)
        cpu_sys_s = 0.0
        cpu_total_s = cpu_user_s
        peak_rss_bytes = _windows_peak_rss_bytes()

    result: dict[str, Any] = {
        "timestamp": time.time(),
        "size_bytes": size_bytes,
        "total_duration_s": round(total_s, 6),
        "disk": disk_res,
        "hashing": hash_res,
        "resources": {
            "peak_rss_bytes": peak_rss_bytes,
            "peak_rss_mb": round(peak_rss_bytes / (1024.0 * 1024.0), 3),
            "cpu_user_s": cpu_user_s,
            "cpu_sys_s": cpu_sys_s,
            "cpu_total_s": round(cpu_user_s + cpu_sys_s, 6),
        },
        "engines": engine_results,
    }

    stored_at = _persist_benchmark(result, store=store)
    result["stored_at"] = stored_at
    result["summary"] = format_benchmark_summary(result)
    return result
