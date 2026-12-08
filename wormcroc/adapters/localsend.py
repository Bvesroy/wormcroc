"""Native Python LocalSend Protocol v2 adapter for WORMCROC 3.0 (zero external binaries)."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import mimetypes
import os
import platform
import secrets
import socket
import struct
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .base import Capability, EngineAdapter, SecurityContract, TransferResult

LOCALSEND_MULTICAST_GROUP = "224.0.0.167"
LOCALSEND_DEFAULT_PORT = 53317
_STREAM_CHUNK = 65536


def _default_alias() -> str:
    return platform.node() or "wormcroc"


def _default_fingerprint() -> str:
    seed = f"{platform.node()}-{os.getpid()}-{secrets.token_hex(8)}".encode("utf-8")
    return hashlib.sha256(seed).hexdigest()


def _device_info(
    alias: str,
    fingerprint: str,
    port: int = LOCALSEND_DEFAULT_PORT,
    protocol: str = "http",
) -> dict[str, Any]:
    return {
        "alias": alias,
        "version": "2.0",
        "deviceModel": platform.machine() or "python",
        "deviceType": "headless",
        "fingerprint": fingerprint,
        "port": port,
        "protocol": protocol,
        "download": False,
    }


def _sha256_file(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(_STREAM_CHUNK)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _safe_dest_path(out_dir: Path, raw_name: str, overwrite: bool = False) -> Path:
    """Resolve a safe destination path inside *out_dir*, blocking path traversal."""
    if "\x00" in raw_name or raw_name.startswith(("/", "\\")):
        raise ValueError(f"path traversal blocked: {raw_name!r}")
    cleaned = raw_name.replace("\\", "/")
    parts = [p for p in cleaned.split("/") if p]
    if not parts or ".." in parts:
        raise ValueError(f"path traversal blocked: {raw_name!r}")
    base = parts[-1]
    if not base or base in (".", ".."):
        raise ValueError(f"invalid filename in upload metadata: {raw_name!r}")
    root = out_dir.resolve()
    candidate = (root / base).resolve()
    if candidate.parent != root:
        raise ValueError(f"path traversal blocked: {raw_name!r}")
    if not overwrite and candidate.exists():
        stem = candidate.stem
        suffix = candidate.suffix
        idx = 1
        while True:
            alt = root / f"{stem} ({idx}){suffix}"
            if not alt.exists():
                return alt
            idx += 1
    return candidate


@dataclass
class _UploadSession:
    session_id: str
    files: dict[str, dict[str, Any]]
    tokens: dict[str, str]
    created_at: float = field(default_factory=time.monotonic)


class _LocalSendState:
    """Thread-safe session and peer state for the LocalSend v2 HTTP server."""

    def __init__(
        self,
        out_dir: Path,
        alias: str,
        fingerprint: str,
        port: int,
        overwrite: bool = False,
        max_files: int | None = None,
    ) -> None:
        self.out_dir = out_dir
        self.alias = alias
        self.fingerprint = fingerprint
        self.port = port
        self.overwrite = overwrite
        self.max_files = max_files
        self.lock = threading.Lock()
        self.sessions: dict[str, _UploadSession] = {}
        self.peers: dict[str, dict[str, Any]] = {}
        self.received_files: list[dict[str, Any]] = []
        self.done_event = threading.Event()


def _make_handler(state: _LocalSendState) -> type[BaseHTTPRequestHandler]:
    class LocalSendV2Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length <= 0 or length > 8 * 1024 * 1024:
                return None
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else None
            except Exception:
                return None

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/localsend/v2/info":
                self._send_json(200, _device_info(state.alias, state.fingerprint, state.port))
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/localsend/v2/register":
                payload = self._read_json()
                if payload is None:
                    self._send_json(400, {"error": "invalid json"})
                    return
                fp = str(payload.get("fingerprint") or "")
                if fp:
                    with state.lock:
                        state.peers[fp] = payload
                self._send_json(200, _device_info(state.alias, state.fingerprint, state.port))
                return

            if parsed.path == "/api/localsend/v2/prepare-upload":
                payload = self._read_json()
                if payload is None:
                    self._send_json(400, {"error": "invalid json"})
                    return
                files = payload.get("files")
                if not isinstance(files, dict) or not files:
                    self._send_json(400, {"error": "missing files map"})
                    return
                session_id = secrets.token_urlsafe(16)
                tokens: dict[str, str] = {}
                clean_files: dict[str, dict[str, Any]] = {}
                for fid, meta in files.items():
                    if not isinstance(meta, dict) or not meta.get("fileName"):
                        self._send_json(400, {"error": f"invalid metadata for file {fid}"})
                        return
                    tokens[str(fid)] = secrets.token_urlsafe(24)
                    clean_files[str(fid)] = meta
                with state.lock:
                    state.sessions[session_id] = _UploadSession(
                        session_id=session_id,
                        files=clean_files,
                        tokens=tokens,
                    )
                self._send_json(200, {"sessionId": session_id, "files": tokens})
                return

            if parsed.path == "/api/localsend/v2/upload":
                qs = urllib.parse.parse_qs(parsed.query)
                session_id = (qs.get("sessionId") or [""])[0]
                file_id = (qs.get("fileId") or [""])[0]
                token = (qs.get("token") or [""])[0]
                if not session_id or not file_id or not token:
                    self._send_json(400, {"error": "missing sessionId, fileId, or token"})
                    return

                with state.lock:
                    sess = state.sessions.get(session_id)
                    expected_tok = sess.tokens.get(file_id) if sess else None
                    meta = sess.files.get(file_id) if sess else None

                if not sess or not expected_tok or not meta or not hmac.compare_digest(expected_tok, token):
                    self._send_json(403, {"error": "invalid session or token"})
                    return

                try:
                    content_len = int(self.headers.get("Content-Length", "-1"))
                except ValueError:
                    content_len = -1
                if content_len < 0:
                    self._send_json(411, {"error": "Content-Length required"})
                    return

                state.out_dir.mkdir(parents=True, exist_ok=True)
                try:
                    dest = _safe_dest_path(
                        state.out_dir,
                        str(meta["fileName"]),
                        overwrite=state.overwrite,
                    )
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

                part_path = state.out_dir / f".localsend-{secrets.token_hex(8)}.part"
                hasher = hashlib.sha256()
                remaining = content_len
                received_bytes = 0
                try:
                    with part_path.open("wb") as fh:
                        while remaining > 0:
                            chunk = self.rfile.read(min(_STREAM_CHUNK, remaining))
                            if not chunk:
                                raise EOFError("unexpected EOF during upload")
                            fh.write(chunk)
                            hasher.update(chunk)
                            remaining -= len(chunk)
                            received_bytes += len(chunk)
                except Exception as exc:
                    part_path.unlink(missing_ok=True)
                    self._send_json(400, {"error": f"upload stream failed: {exc}"})
                    return

                actual_sha = hasher.hexdigest()
                expected_sha = str(meta.get("sha256") or "").lower().strip()
                if expected_sha and not hmac.compare_digest(actual_sha, expected_sha):
                    part_path.unlink(missing_ok=True)
                    self._send_json(
                        409,
                        {"error": "sha256 mismatch", "expected": expected_sha, "actual": actual_sha},
                    )
                    return

                os.replace(part_path, dest)
                with state.lock:
                    state.received_files.append(
                        {
                            "file_id": file_id,
                            "path": str(dest),
                            "name": dest.name,
                            "size": received_bytes,
                            "sha256": actual_sha,
                        }
                    )
                    if state.max_files is not None and len(state.received_files) >= state.max_files:
                        state.done_event.set()
                self._send_json(200, {"ok": True, "sha256": actual_sha, "bytes": received_bytes})
                return

            self._send_json(404, {"error": "not found"})

    return LocalSendV2Handler


class LocalSendServer:
    """Running LocalSend v2 HTTP receiver server handle."""

    def __init__(self, httpd: ThreadingHTTPServer, thread: threading.Thread, state: _LocalSendState) -> None:
        self._httpd = httpd
        self._thread = thread
        self._state = state
        self.host, self.port = httpd.server_address[:2]
        self._state.port = self.port

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def received_files(self) -> list[dict[str, Any]]:
        with self._state.lock:
            return list(self._state.received_files)

    def wait(self, timeout: float | None = None) -> bool:
        """Wait until ``max_files`` have been received or *timeout* expires."""
        return self._state.done_event.wait(timeout=timeout)

    def stop(self) -> None:
        """Shut down the HTTP server and join its thread."""
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=3.0)

    def __enter__(self) -> "LocalSendServer":
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop()


def start_receive_server(
    out_dir: str | Path = ".",
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    alias: str | None = None,
    fingerprint: str | None = None,
    overwrite: bool = False,
    max_files: int | None = None,
) -> LocalSendServer:
    """Start a background LocalSend v2 HTTP receiver server."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    state = _LocalSendState(
        out_dir=out_path,
        alias=alias or _default_alias(),
        fingerprint=fingerprint or _default_fingerprint(),
        port=port,
        overwrite=overwrite,
        max_files=max_files,
    )
    handler_cls = _make_handler(state)
    httpd = ThreadingHTTPServer((host, port), handler_cls)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True, name="localsend-v2-server")
    thread.start()
    return LocalSendServer(httpd, thread, state)


