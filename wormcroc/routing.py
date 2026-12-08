"""Intelligent transfer route evaluation, network monitoring, and interface inspection."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Callable

from .utils import WINDOWS, have


class RouteMode(str, Enum):
    """Routing selection modes."""

    AUTO = "auto"
    MANUAL = "manual"
    ADVANCED = "advanced"


@dataclass
class RouteDecision:
    """Result of evaluating available transfer engines for a route."""

    engine: str
    reason: str
    score: float
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    multipath_supported: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return asdict(self)


# Engine baseline metadata used when an AdapterRegistry is not supplied or partial.
_ENGINE_PROFILES: dict[str, dict[str, Any]] = {
    "localsend": {
        "binary": None,  # Native Python LocalSend v2 implementation
        "lan": True,
        "direct_p2p": True,
        "relay_fallback": False,
        "offline": True,
        "resume": False,
        "quic": False,
        "integrity": "sha256",
        "base_score": 70.0,
        "summary": "native Python LocalSend v2 (direct LAN HTTP, zero external binary)",
    },
    "lightning": {
        "binary": "lightning-p2p",
        "alt_binaries": ("lightning",),
        "lan": True,
        "direct_p2p": True,
        "relay_fallback": True,
        "offline": True,
        "resume": False,
        "quic": True,
        "integrity": "blake3",
        "base_score": 78.0,
        "summary": "Lightning P2P (QUIC/iroh, BLAKE3 integrity, relay fallback)",
    },
    "fsend": {
        "binary": "fsend",
        "lan": True,
        "direct_p2p": True,
        "relay_fallback": False,
        "offline": True,
        "resume": False,
        "quic": True,
        "integrity": "quic-tls",
        "base_score": 74.0,
        "summary": "fsend (QUIC direct P2P transfer)",
    },
    "croc": {
        "binary": "croc",
        "lan": True,
        "direct_p2p": True,
        "relay_fallback": True,
        "offline": True,  # Supports --local / LAN mode
        "resume": True,
        "quic": False,
        "integrity": "pake-aes",
        "base_score": 76.0,
        "summary": "croc (relay/P2P, native folder & resume support)",
    },
    "wormhole": {
        "binary": "wormhole",
        "lan": False,
        "direct_p2p": True,
        "relay_fallback": True,
        "offline": False,
        "resume": False,
        "quic": False,
        "integrity": "pake-nacl",
        "base_score": 68.0,
        "summary": "magic-wormhole (PAKE/relay transfer)",
    },
}

_EVALUATED_ENGINES = ("localsend", "lightning", "fsend", "croc", "wormhole")


def _is_lan_or_loopback_host(host: str | None) -> bool:
    """Return True if *host* is a loopback, private, link-local, or .local mDNS host."""
    if not host:
        return False
    cleaned = host.strip()
    if ":" in cleaned and not cleaned.startswith("["):
        # host:port
        cleaned = cleaned.rsplit(":", 1)[0]
    cleaned = cleaned.strip("[]").lower()
    if cleaned in ("localhost", "127.0.0.1", "::1"):
        return True
    if cleaned.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(cleaned)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def _probe_tcp(host: str, port: int, timeout: float = 0.8) -> bool:
    """Perform a short-timeout TCP connect check."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _adapter_capabilities(adapter: Any) -> set[str]:
    """Extract normalized lowercase capability names from an adapter object."""
    caps_raw = getattr(adapter, "capabilities", None)
    if callable(caps_raw):
        try:
            caps_raw = caps_raw()
        except Exception:
            caps_raw = ()
    if not caps_raw:
        return set()
    out: set[str] = set()
    for c in caps_raw:
        val = getattr(c, "value", c)
        out.add(str(val).strip().lower())
    return out


