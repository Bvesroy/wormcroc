"""Croc transfer adapter for WORMCROC 3.0."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from ..engines import gen_code, validate_custom_code
from ..utils import have
from .base import Capability, EngineAdapter, SecurityContract, TransferResult


def _path_size(paths: list[Path]) -> int:
    total = 0
    for p in paths:
        if p.is_file():
            total += p.stat().st_size
        elif p.is_dir():
            for child in p.rglob("*"):
                if child.is_file():
                    total += child.stat().st_size
    return total


def _normalize_paths(paths: list[str | Path] | str | Path) -> list[Path]:
    if isinstance(paths, (str, Path)):
        return [Path(paths)]
    return [Path(p) for p in paths]


class CrocAdapter(EngineAdapter):
    """Subprocess adapter wrapping the ``croc`` CLI."""

    name = "croc"
    display_name = "croc"
    kind = "transfer"
    license_name = "MIT"

    def capabilities(self) -> set[Capability]:
        return {
            Capability.DIRECT_P2P,
            Capability.RELAY_FALLBACK,
            Capability.LAN,
            Capability.RESUME,
            Capability.CHUNKING,
            Capability.PARALLELISM,
            Capability.QR_HANDOFF,
            Capability.OFFLINE,
            Capability.INTEGRITY,
        }

    def security_contract(self) -> SecurityContract:
        return SecurityContract(
            encryption="PAKE-derived AEAD (P-384 / ML-KEM-1024 or SPAKE2)",
            peer_auth="Password-authenticated key exchange (PAKE) with optional SAS confirmation",
            integrity="Per-chunk and file integrity verification (xxhash / imohash / highway)",
            relay_visibility=(
                "Relay observes encrypted ciphertext and room/code hash only; "
                "peer IP addresses are visible to the relay when P2P fails"
            ),
            credential_model="Ephemeral transfer code (passed via CROC_SECRET env on >=11.7.0)",
            limitations=[
                "Default public relay (croc.schollz.com:9009) sees peer IPs unless self-hosted or --local",
                "Security strength depends on transfer code entropy",
            ],
        )

    def is_available(self) -> bool:
        return have("croc")

    def version(self) -> str | None:
        if not self.is_available():
            return None
        try:
            proc = subprocess.run(
                ["croc", "--version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            lines = (proc.stdout or proc.stderr or "").strip().splitlines()
            return lines[0].strip() if lines else "installed"
        except Exception:
            return "installed"

    def version_tuple(self) -> tuple[int, int, int] | None:
        """Parse installed croc semantic version as ``(major, minor, patch)``."""
        v = self.version() or ""
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", v)
        return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None

    def uses_env_secret(self) -> bool:
        """Return True if croc expects ``CROC_SECRET`` in env (>= 11.7.0)."""
        vt = self.version_tuple()
        return True if vt is None else vt >= (11, 7, 0)

    def probe_health(self, relay: str = "croc.schollz.com:9009") -> dict[str, Any]:
        avail = self.is_available()
        ver = self.version() if avail else None
        relay_ok = False
        relay_err = ""
        if avail and relay:
            host, _, port_str = relay.rpartition(":")
            host = host or relay
            port = int(port_str) if port_str.isdigit() else 9009
            try:
                with socket.create_connection((host, port), timeout=2.0):
                    relay_ok = True
            except OSError as exc:
                relay_err = str(exc)
        return {
            "ok": avail,
            "engine": self.name,
            "version": ver,
            "uses_env_secret": self.uses_env_secret() if avail else None,
            "relay": relay,
            "relay_reachable": relay_ok,
            "relay_error": relay_err,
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
        if not self.is_available():
            return TransferResult(
                ok=False,
                engine=self.name,
                error="croc binary is not installed",
            )

        path_list = _normalize_paths(paths) if paths else []
        if not text and not path_list:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="no paths or text provided to send",
            )
        for p in path_list:
            if not p.exists():
                return TransferResult(
                    ok=False,
                    engine=self.name,
                    error=f"path not found: {p}",
                )

        try:
            use_code = validate_custom_code("croc", code) if code else gen_code("croc")
        except ValueError as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                error=str(exc),
            )

        cmd: list[str] = ["croc", "--yes", "--no-update-check"]
        if kwargs.get("offline"):
            cmd.append("--local")
        relay = kwargs.get("relay")
        if relay:
            cmd.extend(["--relay", str(relay)])
        cmd.append("send")
        env = os.environ.copy()
        if self.uses_env_secret():
            env["CROC_SECRET"] = use_code
        else:
            cmd.extend(["--code", use_code])
        if kwargs.get("zip_folder"):
            cmd.append("--zip")
        if text is not None:
            cmd.extend(["--text", text])
        else:
            cmd.extend(str(p) for p in path_list)

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                env=env,
                capture_output=bool(kwargs.get("capture_output", False)),
                text=True,
                timeout=timeout,
            )
            dt = time.monotonic() - t0
            ok = proc.returncode == 0
            err = "" if ok else (proc.stderr or proc.stdout or f"croc exited with {proc.returncode}").strip()
            total_bytes = len(text.encode("utf-8")) if text is not None else _path_size(path_list)
            return TransferResult(
                ok=ok,
                engine=self.name,
                code=use_code,
                bytes_transferred=total_bytes if ok else 0,
                duration_s=dt,
                error=err,
                metadata={"returncode": proc.returncode, "offline": bool(kwargs.get("offline"))},
            )
        except subprocess.TimeoutExpired:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=use_code,
                duration_s=time.monotonic() - t0,
                error="croc send timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=use_code,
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
        if not self.is_available():
            return TransferResult(
                ok=False,
                engine=self.name,
                error="croc binary is not installed",
            )
        if not code:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="transfer code is required for croc receive",
            )

        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)

        cmd: list[str] = ["croc", "--yes", "--no-update-check", "--out", str(out_path)]
        if kwargs.get("overwrite"):
            cmd.append("--overwrite")
        elif kwargs.get("rename"):
            cmd.append("--rename")
        if kwargs.get("offline"):
            cmd.append("--local")
        relay = kwargs.get("relay")
        if relay:
            cmd.extend(["--relay", str(relay)])

        env = os.environ.copy()
        if self.uses_env_secret():
            env["CROC_SECRET"] = code
        else:
            cmd.append(code)

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                env=env,
                capture_output=bool(kwargs.get("capture_output", False)),
                text=True,
                timeout=timeout,
            )
            dt = time.monotonic() - t0
            ok = proc.returncode == 0
            err = "" if ok else (proc.stderr or proc.stdout or f"croc exited with {proc.returncode}").strip()
            return TransferResult(
                ok=ok,
                engine=self.name,
                code=code,
                duration_s=dt,
                error=err,
                metadata={"returncode": proc.returncode, "out_dir": str(out_path), "used_env_secret": self.uses_env_secret()},
            )
        except subprocess.TimeoutExpired:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code,
                duration_s=time.monotonic() - t0,
                error="croc receive timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code,
                duration_s=time.monotonic() - t0,
                error=str(exc),
            )
