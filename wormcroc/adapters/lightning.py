"""Lightning P2P (Kerim-Sabic/lightning-p2p, Apache-2.0) adapter for WORMCROC 3.0."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any

from ..utils import have
from .base import Capability, EngineAdapter, SecurityContract, TransferResult


def _normalize_paths(paths: list[str | Path] | str | Path) -> list[Path]:
    if isinstance(paths, (str, Path)):
        return [Path(paths)]
    return [Path(p) for p in paths]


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


class LightningAdapter(EngineAdapter):
    """Subprocess adapter for ``Kerim-Sabic/lightning-p2p`` (Rust/iroh QUIC + BLAKE3)."""

    name = "lightning"
    display_name = "Lightning P2P (iroh)"
    kind = "transfer"
    license_name = "Apache-2.0"

    def _binary(self) -> str | None:
        for candidate in ("lightning-p2p", "lightning"):
            if have(candidate):
                return candidate
        return None

    def capabilities(self) -> set[Capability]:
        return {
            Capability.DIRECT_P2P,
            Capability.RELAY_FALLBACK,
            Capability.LAN,
            Capability.QUIC,
            Capability.CHUNKING,
            Capability.PARALLELISM,
            Capability.INTEGRITY,
        }

    def security_contract(self) -> SecurityContract:
        return SecurityContract(
            encryption="TLS 1.3 over QUIC (iroh transport)",
            peer_auth="Ed25519 NodeId + iroh ticket verification",
            integrity="BLAKE3 verified streaming (iroh-blobs / bao)",
            relay_visibility=(
                "iroh DERP/relay servers observe encrypted QUIC packets only when "
                "direct hole-punching falls back to relay"
            ),
            credential_model="Ephemeral iroh blob ticket / session code",
            limitations=[
                "Requires external lightning-p2p binary",
                "Relay fallback depends on reachable iroh relay nodes",
            ],
        )

    def is_available(self) -> bool:
        return self._binary() is not None

    def version(self) -> str | None:
        binary = self._binary()
        if not binary:
            return None
        try:
            proc = subprocess.run(
                [binary, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            lines = (proc.stdout or proc.stderr or "").strip().splitlines()
            return lines[0].strip() if lines else "installed"
        except Exception:
            return "installed"

    def probe_health(self) -> dict[str, Any]:
        binary = self._binary()
        return {
            "ok": binary is not None,
            "engine": self.name,
            "binary": binary,
            "version": self.version() if binary else None,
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
        binary = self._binary()
        if not binary:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="lightning-p2p binary is not installed",
            )
        if text is not None:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="lightning-p2p does not support raw text mode; pass a file path",
            )

        path_list = _normalize_paths(paths) if paths else []
        if not path_list:
            return TransferResult(ok=False, engine=self.name, error="no paths provided to send")
        for p in path_list:
            if not p.exists():
                return TransferResult(ok=False, engine=self.name, error=f"path not found: {p}")

        cmd = [binary, "send", *(str(p) for p in path_list)]
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=bool(kwargs.get("capture_output", False)),
                text=True,
                timeout=timeout,
            )
            dt = time.monotonic() - t0
            ok = proc.returncode == 0
            err = "" if ok else (proc.stderr or proc.stdout or f"{binary} exited with {proc.returncode}").strip()
            return TransferResult(
                ok=ok,
                engine=self.name,
                code=code or "",
                bytes_transferred=_path_size(path_list) if ok else 0,
                duration_s=dt,
                error=err,
                metadata={"returncode": proc.returncode, "binary": binary},
            )
        except subprocess.TimeoutExpired:
            return TransferResult(
                ok=False,
                engine=self.name,
                duration_s=time.monotonic() - t0,
                error="lightning-p2p send timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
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
        binary = self._binary()
        if not binary:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="lightning-p2p binary is not installed",
            )
        if not code:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="ticket/code is required for lightning-p2p receive",
            )

        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        cmd = [binary, "receive", code, "--out", str(out_path)]
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=bool(kwargs.get("capture_output", False)),
                text=True,
                timeout=timeout,
            )
            dt = time.monotonic() - t0
            ok = proc.returncode == 0
            err = "" if ok else (proc.stderr or proc.stdout or f"{binary} exited with {proc.returncode}").strip()
            return TransferResult(
                ok=ok,
                engine=self.name,
                code=code,
                duration_s=dt,
                error=err,
                metadata={"returncode": proc.returncode, "out_dir": str(out_path), "binary": binary},
            )
        except subprocess.TimeoutExpired:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code,
                duration_s=time.monotonic() - t0,
                error="lightning-p2p receive timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code,
                duration_s=time.monotonic() - t0,
                error=str(exc),
            )