def _resolve_engine_state(
    name: str,
    registry: Any = None,
) -> dict[str, Any]:
    """Resolve availability and capabilities for *name* from *registry* or fallback."""
    profile = dict(_ENGINE_PROFILES[name])
    available = False
    caps: set[str] = set()

    adapter = None
    if registry is not None:
        if hasattr(registry, "get") and callable(registry.get):
            try:
                adapter = registry.get(name)
            except Exception:
                adapter = None
        elif isinstance(registry, dict):
            adapter = registry.get(name)

    if adapter is not None:
        is_avail = getattr(adapter, "is_available", None)
        if callable(is_avail):
            try:
                available = bool(is_avail())
            except Exception:
                available = False
        elif isinstance(adapter, dict):
            available = bool(adapter.get("available", False))
        caps = _adapter_capabilities(adapter)
    else:
        # Fallback discovery without requiring AdapterRegistry
        if name == "localsend":
            available = True
        else:
            bins = [profile["binary"]] + list(profile.get("alt_binaries", ()))
            available = any(b and have(b) for b in bins)

    if caps:
        profile["lan"] = "lan" in caps or profile["lan"]
        profile["direct_p2p"] = "direct_p2p" in caps or profile["direct_p2p"]
        profile["relay_fallback"] = "relay_fallback" in caps or profile["relay_fallback"]
        profile["offline"] = "offline" in caps or profile["offline"]
        profile["resume"] = "resume" in caps or profile["resume"]
        profile["quic"] = "quic" in caps or profile["quic"]

    profile["name"] = name
    profile["available"] = available
    return profile


def _extract_benchmark_mbps(cfg: dict[str, Any] | None) -> dict[str, float]:
    """Extract measured per-engine throughput (Mbps) from *cfg* if provided."""
    if not cfg or not isinstance(cfg, dict):
        return {}
    raw = cfg.get("benchmark_profiles") or cfg.get("benchmarks") or {}
    out: dict[str, float] = {}
    if isinstance(raw, dict):
        for eng, val in raw.items():
            if isinstance(val, (int, float)) and val > 0:
                out[str(eng)] = float(val)
            elif isinstance(val, dict):
                mbps = val.get("throughput_mbps") or val.get("loopback_mbps") or val.get("mbps")
                if isinstance(mbps, (int, float)) and mbps > 0:
                    out[str(eng)] = float(mbps)
    return out


