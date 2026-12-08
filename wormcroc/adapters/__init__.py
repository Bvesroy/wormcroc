"""Adapter registry and capability matrix for WORMCROC 3.0."""

from __future__ import annotations

from typing import Any

from .base import AdapterKind, Capability, EngineAdapter, SecurityContract, TransferResult
from .croc import CrocAdapter
from .filepizza import FilePizzaAdapter
from .fsend import FsendAdapter
from .lightning import LightningAdapter
from .localsend import LocalSendAdapter
from .syncthing import SyncthingAdapter
from .wormhole import WormholeAdapter

__all__ = [
    "AdapterKind",
    "AdapterRegistry",
    "Capability",
    "CrocAdapter",
    "EngineAdapter",
    "FilePizzaAdapter",
    "FsendAdapter",
    "LightningAdapter",
    "LocalSendAdapter",
    "SecurityContract",
    "SyncthingAdapter",
    "TransferResult",
    "WormholeAdapter",
    "get_default_registry",
]


class AdapterRegistry:
    """Discovers, registers, filters, and inspects WORMCROC 3.0 engine adapters."""

    def __init__(self, *, autodiscover: bool = True) -> None:
        self._adapters: dict[str, EngineAdapter] = {}
        if autodiscover:
            for adapter in (
                LocalSendAdapter(),
                LightningAdapter(),
                FsendAdapter(),
                CrocAdapter(),
                WormholeAdapter(),
                SyncthingAdapter(),
                FilePizzaAdapter(),
            ):
                self.register(adapter)

    def register(self, adapter: EngineAdapter) -> None:
        """Register (or replace) an adapter instance by its ``name``."""
        if not adapter.name:
            raise ValueError("adapter.name must be non-empty")
        self._adapters[adapter.name] = adapter

    def get(self, name: str) -> EngineAdapter | None:
        """Return the adapter named *name*, or None if not registered."""
        return self._adapters.get(name)

    def all(self) -> list[EngineAdapter]:
        """Return all registered adapters."""
        return list(self._adapters.values())

    def by_kind(self, kind: AdapterKind) -> list[EngineAdapter]:
        """Return all adapters matching *kind* (``transfer``, ``sync``, or ``gateway``)."""
        return [a for a in self._adapters.values() if a.kind == kind]

    def available(self, kind: AdapterKind | None = None) -> list[EngineAdapter]:
        """Return currently available adapters, optionally filtered by *kind*."""
        items = self.by_kind(kind) if kind is not None else self.all()
        return [a for a in items if a.is_available()]

    def transfer_engines(self, *, only_available: bool = True) -> list[EngineAdapter]:
        """Return one-shot transfer engines (excludes ``sync`` and ``gateway`` adapters)."""
        if only_available:
            return self.available(kind="transfer")
        return self.by_kind("transfer")

    def capability_matrix(self, *, only_available: bool = False) -> list[dict[str, Any]]:
        """Return structured capability and security contract rows for all adapters."""
        adapters = self.available() if only_available else self.all()
        return [a.to_dict() for a in adapters]

    def format_capability_matrix(self, *, only_available: bool = False) -> str:
        """Format the adapter capability matrix as a readable terminal table."""
        rows = self.capability_matrix(only_available=only_available)
        if not rows:
            return "(no adapters registered)"
        lines = [
            f"{'ENGINE':<12} {'KIND':<9} {'AVAIL':<6} {'LICENSE':<12} {'CAPABILITIES'}",
            "-" * 88,
        ]
        for row in rows:
            avail = "yes" if row["available"] else "no"
            caps = ", ".join(row["capabilities"])
            lines.append(
                f"{row['name']:<12} {row['kind']:<9} {avail:<6} {row['license']:<12} {caps}"
            )
        return "\n".join(lines)


def get_default_registry() -> AdapterRegistry:
    """Create and return an ``AdapterRegistry`` populated with all built-in adapters."""
    return AdapterRegistry(autodiscover=True)
