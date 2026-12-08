"""Optional FilePizza v2 browser WebRTC gateway adapter for WORMCROC 3.0."""

from __future__ import annotations

import os
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from ..utils import have
from .base import Capability, EngineAdapter, SecurityContract, TransferResult

DEFAULT_FILEPIZZA_URL = "http://127.0.0.1:3000"


class FilePizzaAdapter(EngineAdapter):
    """Optional browser-based WebRTC gateway adapter (``kind='gateway'``)."""

    name = "filepizza"
    display_name = "FilePizza v2 (WebRTC Gateway)"
    kind = "gateway"
    license_name = "BSD-3-Clause"

    def capabilities(self) -> set[Capability]:
        return {
            Capability.DIRECT_P2P,
            Capability.BROWSER_RECEIVE,
            Capability.QR_HANDOFF,
            Capability.MULTI_RECIPIENT,
            Capability.CHUNKING,
        }

    def security_contract(self) -> SecurityContract:
        return SecurityContract(
            encryption="WebRTC DTLS-SRTP",
            peer_auth="Ephemeral room URL and optional room password",
            integrity="SCTP/DTLS transport integrity",
            relay_visibility=(
                "Signaling server observes SDP/ICE metadata; TURN relay observes "
                "DTLS-encrypted traffic if direct ICE fails"
            ),
            credential_model="Ephemeral browser room link",
            limitations=[
                "Requires browser session and WebRTC signaling server",
                "Sender browser tab must remain open while recipients download",
            ],
        )

    def gateway_url(self, url: str | None = None) -> str:
        raw = url or os.environ.get("WORMCROC_FILEPIZZA_URL") or DEFAULT_FILEPIZZA_URL
        return raw.rstrip("/")

    def _default_compose_file(self) -> Path:
        return Path(__file__).resolve().parents[2] / "deploy" / "filepizza" / "docker-compose.yml"

    def is_available(self) -> bool:
        probe = self.probe_health()
        return bool(probe.get("gateway_reachable") or probe.get("docker_available"))

    def version(self) -> str | None:
        return "filepizza-v2-gateway" if self.is_available() else None

    def probe_health(self, url: str | None = None) -> dict[str, Any]:
        target = self.gateway_url(url)
        reachable = False
        status_code = 0
        err = ""
        try:
            req = urllib.request.Request(target, method="GET")
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                status_code = int(getattr(resp, "status", 200))
                reachable = 200 <= status_code < 400
        except Exception as exc:
            err = str(exc)

        docker_ok = have("docker")
        compose_path = self._default_compose_file()
        return {
            "ok": reachable or docker_ok,
            "engine": self.name,
            "kind": self.kind,
            "url": target,
            "gateway_reachable": reachable,
            "status_code": status_code,
            "docker_available": docker_ok,
            "compose_file": str(compose_path),
            "compose_exists": compose_path.is_file(),
            "error": err,
        }

    def compose_up(self, compose_file: str | Path | None = None, detach: bool = True) -> dict[str, Any]:
        """Start the optional FilePizza Docker Compose stack."""
        if not have("docker"):
            return {"ok": False, "error": "docker is not installed"}
        cf = Path(compose_file) if compose_file else self._default_compose_file()
        if not cf.is_file():
            return {"ok": False, "error": f"compose file not found: {cf}"}
        cmd = ["docker", "compose", "-f", str(cf), "up"]
        if detach:
            cmd.append("-d")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }

    def compose_down(self, compose_file: str | Path | None = None) -> dict[str, Any]:
        """Stop the optional FilePizza Docker Compose stack."""
        if not have("docker"):
            return {"ok": False, "error": "docker is not installed"}
        cf = Path(compose_file) if compose_file else self._default_compose_file()
        if not cf.is_file():
            return {"ok": False, "error": f"compose file not found: {cf}"}
        proc = subprocess.run(
            ["docker", "compose", "-f", str(cf), "down"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }

    def compose_status(self, compose_file: str | Path | None = None) -> dict[str, Any]:
        """Return ``docker compose ps`` status for the FilePizza stack."""
        if not have("docker"):
            return {"ok": False, "error": "docker is not installed"}
        cf = Path(compose_file) if compose_file else self._default_compose_file()
        if not cf.is_file():
            return {"ok": False, "error": f"compose file not found: {cf}"}
        proc = subprocess.run(
            ["docker", "compose", "-f", str(cf), "ps"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }

    def send(
        self,
        paths: list[str | Path] | str | Path,
        *,
        code: str | None = None,
        text: str | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        url = self.gateway_url(kwargs.get("url"))
        health = self.probe_health(url)
        if not health.get("gateway_reachable"):
            return TransferResult(
                ok=False,
                engine=self.name,
                error=f"FilePizza gateway is not reachable at {url}; start it with compose_up() or open a browser",
                metadata=health,
            )
        return TransferResult(
            ok=True,
            engine=self.name,
            code=url,
            metadata={"gateway_url": url, "browser_required": True},
        )

    def receive(
        self,
        code: str = "",
        *,
        out_dir: str | Path = ".",
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        target = code or self.gateway_url(kwargs.get("url"))
        return TransferResult(
            ok=True,
            engine=self.name,
            code=target,
            metadata={"gateway_url": target, "browser_required": True, "out_dir": str(out_dir)},
        )