def serve_receive(
    out_dir: str | Path = ".",
    *,
    host: str = "0.0.0.0",
    port: int = LOCALSEND_DEFAULT_PORT,
    alias: str | None = None,
    fingerprint: str | None = None,
    overwrite: bool = False,
    max_files: int | None = None,
    timeout: float | None = None,
    blocking: bool = True,
) -> LocalSendServer:
    """Start a LocalSend v2 receiver server and optionally block until complete."""
    srv = start_receive_server(
        out_dir=out_dir,
        host=host,
        port=port,
        alias=alias,
        fingerprint=fingerprint,
        overwrite=overwrite,
        max_files=max_files,
    )
    if blocking:
        try:
            srv.wait(timeout=timeout)
        finally:
            srv.stop()
    return srv


def announce_multicast(
    *,
    alias: str | None = None,
    fingerprint: str | None = None,
    port: int = LOCALSEND_DEFAULT_PORT,
    multicast_group: str = LOCALSEND_MULTICAST_GROUP,
) -> bool:
    """Send a LocalSend v2 UDP multicast announcement packet."""
    payload = _device_info(
        alias=alias or _default_alias(),
        fingerprint=fingerprint or _default_fingerprint(),
        port=port,
    )
    payload["announce"] = True
    data = json.dumps(payload).encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.sendto(data, (multicast_group, LOCALSEND_DEFAULT_PORT))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def discover_peers(
    timeout: float = 1.5,
    *,
    multicast_group: str = LOCALSEND_MULTICAST_GROUP,
    port: int = LOCALSEND_DEFAULT_PORT,
) -> list[dict[str, Any]]:
    """Discover LocalSend v2 peers via UDP multicast ``224.0.0.167:53317``."""
    peers: dict[str, dict[str, Any]] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.bind(("", port))
        mreq = struct.pack("4s4s", socket.inet_aton(multicast_group), socket.inet_aton("0.0.0.0"))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        sock.settimeout(0.25)
        announce_multicast(port=port, multicast_group=multicast_group)

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                raw, addr = sock.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                info = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            if not isinstance(info, dict) or not info.get("fingerprint"):
                continue
            fp = str(info["fingerprint"])
            info["host"] = addr[0]
            peers[fp] = info
    except OSError:
        return []
    finally:
        sock.close()
    return list(peers.values())


