"""Base abstractions for WORMCROC 3.0 transfer, sync, and gateway adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Literal

AdapterKind = Literal["transfer", "sync", "gateway"]


class Capability(str, Enum):
    """Capabilities that a transfer, sync, or gateway adapter may support."""

    DIRECT_P2P = "direct_p2p"
    RELAY_FALLBACK = "relay_fallback"
    LAN = "lan"
    QUIC = "quic"
    RESUME = "resume"
    CHUNKING = "chunking"
    PARALLELISM = "parallelism"
    MULTI_RECIPIENT = "multi_recipient"
    QR_HANDOFF = "qr_handoff"
    BROWSER_RECEIVE = "browser_receive"
    OFFLINE = "offline"
    INTEGRITY = "integrity"


@dataclass(frozen=True)
class SecurityContract:
    """Explicit security properties and limitations of an engine adapter."""

    encryption: str
    peer_auth: str
    integrity: str
    relay_visibility: str
    credential_model: str
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the security contract to a JSON-compatible dictionary."""
        return asdict(self)


@dataclass
class TransferResult:
    """Normalized outcome returned by adapter send/receive operations."""

    ok: bool
    engine: str
    code: str = ""
    bytes_transferred: int = 0
    duration_s: float = 0.0
    error: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the transfer result to a JSON-compatible dictionary."""
        return asdict(self)


class EngineAdapter(ABC):
    """Abstract base class for all WORMCROC 3.0 engine adapters."""

    name: str = ""
    display_name: str = ""
    kind: AdapterKind = "transfer"
    license_name: str = ""

    @abstractmethod
    def capabilities(self) -> set[Capability]:
        """Return the set of capabilities supported by this engine."""

    @abstractmethod
    def security_contract(self) -> SecurityContract:
        """Return the security contract describing this engine's guarantees."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this adapter can be used in the current environment."""

    @abstractmethod
    def version(self) -> str | None:
        """Return the detected version string, or None if unavailable."""

    @abstractmethod
    def probe_health(self) -> dict[str, Any]:
        """Run a lightweight health check and return structured diagnostics."""

    @abstractmethod
    def send(
        self,
        paths: list[str | Path] | str | Path,
        *,
        code: str | None = None,
        text: str | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        """Send files, directories, or text using this adapter."""

    @abstractmethod
    def receive(
        self,
        code: str = "",
        *,
        out_dir: str | Path = ".",
        timeout: float | None = None,
        **kwargs: Any,
    ) -> TransferResult:
        """Receive files or text using this adapter."""

    def has_capability(self, cap: Capability) -> bool:
        """Return True if *cap* is supported by this adapter."""
        return cap in self.capabilities()

    def to_dict(self) -> dict[str, Any]:
        """Return a summary dictionary of adapter metadata and capabilities."""
        return {
            "name": self.name,
            "display_name": self.display_name,
            "kind": self.kind,
            "license": self.license_name,
            "available": self.is_available(),
            "version": self.version(),
            "capabilities": sorted(c.value for c in self.capabilities()),
            "security_contract": self.security_contract().to_dict(),
        }
