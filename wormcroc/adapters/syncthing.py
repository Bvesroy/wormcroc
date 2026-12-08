"""Syncthing persistent synchronization service adapter for WORMCROC 3.0."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ..utils import have
from .base import Capability, EngineAdapter, SecurityContract, TransferResult

DEFAULT_SYNCTHING_URL = "http://127.0.0.1:8384"


class SyncthingAdapter(EngineAdapter):
    """Persistent synchronization service adapter (``kind='sync'``).

    Never advertised as a one-shot transfer engine.
    """

    name = "syncthing"
    display_name = "Syncthing (Sync Service)"
    kind = "sync"
    license_name = "MPL-2.0"

    def capabilities(self) -> set[Capability]:
        return {
            Capability.DIRECT_P2P,
            Capability.RELAY_FALLBACK,
            Capability.LAN,
            Capability.QUIC,
            Capability.RESUME,
            Capability.CHUNKING,
            Capability.PARALLELISM,
            Capability.OFFLINE,
            Capability.INTEGRITY,
        }

    def security_contract(self) -> SecurityContract:
        return SecurityContract(
            encryption="TLS 1.3 (Block Exchange Protocol)",
            peer_auth="Mutual TLS with explicit Device ID pairing",
            integrity="SHA-256 per-block verification",
            relay_visibility="Syncthing relays observe TLS-encrypted BEP frames only",
            credential_model="Long-lived mutual Device ID trust + local REST API key",
            limitations=[
                "Persistent continuous folder sync daemon, not a one-shot transfer engine",
                "Local REST API requires X-API-Key when authentication is enabled",
            ],
        )

    def is_available(self) -> bool:
        return have("syncthing")

    def version(self) -> str | None:
        if not self.is_available():
            return None
        try:
            proc = subprocess.run(
                ["syncthing", "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            lines = (proc.stdout or proc.stderr or "").strip().splitlines()
            return lines[0].strip() if lines else "installed"
        except Exception:
            return "installed"

    def _api_base(self, api_url: str | None = None) -> str:
        raw = api_url or os.environ.get("WORMCROC_SYNCTHING_URL") or DEFAULT_SYNCTHING_URL
        return raw.rstrip("/")

    def _api_key(self, api_key: str | None = None) -> str:
        return api_key if api_key is not None else os.environ.get("WORMCROC_SYNCTHING_API_KEY", "")

    def _request(
        self,
        method: str,
        path: str,
        *,
        api_url: str | None = None,
        api_key: str | None = None,
        payload: dict[str, Any] | None = None,
        timeout: float = 5.0,
    ) -> Any:
        url = self._api_base(api_url) + path
        headers: dict[str, str] = {}
        key = self._api_key(api_key)
        if key:
            headers["X-API-Key"] = key
        data: bytes | None = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))

    def probe_health(self, api_url: str | None = None, api_key: str | None = None) -> dict[str, Any]:
        avail = self.is_available()
        daemon_running = False
        err = ""
        try:
            ping = self._request("GET", "/rest/system/ping", api_url=api_url, api_key=api_key, timeout=2.0)
            daemon_running = isinstance(ping, dict) and ping.get("ping") == "pong"
        except Exception as exc:
            err = str(exc)
        return {
            "ok": avail or daemon_running,
            "engine": self.name,
            "kind": self.kind,
            "version": self.version() if avail else None,
            "api_url": self._api_base(api_url),
            "daemon_running": daemon_running,
            "error": err,
        }

    def status(self, *, api_url: str | None = None, api_key: str | None = None) -> dict[str, Any]:
        """Return Syncthing system status from ``/rest/system/status``."""
        res = self._request("GET", "/rest/system/status", api_url=api_url, api_key=api_key)
        return res if isinstance(res, dict) else {"raw": res}

    def folders(self, *, api_url: str | None = None, api_key: str | None = None) -> list[dict[str, Any]]:
        """Return configured Syncthing folders from ``/rest/config/folders``."""
        res = self._request("GET", "/rest/config/folders", api_url=api_url, api_key=api_key)
        return res if isinstance(res, list) else []

    def _set_folder_paused(
        self,
        folder_id: str,
        paused: bool,
        *,
        api_url: str | None = None,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        if not folder_id:
            raise ValueError("folder_id is required")
        path = f"/rest/config/folders/{urllib.request.quote(folder_id, safe='')}"
        res = self._request(
            "PATCH",
            path,
            api_url=api_url,
            api_key=api_key,
            payload={"paused": paused},
        )
        return {"folder_id": folder_id, "paused": paused, "response": res}

    def pause_folder(
        self,
        folder_id: str,
        *,
        api_url: str | None = None,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        """Pause synchronization for *folder_id*."""
        return self._set_folder_paused(folder_id, True, api_url=api_url, api_key=api_key)

    def resume_folder(
        self,
        folder_id: str,
        *,
        api_url: str | None = None,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        """Resume synchronization for *folder_id*."""
        return self._set_folder_paused(folder_id, False, api_url=api_url, api_key=api_key)

    def send(
        self,
        paths: list[str | Path] | str | Path,
        *,
        code: str | None = None,
        text: str | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        return TransferResult(
            ok=False,
            engine=self.name,
            error=(
                "Syncthing is a persistent sync service (kind='sync'), not a one-shot transfer engine; "
                "use status/folders/pause_folder/resume_folder."
            ),
        )

    def receive(
        self,
        code: str = "",
        *,
        out_dir: str | Path = ".",
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        return TransferResult(
            ok=False,
            engine=self.name,
            error=(
                "Syncthing is a persistent sync service (kind='sync'), not a one-shot transfer engine; "
                "use status/folders/pause_folder/resume_folder."
            ),
        )