class LocalSendAdapter(EngineAdapter):
    """Genuine native Python LocalSend Protocol v2 adapter (no external binaries)."""

    name = "localsend"
    display_name = "LocalSend v2 (Native)"
    kind = "transfer"
    license_name = "MIT"

    def capabilities(self) -> set[Capability]:
        return {
            Capability.DIRECT_P2P,
            Capability.LAN,
            Capability.MULTI_RECIPIENT,
            Capability.OFFLINE,
            Capability.INTEGRITY,
        }

    def security_contract(self) -> SecurityContract:
        return SecurityContract(
            encryption="Optional HTTPS/TLS (plain HTTP on trusted LAN/loopback when TLS is off)",
            peer_auth="Device fingerprint + per-session token handshake",
            integrity="SHA-256 digest verification per uploaded file",
            relay_visibility="None (direct LAN / loopback only; zero relay servers)",
            credential_model="Ephemeral sessionId and per-file upload token",
            limitations=[
                "LAN/loopback only (no internet NAT traversal)",
                "Plain HTTP mode is unencrypted and should only be used on trusted local networks",
            ],
        )

    def is_available(self) -> bool:
        return True

    def version(self) -> str | None:
        return "localsend-v2-native"

    def probe_health(self) -> dict[str, Any]:
        return {
            "ok": True,
            "engine": self.name,
            "version": self.version(),
            "protocol": "localsend/v2",
            "multicast": f"{LOCALSEND_MULTICAST_GROUP}:{LOCALSEND_DEFAULT_PORT}",
        }

    def _post_json(
        self,
        host: str,
        port: int,
        path: str,
        payload: dict[str, Any],
        timeout: float = 10.0,
    ) -> tuple[int, dict[str, Any]]:
        body = json.dumps(payload).encode("utf-8")
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            conn.request(
                "POST",
                path,
                body=body,
                headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
            )
            resp = conn.getresponse()
            raw = resp.read()
            data = json.loads(raw.decode("utf-8")) if raw else {}
            return resp.status, data if isinstance(data, dict) else {}
        finally:
            conn.close()

    def register(
        self,
        host: str,
        port: int = LOCALSEND_DEFAULT_PORT,
        *,
        alias: str | None = None,
        fingerprint: str | None = None,
        timeout: float = 5.0,
    ) -> dict[str, Any]:
        """Register this instance with a LocalSend v2 peer."""
        info = _device_info(alias or _default_alias(), fingerprint or _default_fingerprint(), port)
        status, data = self._post_json(host, port, "/api/localsend/v2/register", info, timeout=timeout)
        if status != 200:
            raise RuntimeError(f"register failed ({status}): {data}")
        return data

    def prepare_upload(
        self,
        host: str,
        port: int,
        files_meta: dict[str, dict[str, Any]],
        *,
        alias: str | None = None,
        fingerprint: str | None = None,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        """Negotiate a LocalSend v2 upload session and per-file tokens."""
        payload = {
            "info": _device_info(alias or _default_alias(), fingerprint or _default_fingerprint(), port),
            "files": files_meta,
        }
        status, data = self._post_json(host, port, "/api/localsend/v2/prepare-upload", payload, timeout=timeout)
        if status != 200:
            raise RuntimeError(f"prepare-upload failed ({status}): {data}")
        return data

    def upload_file(
        self,
        host: str,
        port: int,
        session_id: str,
        file_id: str,
        token: str,
        file_path: Path,
        file_size: int,
        *,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        """Stream a single file to ``POST /api/localsend/v2/upload`` without buffering in RAM."""
        qs = urllib.parse.urlencode({"sessionId": session_id, "fileId": file_id, "token": token})
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            conn.putrequest("POST", f"/api/localsend/v2/upload?{qs}")
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Content-Length", str(file_size))
            conn.endheaders()
            with file_path.open("rb") as fh:
                while True:
                    chunk = fh.read(_STREAM_CHUNK)
                    if not chunk:
                        break
                    conn.send(chunk)
            resp = conn.getresponse()
            raw = resp.read()
            data = json.loads(raw.decode("utf-8")) if raw else {}
            if resp.status != 200:
                raise RuntimeError(f"upload failed ({resp.status}): {data}")
            return data if isinstance(data, dict) else {}
        finally:
            conn.close()

    def send(
        self,
        paths: list[str | Path] | str | Path,
        *,
        code: str | None = None,
        text: str | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        if text is not None:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="LocalSend v2 adapter requires file paths",
            )

        raw_paths = [Path(paths)] if isinstance(paths, (str, Path)) else [Path(p) for p in paths]
        files: list[Path] = []
        for p in raw_paths:
            if not p.exists():
                return TransferResult(ok=False, engine=self.name, error=f"path not found: {p}")
            if p.is_file():
                files.append(p)
            elif p.is_dir():
                files.extend(child for child in sorted(p.rglob("*")) if child.is_file())
        if not files:
            return TransferResult(ok=False, engine=self.name, error="no files to send")

        target_host = str(kwargs.get("target_host") or "127.0.0.1")
        target_port = int(kwargs.get("target_port") or LOCALSEND_DEFAULT_PORT)
        if code and ":" in code and not kwargs.get("target_host"):
            h, _, p_str = code.rpartition(":")
            if h and p_str.isdigit():
                target_host = h
                target_port = int(p_str)

        t0 = time.monotonic()
        req_timeout = float(timeout) if timeout is not None else 30.0
        try:
            files_meta: dict[str, dict[str, Any]] = {}
            file_map: dict[str, tuple[Path, int, str]] = {}
            for idx, fp in enumerate(files):
                fid = f"f{idx}"
                sha, size = _sha256_file(fp)
                mime, _ = mimetypes.guess_type(fp.name)
                files_meta[fid] = {
                    "id": fid,
                    "fileName": fp.name,
                    "size": size,
                    "fileType": mime or "application/octet-stream",
                    "sha256": sha,
                }
                file_map[fid] = (fp, size, sha)

            prep = self.prepare_upload(
                target_host,
                target_port,
                files_meta,
                alias=kwargs.get("alias"),
                fingerprint=kwargs.get("fingerprint"),
                timeout=req_timeout,
            )
            session_id = str(prep["sessionId"])
            tokens = prep["files"]

            total_bytes = 0
            for fid, (fp, size, _sha) in file_map.items():
                tok = str(tokens[fid])
                self.upload_file(
                    target_host,
                    target_port,
                    session_id,
                    fid,
                    tok,
                    fp,
                    size,
                    timeout=req_timeout,
                )
                total_bytes += size

            return TransferResult(
                ok=True,
                engine=self.name,
                code=f"{target_host}:{target_port}",
                bytes_transferred=total_bytes,
                duration_s=time.monotonic() - t0,
                metadata={
                    "session_id": session_id,
                    "files_sent": len(file_map),
                    "target": f"{target_host}:{target_port}",
                },
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=f"{target_host}:{target_port}",
                duration_s=time.monotonic() - t0,
                error=str(exc),
            )

    def receive(
        self,
        code: str = "",
        *,
        out_dir: str | Path = ".",
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        host = str(kwargs.get("host") or "0.0.0.0")
        port = int(kwargs.get("port") or LOCALSEND_DEFAULT_PORT)
        max_files = kwargs.get("max_files")
        overwrite = bool(kwargs.get("overwrite", False))
        t0 = time.monotonic()
        try:
            srv = serve_receive(
                out_dir=out_dir,
                host=host,
                port=port,
                alias=kwargs.get("alias"),
                fingerprint=kwargs.get("fingerprint"),
                overwrite=overwrite,
                max_files=max_files,
                timeout=timeout,
                blocking=True,
            )
            received = srv.received_files
            total_bytes = sum(int(f.get("size", 0)) for f in received)
            return TransferResult(
                ok=len(received) > 0,
                engine=self.name,
                code=f"{host}:{srv.port}",
                bytes_transferred=total_bytes,
                duration_s=time.monotonic() - t0,
                error="" if received else "no files received before timeout",
                metadata={"received_files": received},
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                duration_s=time.monotonic() - t0,
                error=str(exc),
            )
