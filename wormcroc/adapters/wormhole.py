"""Magic-Wormhole transfer adapter for WORMCROC 3.0."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

from ..engines import gen_code, make_zip, validate_custom_code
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


class WormholeAdapter(EngineAdapter):
    """Subprocess adapter wrapping ``wormhole`` (magic-wormhole)."""

    name = "wormhole"
    display_name = "Magic Wormhole"
    kind = "transfer"
    license_name = "MIT"

    def capabilities(self) -> set[Capability]:
        return {
            Capability.DIRECT_P2P,
            Capability.RELAY_FALLBACK,
            Capability.LAN,
            Capability.QR_HANDOFF,
            Capability.INTEGRITY,
        }

    def security_contract(self) -> SecurityContract:
        return SecurityContract(
            encryption="SPAKE2 PAKE + NaCl SecretBox (XSalsa20-Poly1305)",
            peer_auth="Single-use SPAKE2 key exchange over mailbox server; optional SAS (--verify)",
            integrity="Poly1305 AEAD MAC + SHA-256 transit verification",
            relay_visibility=(
                "Mailbox and transit relays observe encrypted ciphertext only; "
                "peer IPs are visible to transit relay if direct P2P fails"
            ),
            credential_model="Single-use short PAKE code (N-word-word)",
            limitations=[
                "Single-use code; no transfer resume after interruption",
                "Multiple files are auto-archived into a temporary zip before sending",
            ],
        )

    def is_available(self) -> bool:
        return have("wormhole")

    def version(self) -> str | None:
        if not self.is_available():
            return None
        try:
            proc = subprocess.run(
                ["wormhole", "--version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            lines = (proc.stdout or proc.stderr or "").strip().splitlines()
            return lines[0].strip() if lines else "installed"
        except Exception:
            return "installed"

    def probe_health(self) -> dict[str, Any]:
        avail = self.is_available()
        return {
            "ok": avail,
            "engine": self.name,
            "version": self.version() if avail else None,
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
                error="wormhole binary is not installed",
            )

        path_list = _normalize_paths(paths) if paths else []
        if text is None and not path_list:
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
            use_code = (
                validate_custom_code("wormhole", code) if code else gen_code("wormhole")
            )
        except ValueError as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                error=str(exc),
            )
        tmp_zip: str | None = None
        t0 = time.monotonic()
        try:
            cmd: list[str] = ["wormhole", "send", "--hide-progress", "--code", use_code]
            if text is not None:
                cmd.extend(["--text", text])
                total_bytes = len(text.encode("utf-8"))
            elif len(path_list) > 1:
                tmp_zip = make_zip([str(p) for p in path_list], name_hint=path_list[0].name)
                cmd.append(tmp_zip)
                total_bytes = _path_size(path_list)
            else:
                cmd.append(str(path_list[0]))
                total_bytes = _path_size(path_list)

            proc = subprocess.run(
                cmd,
                capture_output=bool(kwargs.get("capture_output", False)),
                text=True,
                timeout=timeout,
            )
            dt = time.monotonic() - t0
            ok = proc.returncode == 0
            err = "" if ok else (proc.stderr or proc.stdout or f"wormhole exited with {proc.returncode}").strip()
            return TransferResult(
                ok=ok,
                engine=self.name,
                code=use_code,
                bytes_transferred=total_bytes if ok else 0,
                duration_s=dt,
                error=err,
                metadata={"returncode": proc.returncode, "auto_zipped": tmp_zip is not None},
            )
        except subprocess.TimeoutExpired:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=use_code,
                duration_s=time.monotonic() - t0,
                error="wormhole send timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=use_code,
                duration_s=time.monotonic() - t0,
                error=str(exc),
            )
        finally:
            if tmp_zip and os.path.exists(tmp_zip):
                try:
                    os.unlink(tmp_zip)
                except OSError:
                    pass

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
                error="wormhole binary is not installed",
            )
        if not code:
            return TransferResult(
                ok=False,
                engine=self.name,
                error="transfer code is required for wormhole receive",
            )

        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        cmd: list[str] = [
            "wormhole",
            "receive",
            "--accept-file",
            "--hide-progress",
            "-o",
            str(out_path),
            code,
        ]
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
            err = "" if ok else (proc.stderr or proc.stdout or f"wormhole exited with {proc.returncode}").strip()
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
                error="wormhole receive timed out",
            )
        except Exception as exc:
            return TransferResult(
                ok=False,
                engine=self.name,
                code=code,
                duration_s=time.monotonic() - t0,
                error=str(exc),
            )
