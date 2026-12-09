"""Optional background transfer daemon, bounded worker pool, IPC, and notifications."""

from __future__ import annotations

import hmac
import http.server
import json
import os
import secrets
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .utils import IS_TERMUX, WINDOWS


def data_dir() -> Path:
    """Return the wormcroc data directory (respecting WORMCROC_DATA_DIR)."""
    override = os.environ.get("WORMCROC_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "wormcroc"
    return Path.home() / ".local" / "share" / "wormcroc"


def default_socket_path() -> Path:
    """Return the default Unix domain socket path for local daemon IPC."""
    override = os.environ.get("WORMCROC_SOCK", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    return data_dir() / "wormcroc.sock"


def default_token_path() -> Path:
    """Return the default bearer token file path for daemon authentication."""
    override = os.environ.get("WORMCROC_TOKEN_FILE", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    return data_dir() / "daemon.token"


def default_pid_path() -> Path:
    """Return the default PID file path for the background daemon."""
    return data_dir() / "daemon.pid"


def _chmod_0600(path: Path) -> None:
    if not WINDOWS:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def ensure_auth_token(token_path: Path | str | None = None) -> str:
    """Load or generate a 0600-protected bearer token for local daemon IPC."""
    path = Path(token_path) if token_path else default_token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            _chmod_0600(path)
            return existing
    token = secrets.token_urlsafe(32)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (token + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    _chmod_0600(path)
    return token


def verify_bearer_token(auth_header: str | None, expected_token: str) -> bool:
    """Constant-time verification of a ``Bearer <token>`` header or raw token."""
    if not auth_header or not expected_token:
        return False
    val = auth_header.strip()
    if val.lower().startswith("bearer "):
        candidate = val[7:].strip()
    else:
        candidate = val
    return hmac.compare_digest(candidate, expected_token)


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _escape_powershell(text: str) -> str:
    return text.replace("'", "''")


def notify(title: str, message: str, *, enabled: bool = True) -> bool:
    """Send an optional native desktop/mobile notification.

    Supports macOS (``osascript``), Linux (``notify-send``), Windows (PowerShell),
    and Termux (``termux-notification``). Never raises on failure.
    """
    if not enabled:
        return False
    try:
        if IS_TERMUX and shutil.which("termux-notification"):
            res = subprocess.run(
                ["termux-notification", "--title", title, "--content", message],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return res.returncode == 0
        if sys.platform == "darwin" and shutil.which("osascript"):
            script = (
                f'display notification "{_escape_applescript(message)}" '
                f'with title "{_escape_applescript(title)}"'
            )
            res = subprocess.run(
                ["osascript", "-e", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return res.returncode == 0
        if WINDOWS and shutil.which("powershell"):
            ps_title = _escape_powershell(title)
            ps_msg = _escape_powershell(message)
            ps_script = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
                "ContentType = WindowsRuntime] > $null; "
                "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
                "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
                "$n = $t.GetElementsByTagName('text'); "
                f"$n.Item(0).AppendChild($t.CreateTextNode('{ps_title}')) > $null; "
                f"$n.Item(1).AppendChild($t.CreateTextNode('{ps_msg}')) > $null; "
                "$toast = [Windows.UI.Notifications.ToastNotification]::new($t); "
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('wormcroc').Show($toast)"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return res.returncode == 0
        if shutil.which("notify-send"):
            res = subprocess.run(
                ["notify-send", title, message],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    return False


if hasattr(socketserver, "UnixStreamServer"):
    class _ThreadingUnixStreamServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True
else:
    _ThreadingUnixStreamServer = None  # type: ignore[assignment,misc]


class DaemonService:
    """Background transfer daemon with bounded worker pool and authenticated local IPC."""

    def __init__(
        self,
        *,
        queue: Any = None,
        schedule_manager: Any = None,
        store: Any = None,
        transfer_handler: Callable[[dict[str, Any]], Any] | None = None,
        max_workers: int = 2,
        sock_path: Path | str | None = None,
        token_path: Path | str | None = None,
        pid_path: Path | str | None = None,
        http_host: str = "127.0.0.1",
        http_port: int | None = None,
        enable_unix_socket: bool = True,
        enable_http: bool = True,
        notifications: bool = False,
        poll_interval: float = 0.5,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        if http_host == "0.0.0.0":
            raise ValueError("daemon must not bind to 0.0.0.0; use 127.0.0.1")

        self.queue = queue
        self.schedule_manager = schedule_manager
        self.store = store
        self.transfer_handler = transfer_handler
        self.max_workers = max_workers
        self.sock_path = Path(sock_path) if sock_path else default_socket_path()
        self.token_path = Path(token_path) if token_path else default_token_path()
        self.pid_path = Path(pid_path) if pid_path else default_pid_path()
        self.http_host = http_host
        self.http_port = http_port
        self.enable_unix_socket = enable_unix_socket and hasattr(socket, "AF_UNIX")
        self.enable_http = enable_http
        self.notifications = notifications
        self.poll_interval = poll_interval

        self.token = ensure_auth_token(self.token_path)
        self.started_at: float | None = None
        self.stop_event = threading.Event()
        self._executor: ThreadPoolExecutor | None = None
        self._active_futures: dict[str, Future[Any]] = {}
        self._lock = threading.Lock()
        self._http_server: http.server.ThreadingHTTPServer | None = None
        self._unix_server: Any = None
        self._http_thread: threading.Thread | None = None
        self._unix_thread: threading.Thread | None = None
        self._loop_thread: threading.Thread | None = None

    @property
    def bound_http_port(self) -> int | None:
        if self._http_server is not None:
            return int(self._http_server.server_address[1])
        return self.http_port

    def _list_queue_items(self) -> list[dict[str, Any]]:
        if self.queue is not None and hasattr(self.queue, "list_queue"):
            return list(self.queue.list_queue())
        return []

    def _list_devices(self) -> list[dict[str, Any]]:
        if self.store is None:
            return []
        if hasattr(self.store, "list_trusted_devices"):
            return list(self.store.list_trusted_devices())
        if hasattr(self.store, "list_devices"):
            return list(self.store.list_devices())
        if hasattr(self.store, "query_all"):
            return list(self.store.query_all("SELECT * FROM devices ORDER BY last_seen DESC"))
        return []

    def _list_history(self, limit: int = 50) -> list[dict[str, Any]]:
        if self.store is not None and hasattr(self.store, "search_history"):
            return list(self.store.search_history(limit=limit))
        return []

    def handle_api_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Dispatch an authenticated local API request."""
        clean_path = urlparse(path).path.rstrip("/") or "/"
        m = method.upper()

        if m == "GET" and clean_path == "/v1/health":
            with self._lock:
                active = len([f for f in self._active_futures.values() if not f.done()])
            uptime = round(time.time() - self.started_at, 3) if self.started_at else 0.0
            return 200, {
                "ok": True,
                "status": "running" if not self.stop_event.is_set() else "stopping",
                "pid": os.getpid(),
                "uptime_s": uptime,
                "max_workers": self.max_workers,
                "active_workers": active,
                "http_port": self.bound_http_port,
                "unix_socket": str(self.sock_path) if self._unix_server else None,
            }

        if m == "GET" and clean_path == "/v1/queue":
            return 200, {"queue": self._list_queue_items()}

        if m == "POST" and clean_path == "/v1/queue":
            payload = body or {}
            action = str(payload.get("action", "enqueue")).lower()
            if self.queue is None:
                return 503, {"error": "queue not configured"}
            if action == "enqueue":
                item = self.queue.enqueue(**{k: v for k, v in payload.items() if k != "action"})
                return 201, {"transfer": item}
            tid = payload.get("transfer_id") or payload.get("id")
            if not tid:
                return 400, {"error": "transfer_id is required"}
            if action in ("pause", "resume", "cancel", "retry"):
                fn = getattr(self.queue, action)
                ok = fn(tid)
                return (200 if ok else 404), {"ok": bool(ok), "transfer_id": tid, "action": action}
            if action == "reprioritize":
                prio = payload.get("priority")
                if prio is None:
                    return 400, {"error": "priority is required"}
                ok = self.queue.reprioritize(tid, prio)
                return (200 if ok else 404), {"ok": bool(ok), "transfer_id": tid, "priority": prio}
            return 400, {"error": f"unknown action: {action}"}

        if m == "GET" and clean_path == "/v1/transfers":
            items = self._list_queue_items()
            return 200, {"transfers": items}

        if m == "GET" and clean_path == "/v1/devices":
            return 200, {"devices": self._list_devices()}

        if m == "GET" and clean_path == "/v1/history":
            return 200, {"history": self._list_history()}

        return 404, {"error": f"not found: {m} {clean_path}"}

    def _start_http_server(self) -> None:
        service = self
        port = 0 if self.http_port is None else int(self.http_port)

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, status: int, data: dict[str, Any]) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _dispatch(self, method: str) -> None:
                auth = self.headers.get("Authorization")
                if not verify_bearer_token(auth, service.token):
                    self._send_json(401, {"error": "unauthorized"})
                    return
                body: dict[str, Any] | None = None
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length > 0:
                    raw = self.rfile.read(min(length, 1024 * 1024))
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except ValueError:
                        self._send_json(400, {"error": "invalid json"})
                        return
                status, data = service.handle_api_request(method, self.path, body)
                self._send_json(status, data)

            def do_GET(self) -> None:
                self._dispatch("GET")

            def do_POST(self) -> None:
                self._dispatch("POST")

        self._http_server = http.server.ThreadingHTTPServer((self.http_host, port), Handler)
        self._http_server.daemon_threads = True
        self._http_thread = threading.Thread(
            target=self._http_server.serve_forever,
            name="wormcroc-http-ipc",
            daemon=True,
        )
        self._http_thread.start()

    def _start_unix_server(self) -> None:
        service = self
        self.sock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.sock_path.exists():
            self.sock_path.unlink()

        class UnixHandler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                line = self.rfile.readline(1024 * 1024)
                if not line:
                    return
                try:
                    req = json.loads(line.decode("utf-8"))
                except ValueError:
                    resp = {"status": 400, "data": {"error": "invalid json"}}
                    self.wfile.write((json.dumps(resp) + "\n").encode("utf-8"))
                    return
                auth = req.get("authorization") or req.get("token")
                if not verify_bearer_token(auth, service.token):
                    resp = {"status": 401, "data": {"error": "unauthorized"}}
                    self.wfile.write((json.dumps(resp) + "\n").encode("utf-8"))
                    return
                method = str(req.get("method", "GET"))
                path = str(req.get("path", "/v1/health"))
                body = req.get("body")
                status, data = service.handle_api_request(method, path, body)
                resp = {"status": status, "data": data}
                self.wfile.write((json.dumps(resp) + "\n").encode("utf-8"))

        self._unix_server = _ThreadingUnixStreamServer(str(self.sock_path), UnixHandler)
        _chmod_0600(self.sock_path)
        self._unix_thread = threading.Thread(
            target=self._unix_server.serve_forever,
            name="wormcroc-unix-ipc",
            daemon=True,
        )
        self._unix_thread.start()

    def start_servers(self) -> None:
        """Start configured local IPC servers and worker pool."""
        self.started_at = time.time()
        self.stop_event.clear()
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="wormcroc-worker")
        if self.enable_unix_socket:
            self._start_unix_server()
        if self.enable_http:
            self._start_http_server()

    def _run_transfer(self, transfer: dict[str, Any]) -> None:
        tid = str(transfer.get("id") or transfer.get("transfer_id") or "")
        try:
            if self.queue is not None and hasattr(self.queue, "mark_active"):
                self.queue.mark_active(tid)
            if self.transfer_handler is not None:
                self.transfer_handler(transfer)
            if self.queue is not None and hasattr(self.queue, "mark_completed"):
                self.queue.mark_completed(tid)
            if self.notifications:
                name = transfer.get("file_name") or transfer.get("source_path") or tid
                notify("wormcroc transfer complete", str(name), enabled=True)
        except Exception as exc:
            if self.queue is not None and hasattr(self.queue, "mark_failed"):
                self.queue.mark_failed(tid, error=str(exc))
            if self.notifications:
                notify("wormcroc transfer failed", f"{tid}: {exc}", enabled=True)
        finally:
            with self._lock:
                self._active_futures.pop(tid, None)

    def step(self) -> int:
        """Run one scheduler/queue dispatch tick. Returns count of newly submitted transfers."""
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="wormcroc-worker")

        if self.schedule_manager is not None and hasattr(self.schedule_manager, "evaluate_due"):
            due = self.schedule_manager.evaluate_due()
            if self.queue is not None:
                for sched in due:
                    self.queue.enqueue(
                        source_path=sched.get("source_path", ""),
                        recipient=sched.get("recipient"),
                        engine=sched.get("engine"),
                        priority=sched.get("priority", 2),
                    )

        submitted = 0
        if self.queue is None:
            return 0

        with self._lock:
            done_ids = [k for k, f in self._active_futures.items() if f.done()]
            for k in done_ids:
                self._active_futures.pop(k, None)
            available_slots = self.max_workers - len(self._active_futures)

        while available_slots > 0:
            nxt = self.queue.next_pending()
            if not nxt:
                break
            tid = str(nxt.get("id") or nxt.get("transfer_id") or "")
            with self._lock:
                if tid in self._active_futures:
                    break
                fut = self._executor.submit(self._run_transfer, nxt)
                self._active_futures[tid] = fut
                available_slots = self.max_workers - len(self._active_futures)
                submitted += 1
        return submitted

    def run_loop(self, *, max_iterations: int | None = None) -> None:
        """Run the daemon dispatch loop until stop_event is set or max_iterations reached."""
        if self._http_server is None and self._unix_server is None:
            self.start_servers()
        iterations = 0
        while not self.stop_event.is_set():
            self.step()
            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                break
            self.stop_event.wait(self.poll_interval)

    def start_background(self) -> dict[str, Any]:
        """Start servers and the dispatch loop in a background thread."""
        self.start_servers()
        self.pid_path.parent.mkdir(parents=True, exist_ok=True)
        self.pid_path.write_text(f"{os.getpid()}\n", encoding="utf-8")
        self._loop_thread = threading.Thread(
            target=self.run_loop,
            name="wormcroc-daemon-loop",
            daemon=True,
        )
        self._loop_thread.start()
        return {
            "running": True,
            "pid": os.getpid(),
            "http_host": self.http_host,
            "http_port": self.bound_http_port,
            "unix_socket": str(self.sock_path) if self._unix_server else None,
            "token_path": str(self.token_path),
            "max_workers": self.max_workers,
        }

    def stop(self) -> None:
        """Stop the daemon loop, IPC servers, and bounded worker pool."""
        self.stop_event.set()
        if self._http_server is not None:
            self._http_server.shutdown()
            self._http_server.server_close()
            self._http_server = None
        if self._unix_server is not None:
            self._unix_server.shutdown()
            self._unix_server.server_close()
            self._unix_server = None
        if self.sock_path.exists():
            try:
                self.sock_path.unlink()
            except OSError:
                pass
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        if self.pid_path.exists():
            try:
                self.pid_path.unlink()
            except OSError:
                pass


_ACTIVE_DAEMON: DaemonService | None = None
_ACTIVE_LOCK = threading.Lock()


def run_daemon_loop(
    queue: Any = None,
    *,
    schedule_manager: Any = None,
    store: Any = None,
    transfer_handler: Callable[[dict[str, Any]], Any] | None = None,
    max_workers: int = 2,
    poll_interval: float = 0.5,
    max_iterations: int | None = None,
    stop_event: threading.Event | None = None,
    enable_unix_socket: bool = False,
    enable_http: bool = False,
) -> DaemonService:
    """Run the daemon transfer loop (foreground or bounded iterations for tests)."""
    svc = DaemonService(
        queue=queue,
        schedule_manager=schedule_manager,
        store=store,
        transfer_handler=transfer_handler,
        max_workers=max_workers,
        poll_interval=poll_interval,
        enable_unix_socket=enable_unix_socket,
        enable_http=enable_http,
    )
    if stop_event is not None:
        svc.stop_event = stop_event
    try:
        svc.run_loop(max_iterations=max_iterations)
    finally:
        svc.stop()
    return svc


def start_daemon(
    *,
    queue: Any = None,
    schedule_manager: Any = None,
    store: Any = None,
    transfer_handler: Callable[[dict[str, Any]], Any] | None = None,
    max_workers: int = 2,
    sock_path: Path | str | None = None,
    token_path: Path | str | None = None,
    pid_path: Path | str | None = None,
    http_host: str = "127.0.0.1",
    http_port: int | None = None,
    enable_unix_socket: bool = True,
    enable_http: bool = True,
    notifications: bool = False,
) -> dict[str, Any]:
    """Start the background transfer daemon service in-process."""
    global _ACTIVE_DAEMON
    with _ACTIVE_LOCK:
        if _ACTIVE_DAEMON is not None and not _ACTIVE_DAEMON.stop_event.is_set():
            return daemon_status(pid_path=pid_path, sock_path=sock_path, token_path=token_path)
        svc = DaemonService(
            queue=queue,
            schedule_manager=schedule_manager,
            store=store,
            transfer_handler=transfer_handler,
            max_workers=max_workers,
            sock_path=sock_path,
            token_path=token_path,
            pid_path=pid_path,
            http_host=http_host,
            http_port=http_port,
            enable_unix_socket=enable_unix_socket,
            enable_http=enable_http,
            notifications=notifications,
        )
        info = svc.start_background()
        _ACTIVE_DAEMON = svc
        return info


def stop_daemon(
    *,
    pid_path: Path | str | None = None,
    sock_path: Path | str | None = None,
) -> dict[str, Any]:
    """Stop the running transfer daemon (in-process or via PID file)."""
    global _ACTIVE_DAEMON
    with _ACTIVE_LOCK:
        if _ACTIVE_DAEMON is not None:
            _ACTIVE_DAEMON.stop()
            _ACTIVE_DAEMON = None
            return {"stopped": True, "mode": "in_process"}

    p_path = Path(pid_path) if pid_path else default_pid_path()
    s_path = Path(sock_path) if sock_path else default_socket_path()
    stopped = False
    if p_path.is_file():
        try:
            pid = int(p_path.read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGTERM)
            stopped = True
        except (OSError, ValueError):
            pass
        try:
            p_path.unlink()
        except OSError:
            pass
    if s_path.exists():
        try:
            s_path.unlink()
        except OSError:
            pass
    return {"stopped": stopped, "mode": "pid_file"}


def daemon_status(
    *,
    pid_path: Path | str | None = None,
    sock_path: Path | str | None = None,
    token_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return the current status of the transfer daemon."""
    with _ACTIVE_LOCK:
        if _ACTIVE_DAEMON is not None and not _ACTIVE_DAEMON.stop_event.is_set():
            _, health = _ACTIVE_DAEMON.handle_api_request("GET", "/v1/health")
            return {"running": True, **health}

    p_path = Path(pid_path) if pid_path else default_pid_path()
    s_path = Path(sock_path) if sock_path else default_socket_path()
    t_path = Path(token_path) if token_path else default_token_path()

    pid: int | None = None
    alive = False
    if p_path.is_file():
        try:
            pid = int(p_path.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
            alive = True
        except (OSError, ValueError):
            alive = False

    if s_path.exists() and t_path.is_file() and hasattr(socket, "AF_UNIX"):
        try:
            token = t_path.read_text(encoding="utf-8").strip()
            resp = ipc_request("/v1/health", sock_path=s_path, token=token)
            if resp.get("status") == 200:
                return {"running": True, **resp.get("data", {})}
        except OSError:
            pass

    return {
        "running": alive,
        "pid": pid,
        "unix_socket": str(s_path) if s_path.exists() else None,
    }


def ipc_request(
    path: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    sock_path: Path | str | None = None,
    token: str | None = None,
    token_path: Path | str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Send an authenticated JSON request over the local Unix domain socket."""
    s_path = Path(sock_path) if sock_path else default_socket_path()
    tok = token or ensure_auth_token(token_path)
    payload = {
        "authorization": f"Bearer {tok}",
        "method": method.upper(),
        "path": path,
        "body": body,
    }
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(s_path))
        client.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            data = client.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
    raw = b"".join(chunks).decode("utf-8").strip()
    return json.loads(raw)