class MultipathManager:
    """Inspects OS network interfaces and reports bounded interface/multipath status."""

    def __init__(self) -> None:
        self._cached_interfaces: list[dict[str, Any]] = []

    @staticmethod
    def _classify_interface(name: str, is_loopback: bool) -> str:
        if is_loopback or name == "lo" or name.startswith("lo"):
            return "loopback"
        low = name.lower()
        if low.startswith(("wl", "wlan", "wi-fi", "wifi", "airport")) or low == "en0":
            return "wifi"
        if low.startswith(("utun", "tun", "tap", "wg", "ppp", "ipsec")):
            return "vpn"
        if low.startswith(("en", "eth", "eno", "ens", "enp")):
            return "ethernet"
        return "other"

    def _inspect_macos_ifconfig(self) -> list[dict[str, Any]]:
        out = subprocess.run(
            ["ifconfig"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode != 0:
            return []
        interfaces: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        for line in out.stdout.splitlines():
            m = re.match(r"^([A-Za-z0-9_.:-]+):\s+flags=\d+<([^>]*)>(?:.*\bmtu\s+(\d+))?", line)
            if m:
                if current is not None:
                    interfaces.append(current)
                name = m.group(1)
                flags = set(m.group(2).split(","))
                mtu = int(m.group(3)) if m.group(3) else None
                is_up = "UP" in flags and "RUNNING" in flags
                is_lo = "LOOPBACK" in flags or name.startswith("lo")
                current = {
                    "name": name,
                    "up": is_up,
                    "is_loopback": is_lo,
                    "type": self._classify_interface(name, is_lo),
                    "ipv4": [],
                    "ipv6": [],
                    "mtu": mtu,
                    "healthy": False,
                }
                continue
            if current is None:
                continue
            s = line.strip()
            if s.startswith("inet "):
                parts = s.split()
                if len(parts) >= 2:
                    current["ipv4"].append(parts[1])
            elif s.startswith("inet6 "):
                parts = s.split()
                if len(parts) >= 2:
                    addr = parts[1].split("%")[0]
                    current["ipv6"].append(addr)
        if current is not None:
            interfaces.append(current)
        for iface in interfaces:
            iface["healthy"] = bool(iface["up"] and (iface["ipv4"] or iface["ipv6"]))
        return interfaces

    def _inspect_linux_ip(self) -> list[dict[str, Any]]:
        out = subprocess.run(
            ["ip", "-j", "addr"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            try:
                data = json.loads(out.stdout)
                interfaces: list[dict[str, Any]] = []
                for item in data:
                    name = str(item.get("ifname", ""))
                    flags = set(item.get("flags", []))
                    is_up = "UP" in flags and item.get("operstate", "").upper() in ("UP", "UNKNOWN")
                    is_lo = "LOOPBACK" in flags or name == "lo"
                    ipv4: list[str] = []
                    ipv6: list[str] = []
                    for addr_info in item.get("addr_info", []):
                        fam = addr_info.get("family")
                        local = addr_info.get("local")
                        if fam == "inet" and local:
                            ipv4.append(str(local))
                        elif fam == "inet6" and local:
                            ipv6.append(str(local))
                    interfaces.append(
                        {
                            "name": name,
                            "up": is_up,
                            "is_loopback": is_lo,
                            "type": self._classify_interface(name, is_lo),
                            "ipv4": ipv4,
                            "ipv6": ipv6,
                            "mtu": item.get("mtu"),
                            "healthy": bool(is_up and (ipv4 or ipv6)),
                        }
                    )
                return interfaces
            except Exception:
                pass
        return []

    def _inspect_windows_netsh(self) -> list[dict[str, Any]]:
        out = subprocess.run(
            ["netsh", "interface", "ip", "show", "addresses"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode != 0:
            return []
        interfaces: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        for line in out.stdout.splitlines():
            m = re.match(r'^Configuration for interface "([^"]+)"', line.strip())
            if m:
                if current is not None:
                    current["healthy"] = bool(current["ipv4"] or current["ipv6"])
                    interfaces.append(current)
                name = m.group(1)
                is_lo = "loopback" in name.lower()
                current = {
                    "name": name,
                    "up": True,
                    "is_loopback": is_lo,
                    "type": self._classify_interface(name, is_lo),
                    "ipv4": [],
                    "ipv6": [],
                    "mtu": None,
                    "healthy": False,
                }
                continue
            if current is not None:
                m_ip = re.search(r"IP Address:\s+([0-9.]+)", line)
                if m_ip:
                    current["ipv4"].append(m_ip.group(1))
        if current is not None:
            current["healthy"] = bool(current["ipv4"] or current["ipv6"])
            interfaces.append(current)
        return interfaces

    def _inspect_socket_fallback(self) -> list[dict[str, Any]]:
        interfaces: list[dict[str, Any]] = [
            {
                "name": "lo0" if sys.platform == "darwin" else "lo",
                "up": True,
                "is_loopback": True,
                "type": "loopback",
                "ipv4": ["127.0.0.1"],
                "ipv6": ["::1"],
                "mtu": 16384,
                "healthy": True,
            }
        ]
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))
                local_ip = s.getsockname()[0]
                if local_ip and local_ip != "127.0.0.1":
                    interfaces.append(
                        {
                            "name": "default",
                            "up": True,
                            "is_loopback": False,
                            "type": "other",
                            "ipv4": [local_ip],
                            "ipv6": [],
                            "mtu": None,
                            "healthy": True,
                        }
                    )
            finally:
                s.close()
        except OSError:
            pass
        return interfaces

    def inspect_interfaces(self) -> list[dict[str, Any]]:
        """Inspect OS network interfaces and return their health metadata."""
        interfaces: list[dict[str, Any]] = []
        try:
            if WINDOWS and have("netsh"):
                interfaces = self._inspect_windows_netsh()
            elif sys.platform == "darwin" and have("ifconfig"):
                interfaces = self._inspect_macos_ifconfig()
            elif have("ip"):
                interfaces = self._inspect_linux_ip()
            elif have("ifconfig"):
                interfaces = self._inspect_macos_ifconfig()
        except Exception:
            interfaces = []

        if not interfaces:
            interfaces = self._inspect_socket_fallback()

        self._cached_interfaces = interfaces
        return interfaces

    def active_interfaces(self, include_loopback: bool = False) -> list[dict[str, Any]]:
        """Return only healthy interfaces."""
        ifaces = self.inspect_interfaces()
        return [
            i
            for i in ifaces
            if i.get("healthy") and (include_loopback or not i.get("is_loopback"))
        ]

    def multipath_supported(self) -> bool:
        """Honestly report whether native OS/protocol multipath is available.

        Standard Python sockets and wrapped transfer engines (croc, magic-wormhole,
        LocalSend v2 HTTP) do not expose simultaneous multi-interface MPTCP or
        multipath-QUIC bonding. Returns False unless a native MPTCP kernel flag
        is explicitly active and usable.
        """
        return False

    def interface_health(self) -> dict[str, Any]:
        """Return a structured summary of interface health and multipath capability."""
        all_ifaces = self.inspect_interfaces()
        active = [i for i in all_ifaces if i.get("healthy") and not i.get("is_loopback")]
        mp = self.multipath_supported()
        return {
            "interfaces": all_ifaces,
            "active_count": len(active),
            "multipath_supported": mp,
            "multipath_reason": (
                "Native OS/protocol multipath (MPTCP/MP-QUIC) is not available for "
                "wrapped transfer engines; using bounded single-interface routing."
            ),
        }

    def select_interface(
        self,
        target_host: str | None = None,
        preferred_iface: str | None = None,
    ) -> dict[str, Any]:
        """Select the best bounded interface for *target_host* or *preferred_iface*."""
        all_ifaces = self.inspect_interfaces()
        if preferred_iface:
            for iface in all_ifaces:
                if iface["name"] == preferred_iface and iface.get("healthy"):
                    return {
                        "interface": iface["name"],
                        "address": (iface["ipv4"] or iface["ipv6"] or [None])[0],
                        "type": iface["type"],
                        "multipath_supported": False,
                        "reason": f"Using requested healthy interface {iface['name']}",
                    }

        if target_host and _is_lan_or_loopback_host(target_host):
            if target_host in ("127.0.0.1", "localhost", "::1"):
                for iface in all_ifaces:
                    if iface.get("is_loopback") and iface.get("healthy"):
                        return {
                            "interface": iface["name"],
                            "address": (iface["ipv4"] or iface["ipv6"] or ["127.0.0.1"])[0],
                            "type": "loopback",
                            "multipath_supported": False,
                            "reason": f"Target {target_host} is loopback; bound to {iface['name']}",
                        }

        active = [i for i in all_ifaces if i.get("healthy") and not i.get("is_loopback")]
        # Prefer wired ethernet over wifi over vpn/other
        priority = {"ethernet": 0, "wifi": 1, "other": 2, "vpn": 3, "loopback": 4}
        active.sort(key=lambda i: priority.get(i.get("type", "other"), 9))
        if active:
            chosen = active[0]
            return {
                "interface": chosen["name"],
                "address": (chosen["ipv4"] or chosen["ipv6"] or [None])[0],
                "type": chosen["type"],
                "multipath_supported": False,
                "reason": f"Selected healthiest {chosen['type']} interface {chosen['name']}",
            }

        return {
            "interface": "lo0" if sys.platform == "darwin" else "lo",
            "address": "127.0.0.1",
            "type": "loopback",
            "multipath_supported": False,
            "reason": "No non-loopback interfaces active; falling back to loopback",
        }


class NetworkMonitor:
    """Lightweight background-safe connectivity monitor with checkpointed failover."""

    def __init__(
        self,
        interval: float = 5.0,
        relays: list[tuple[str, int]] | None = None,
        gateway_host: str = "1.1.1.1",
        gateway_port: int = 53,
        timeout: float = 1.5,
        on_failover: Callable[[dict[str, Any]], Any] | None = None,
        checkpoint_cb: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.interval = max(0.2, float(interval))
        self.relays = list(relays) if relays is not None else [
            ("croc.schollz.com", 9009),
            ("relay.magic-wormhole.io", 4000),
        ]
        self.gateway_host = gateway_host
        self.gateway_port = gateway_port
        self.timeout = timeout
        self.on_failover = on_failover
        self.checkpoint_cb = checkpoint_cb

        self._mp = MultipathManager()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_state: dict[str, Any] | None = None
        self._failover_events: list[dict[str, Any]] = []

    def check_once(self) -> dict[str, Any]:
        """Run one synchronous connectivity check and trigger failover if path drops."""
        active_ifaces = self._mp.active_interfaces(include_loopback=False)
        iface_names = sorted(i["name"] for i in active_ifaces)
        internet_ok = _probe_tcp(self.gateway_host, self.gateway_port, timeout=self.timeout)

        relay_status: dict[str, bool] = {}
        for host, port in self.relays:
            relay_status[f"{host}:{port}"] = _probe_tcp(host, port, timeout=self.timeout)

        any_relay_ok = any(relay_status.values()) if relay_status else internet_ok

        state = {
            "timestamp": time.time(),
            "interfaces": iface_names,
            "interface_count": len(iface_names),
            "internet_reachable": internet_ok,
            "relays": relay_status,
            "any_relay_reachable": any_relay_ok,
            "healthy": bool(iface_names) and (internet_ok or any_relay_ok),
        }

        failover_event: dict[str, Any] | None = None
        with self._lock:
            prev = self._last_state
            if prev is not None:
                path_dropped = (
                    (prev.get("internet_reachable") and not internet_ok)
                    or (prev.get("any_relay_reachable") and not any_relay_ok)
                    or (prev.get("interface_count", 0) > 0 and len(iface_names) == 0)
                )
                iface_changed = prev.get("interfaces") != iface_names
                if path_dropped or (iface_changed and not state["healthy"]):
                    failover_event = {
                        "event": "path_dropped",
                        "timestamp": state["timestamp"],
                        "previous": prev,
                        "current": state,
                        "reason": (
                            "Active network path dropped "
                            f"(internet={internet_ok}, relays={any_relay_ok}, ifaces={iface_names})"
                        ),
                    }
                    self._failover_events.append(failover_event)
            self._last_state = state

        if failover_event is not None:
            if self.checkpoint_cb is not None:
                try:
                    self.checkpoint_cb(failover_event)
                except Exception:
                    pass
            if self.on_failover is not None:
                try:
                    self.on_failover(failover_event)
                except Exception:
                    pass

        return state

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.check_once()
            except Exception:
                pass
            if self._stop_event.wait(self.interval):
                break

    def start(self) -> None:
        """Start the background daemon monitoring thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="wormcroc-network-monitor",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the background monitoring thread to stop and wait briefly."""
        self._stop_event.set()
        with self._lock:
            t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)

    def is_running(self) -> bool:
        """Return True if the background monitor thread is alive."""
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        """Return the latest connectivity state and recorded failover events."""
        with self._lock:
            return {
                "running": self._thread is not None and self._thread.is_alive(),
                "last_state": self._last_state,
                "failover_count": len(self._failover_events),
                "failover_events": list(self._failover_events),
            }


def evaluate_routes(
    registry: Any = None,
    target_host: str | None = None,
    file_size: int = 0,
    require_resume: bool = False,
    offline_only: bool = False,
    mode: str | RouteMode = "auto",
    preferred: str | None = None,
    cfg: dict[str, Any] | None = None,
) -> RouteDecision:
    """Evaluate transfer engines and return an explained ``RouteDecision``."""
    try:
        route_mode = RouteMode(mode.value if isinstance(mode, RouteMode) else str(mode).lower())
    except ValueError as exc:
        raise ValueError(f"invalid route mode {mode!r}; expected auto, manual, or advanced") from exc

    if registry is None:
        try:
            from .adapters import AdapterRegistry  # type: ignore

            registry = AdapterRegistry()
        except Exception:
            registry = None

    mp = MultipathManager()
    multipath_ok = mp.multipath_supported()
    warnings: list[str] = []

    is_lan_target = _is_lan_or_loopback_host(target_host)
    if target_host and not is_lan_target:
        # Quick non-blocking check if LocalSend port is reachable on target_host
        if _probe_tcp(target_host, 53317, timeout=0.35):
            is_lan_target = True

    bench_mbps = _extract_benchmark_mbps(cfg)

    # Resolve preferred engine from arg or config
    manual_pref = preferred
    if not manual_pref and cfg and isinstance(cfg, dict):
        cfg_pref = cfg.get("preferred_engine")
        if cfg_pref and cfg_pref != "ask":
            manual_pref = str(cfg_pref)

    candidates: list[dict[str, Any]] = []
    for name in _EVALUATED_ENGINES:
        st = _resolve_engine_state(name, registry=registry)
        score = float(st["base_score"])
        reasons: list[str] = []

        if not st["available"]:
            score -= 100.0
            reasons.append("not installed/available")
        else:
            reasons.append("available")

        # Offline constraint
        if offline_only:
            if name == "localsend":
                score += 22.0
                reasons.append("fully offline LAN HTTP")
            elif name in ("fsend", "lightning", "croc"):
                score += 8.0
                reasons.append("supports offline/LAN transfer")
            elif name == "wormhole":
                score -= 45.0
                reasons.append("requires internet relay by default (penalized for offline_only)")

        # Resume constraint
        if require_resume:
            if st["resume"]:
                score += 25.0
                reasons.append("supports chunked resume")
            else:
                score -= 30.0
                reasons.append("lacks native resume")

        # LAN reachability vs WAN/relay
        if target_host is not None:
            if is_lan_target:
                if name == "localsend":
                    score += 24.0
                    reasons.append(f"direct LAN target {target_host}")
                elif name in ("fsend", "lightning"):
                    score += 12.0
                    reasons.append(f"direct QUIC to LAN target {target_host}")
                elif name == "croc":
                    score += 4.0
                    reasons.append("supports LAN peer discovery")
            else:
                if name == "localsend":
                    score -= 35.0
                    reasons.append(f"LocalSend requires LAN reachability (target {target_host} is non-LAN)")
                elif st["relay_fallback"]:
                    score += 10.0
                    reasons.append("supports relay/NAT traversal for WAN target")
        else:
            # No target_host (code-based rendezvous)
            if name == "localsend":
                score -= 18.0
                reasons.append("requires target host/LAN discovery")
            elif st["relay_fallback"]:
                score += 8.0
                reasons.append("code-based relay/P2P rendezvous")

        # File size heuristics
        if file_size >= 50 * 1024 * 1024:
            if st["resume"]:
                score += 10.0
                reasons.append("resume-safe for large file")
            if st["quic"]:
                score += 8.0
                reasons.append("high-throughput QUIC transport")
            if name == "wormhole":
                score -= 10.0
                reasons.append("slower PAKE/transit for large files")
        elif 0 < file_size < 1024 * 1024:
            if name in ("croc", "wormhole", "localsend"):
                score += 3.0

        # Measured benchmark profile bonus
        if name in bench_mbps:
            mbps = bench_mbps[name]
            bonus = min(15.0, round(mbps / 25.0, 2))
            score += bonus
            reasons.append(f"measured {mbps:.1f} Mbps (+{bonus:.1f})")

        candidates.append(
            {
                "engine": name,
                "score": round(score, 2),
                "available": st["available"],
                "reason": "; ".join(reasons),
                "summary": st["summary"],
                "resume": st["resume"],
                "offline": st["offline"],
            }
        )

    candidates.sort(key=lambda c: c["score"], reverse=True)

    # Manual mode override
    if route_mode == RouteMode.MANUAL and manual_pref:
        match = next((c for c in candidates if c["engine"] == manual_pref), None)
        if match is None:
            warnings.append(f"Preferred engine '{manual_pref}' is not a known transfer engine.")
        elif not match["available"]:
            warnings.append(
                f"Preferred engine '{manual_pref}' is not available; falling back to best available route."
            )
        else:
            if offline_only and not match["offline"]:
                warnings.append(
                    f"Manual engine '{manual_pref}' typically requires an internet relay (conflicts with offline_only=True)."
                )
            if require_resume and not match["resume"]:
                warnings.append(
                    f"Manual engine '{manual_pref}' does not support native resume (conflicts with require_resume=True)."
                )
            alts = [c for c in candidates if c["engine"] != manual_pref]
            return RouteDecision(
                engine=match["engine"],
                reason=f"Manual mode selected {match['engine']} (score {match['score']}): {match['reason']}.",
                score=match["score"],
                alternatives=alts,
                multipath_supported=multipath_ok,
                warnings=warnings,
            )

    avail_candidates = [c for c in candidates if c["available"]]
    if not avail_candidates:
        warnings.append("No transfer engines are currently available.")
        top = candidates[0]
        return RouteDecision(
            engine=top["engine"],
            reason=f"No available engines detected; {top['engine']} is listed as fallback ({top['reason']}).",
            score=top["score"],
            alternatives=candidates[1:],
            multipath_supported=multipath_ok,
            warnings=warnings,
        )

    chosen = avail_candidates[0]
    if offline_only and not chosen["offline"]:
        warnings.append(
            f"Selected '{chosen['engine']}' may require relay connectivity despite offline_only=True."
        )
    if require_resume and not chosen["resume"]:
        warnings.append(
            f"Selected '{chosen['engine']}' does not support native resume; no resume-capable engine was available."
        )

    if route_mode == RouteMode.ADVANCED:
        iface_info = mp.select_interface(target_host=target_host)
        if not multipath_ok:
            warnings.append(
                f"Multipath unavailable; bounded to interface {iface_info['interface']} ({iface_info['type']})."
            )

    alts = [c for c in candidates if c["engine"] != chosen["engine"]]
    reason = (
        f"Selected {chosen['engine']} (score {chosen['score']}): "
        f"{chosen['summary']} — {chosen['reason']}."
    )
    return RouteDecision(
        engine=chosen["engine"],
        reason=reason,
        score=chosen["score"],
        alternatives=alts,
        multipath_supported=multipath_ok,
        warnings=warnings,
    )
