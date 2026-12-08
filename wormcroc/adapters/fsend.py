"""fsend (polius/fsend, MIT) QUIC/P2P transfer adapter for WORMCROC 3.0."""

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


class FsendAdapter(EngineAdapter):
    """Subprocess adapter for ``polius/fsend`` (QUIC/P2P successor to archived ``quic-send``)."""

    name = "fsend"
    display_name = "fsend (QUIC)"
    kind = "transfer"
    license_name = "MIT"

    def capabilities(self) -> set[Capability]:
        return {
            Capability.DIRECT_P2P,
            Capability.LAN,
            Capability.QUIC,
            Capability.PARALLELISM,
            Capability.OFFLINE,
            Capability.INTEGRITY,
        }

    def security_contract(self) -> SecurityContract:
        return SecurityContract(
            encryption="TLS 1.3 over QUIC",
            peer_auth="Session code / ephemeral QUIC peer verification",
            integrity="QUIC stream framing + file checksum verification",
            relay_visibility="None (direct QUIC P2P without third-party relay by default)",
            credential_model="Ephemeral session code",
            limitations=[
                "Requires direct UDP/QUIC reachability (or port forwarding) across NATs",
                "Replaces archived maxomatic458/quic-send (which should not be used)",
            ],
        )

    def has_archived_quic_send(self) -> bool:
        """Return True if the archived ``quic-send`` binary is present on PATH."""
        return have("quic-send")

    def is_available(self) -> bool:
        return have("fsend")

    def version(self) -> str | None:
        if not self.is_available():
            return None
        for flag in ("--version", "-V"):
            try:
                proc = subprocess.run(
                    ["fsend", flag],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                txt = (proc.stdout or proc.stderr or "").strip().splitlines()
                if txt and proc.returncode == 0:
                    return txt[0].strip()
            except Exception:
                pass
        return "installed"

    def probe_health(self) -> dict[str, Any]:
        avail = self.is_available()
        archived_found = self.has_archived_quic_send()
        warnings: list[str] = []
        if archived_found:
            warnings.append(
                "Archived 'quic-send' (maxomatic458/quic-send) detected on PATH; "
                "migrate to 'polius/fsend' (MIT)."
            )
        return {
            "ok": avail,
            "engine": self.name,
            "version": self.version() if avail else None,
            "archived_quic_send_detected": archived_found,
            "warnings": warnings,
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
            msg = "fsend binary is not installed (install polius/fsend)"
            if self.has_archived_quic_send():
                msg += "; archived 'quic-send' was found and is deprecated"
            return TransferResult(ok=False, engine=self.name, error=msg)

        if text is not None:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="fsend does not support raw text mode; pass a file path",
            )

        path_list = _normalize_paths(paths) if paths else []
        if not path_list:
            return TransferResult(ok=False, engine=self.name, error="no paths provided to send")
        for p in path_list:
            if not p.exists():
                return TransferResult(ok=False, engine=self.name, error=f"path not found: {p}")

        cmd = ["fsend", "send"]
        if code:
            cmd.extend(["--code", code])
        cmd.extend(str(p) for p in path_list)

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
            err = "" if ok else (proc.stderr or proc.stdout or f"fsend exited with {proc.returncode}").strip()
            return TransferResult(
                ok=ok,
                engine=self.name,
                code=code or "",
                bytes_transferred=_path_size(path_list) if ok else 0,
                duration_s=dt,
                error=err,
                metadata={"returncode": proc.returncode},
            )
        except subprocess.TimeoutExpired:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code or "",
                duration_s=time.monotonic() - t0,
                error="fsend send timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code or "",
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
            msg = "fsend binary is not installed (install polius/fsend)"
            if self.has_archived_quic_send():
                msg += "; archived 'quic-send' was found and is deprecated"
            return TransferResult(ok=False, engine=self.name, error=msg)
        if not code:
            return TransferResult(ok=False, engine=self.name, error="transfer code is required for fsend receive")

        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        cmd = ["fsend", "receive", "--out", str(out_path), code]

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
            err = "" if ok else (proc.stderr or proc.stdout or f"fsend exited with {proc.returncode}").strip()
            return TransferResult(
                ok=ok,
                engine=self.name,
                code=code,
                duration_s=dt,
                error=err,
                metadata={"returncode": proc.returncode, "out_dir": str(out_path)},
            )
        except subprocess.TimeoutExpired:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code,
                duration_s=time.monotonic() - t0,
                error="fsend receive timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code,
                duration_s=time.monotonic() - t0,
                error=str(exc),
            )
