"""Local device discovery, ADB bridge, network inspection, and relay health checks."""

from __future__ import annotations

import json
import os
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .utils import WINDOWS, have, os_label

LOCALSEND_MULTICAST_GROUP = "224.0.0.167"
LOCALSEND_PORT = 53317

DEFAULT_CROC_RELAY = "croc.schollz.com:9009"
DEFAULT_WORMHOLE_MAILBOX = "relay.magic-wormhole.io:4000"
DEFAULT_WORMHOLE_TRANSIT = "transit.magic-wormhole.io:4001"


def _discover_localsend_multicast(timeout: float = 2.0) -> list[dict[str, Any]]:
    """Probe the LocalSend UDP multicast group (224.0.0.167:53317) for peers.

    Discovered devices are always returned with ``trusted=False``.
    """
    devices: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    sock: socket.socket | None = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.SOCK_DGRAM if False else socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.settimeout(min(0.4, max(0.05, timeout)))
        try:
            sock.bind(("", LOCALSEND_PORT))
        except OSError:
            # Port 53317 may already be bound by a running LocalSend app; bind ephemeral.
            sock.bind(("", 0))

        try:
            mreq = struct.pack(
                "4s4s",
                socket.inet_aton(LOCALSEND_MULTICAST_GROUP),
                socket.inet_aton("0.0.0.0"),
            )
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        except OSError:
            pass

        announce = json.dumps(
            {
                "alias": socket.gethostname() or "wormcroc",
                "version": "2.0",
                "deviceType": "headless",
                "fingerprint": "wormcroc-probe",
                "port": LOCALSEND_PORT,
                "protocol": "https",
                "download": False,
                "announce": True,
            }
        ).encode("utf-8")
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            sock.sendto(announce, (LOCALSEND_MULTICAST_GROUP, LOCALSEND_PORT))
        except OSError:
            pass

        deadline = time.monotonic() + max(0.1, timeout)
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                payload = json.loads(data.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("fingerprint") == "wormcroc-probe":
                continue
            ip = addr[0]
            port = int(payload.get("port") or LOCALSEND_PORT)
            alias = str(payload.get("alias") or ip)
            key = (ip, port, alias)
            if key in seen:
                continue
            seen.add(key)
            devices.append(
                {
                    "device_id": str(payload.get("fingerprint") or f"{ip}:{port}"),
                    "name": alias,
                    "host": ip,
                    "port": port,
                    "protocol": str(payload.get("protocol") or "https"),
                    "source": "localsend_multicast",
                    "trusted": False,
                    "metadata": {
                        "version": payload.get("version"),
                        "deviceModel": payload.get("deviceModel"),
                        "deviceType": payload.get("deviceType"),
                    },
                }
            )
    except OSError:
        return devices
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    return devices


def _discover_mdns(timeout: float = 2.0) -> list[dict[str, Any]]:
    """Browse mDNS services via ``dns-sd`` (macOS) or ``avahi-browse`` (Linux)."""
    devices: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    browse_timeout = max(0.3, min(timeout, 2.0))

    if sys.platform == "darwin" and have("dns-sd"):
        for service_type in ("_localsend._tcp", "_wormcroc._tcp"):
            stdout = ""
            try:
                proc = subprocess.run(
                    ["dns-sd", "-B", service_type, "local"],
                    capture_output=True,
                    text=True,
                    timeout=browse_timeout,
                )
                stdout = proc.stdout or ""
            except subprocess.TimeoutExpired as exc:
                stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else (
                    exc.stdout.decode("utf-8", errors="replace") if exc.stdout else ""
                )
            except OSError:
                continue
            for line in stdout.splitlines():
                if " Add " not in line:
                    continue
                parts = line.split(None, 6)
                if len(parts) < 7:
                    continue
                instance_name = parts[6].strip()
                key = (service_type, instance_name)
                if not instance_name or key in seen:
                    continue
                seen.add(key)
                devices.append(
                    {
                        "device_id": f"mdns:{service_type}:{instance_name}",
                        "name": instance_name,
                        "host": "",
                        "port": LOCALSEND_PORT if "localsend" in service_type else None,
                        "protocol": "mdns",
                        "source": "dns-sd",
                        "trusted": False,
                        "metadata": {"service_type": service_type},
                    }
                )
    elif not WINDOWS and have("avahi-browse"):
        for service_type in ("_localsend._tcp", "_wormcroc._tcp"):
            try:
                proc = subprocess.run(
                    ["avahi-browse", "-rt", "-p", service_type],
                    capture_output=True,
                    text=True,
                    timeout=browse_timeout,
                )
                stdout = proc.stdout or ""
            except (subprocess.TimeoutExpired, OSError):
                continue
            for line in stdout.splitlines():
                if not line.startswith("="):
                    continue
                cols = line.split(";")
                if len(cols) < 9:
                    continue
                name = cols[3].strip()
                host = cols[7].strip()
                port_raw = cols[8].strip()
                try:
                    port = int(port_raw)
                except ValueError:
                    port = None
                key = (service_type, f"{name}@{host}:{port}")
                if key in seen:
                    continue
                seen.add(key)
                devices.append(
                    {
                        "device_id": f"mdns:{service_type}:{name}",
                        "name": name or host,
                        "host": host,
                        "port": port,
                        "protocol": "mdns",
                        "source": "avahi-browse",
                        "trusted": False,
                        "metadata": {"service_type": service_type},
                    }
                )
    return devices


def discover_devices(timeout: float = 2.0) -> list[dict[str, Any]]:
    """Discover nearby devices via LocalSend UDP multicast and OS mDNS.

    Discovered devices are NEVER auto-trusted (``trusted`` is always ``False``).
    """
    half = max(0.2, float(timeout) / 2.0)
    results: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, Any]] = set()

    for dev in _discover_localsend_multicast(timeout=half) + _discover_mdns(timeout=half):
        dev["trusted"] = False
        dedup_key = (
            str(dev.get("name", "")),
            str(dev.get("host", "")),
            dev.get("port"),
        )
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        results.append(dev)
    return results


def adb_devices() -> list[dict[str, Any]]:
    """Return attached ADB devices and their authorization states."""
    if not have("adb"):
        return []
    try:
        proc = subprocess.run(
            ["adb", "devices", "-l"],
            capture_output=True,
            text=True,
            timeout=5.0,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []

    if proc.returncode != 0:
        return []

    devices: list[dict[str, Any]] = []
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial = parts[0]
        state = parts[1]
        meta: dict[str, str] = {}
        for token in parts[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                meta[k] = v
        devices.append(
            {
                "serial": serial,
                "state": state,
                "authorized": state == "device",
                "model": meta.get("model", ""),
                "product": meta.get("product", ""),
                "device": meta.get("device", ""),
                "transport_id": meta.get("transport_id", ""),
            }
        )
    return devices


def adb_transfer(
    serial: str,
    local_path: str,
    remote_path: str,
    direction: str = "push",
) -> dict[str, Any]:
    """Transfer a file to/from an authorized ADB device (``push`` or ``pull``)."""
    if direction not in ("push", "pull"):
        raise ValueError(f"direction must be 'push' or 'pull', got {direction!r}")
    if not serial or not serial.strip():
        raise ValueError("ADB device serial must not be empty")
    if not local_path or not remote_path:
        raise ValueError("local_path and remote_path must not be empty")
    if not have("adb"):
        raise RuntimeError("adb binary is not installed or not on PATH")

    attached = adb_devices()
    matched = next((d for d in attached if d["serial"] == serial), None)
    if matched is None:
        raise RuntimeError(f"ADB device {serial!r} is not connected")
    if not matched["authorized"]:
        raise RuntimeError(
            f"ADB device {serial!r} is not authorized (state={matched['state']!r}); "
            "accept the USB debugging prompt on the device"
        )

    if direction == "push":
        if not os.path.exists(local_path):
            raise FileNotFoundError(f"Local path does not exist: {local_path}")
        cmd = ["adb", "-s", serial, "push", local_path, remote_path]
    else:
        parent = os.path.dirname(os.path.abspath(local_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        cmd = ["adb", "-s", serial, "pull", remote_path, local_path]

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300.0)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "adb transfer failed").strip()
        raise RuntimeError(f"adb {direction} failed for {serial}: {err}")

    return {
        "ok": True,
        "serial": serial,
        "direction": direction,
        "local_path": local_path,
        "remote_path": remote_path,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def _parse_ifconfig(output: str) -> list[dict[str, Any]]:
    """Parse POSIX ``ifconfig`` output into structured interface records."""
    interfaces: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    header_re = re.compile(r"^([A-Za-z0-9_.:-]+):\s+flags=\d+<([^>]*)>")
    bsd_header_re = re.compile(r"^([A-Za-z0-9_.:-]+)\s+Link encap:")

    for line in output.splitlines():
        m = header_re.match(line) or bsd_header_re.match(line)
        if m:
            if current is not None:
                interfaces.append(current)
            name = m.group(1)
            flags = m.group(2).split(",") if m.lastindex and m.lastindex >= 2 else []
            current = {
                "name": name,
                "up": "UP" in flags or "RUNNING" in flags,
                "loopback": "LOOPBACK" in flags or name.startswith("lo"),
                "ipv4": [],
                "ipv6": [],
                "mac": None,
            }
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith("inet "):
            parts = stripped.split()
            if len(parts) >= 2:
                current["ipv4"].append(parts[1].split("/")[0])
        elif stripped.startswith("inet6 "):
            parts = stripped.split()
            if len(parts) >= 2:
                current["ipv6"].append(parts[1].split("%")[0].split("/")[0])
        elif stripped.startswith("ether "):
            parts = stripped.split()
            if len(parts) >= 2:
                current["mac"] = parts[1]
        elif stripped.startswith("status:"):
            status_val = stripped.split(":", 1)[1].strip().lower()
            if status_val == "inactive":
                current["up"] = False
            elif status_val == "active":
                current["up"] = True

    if current is not None:
        interfaces.append(current)
    return interfaces


def network_interfaces() -> list[dict[str, Any]]:
    """Inspect local network interfaces using standard OS tools."""
    if not WINDOWS and have("ip"):
        try:
            proc = subprocess.run(
                ["ip", "-j", "addr", "show"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw = json.loads(proc.stdout)
                out: list[dict[str, Any]] = []
                for item in raw:
                    flags = item.get("flags") or []
                    ipv4 = [
                        a["local"]
                        for a in item.get("addr_info", [])
                        if a.get("family") == "inet" and a.get("local")
                    ]
                    ipv6 = [
                        a["local"]
                        for a in item.get("addr_info", [])
                        if a.get("family") == "inet6" and a.get("local")
                    ]
                    out.append(
                        {
                            "name": item.get("ifname", ""),
                            "up": "UP" in flags,
                            "loopback": "LOOPBACK" in flags,
                            "ipv4": ipv4,
                            "ipv6": ipv6,
                            "mac": item.get("address"),
                        }
                    )
                return out
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass

    if not WINDOWS and have("ifconfig"):
        try:
            proc = subprocess.run(
                ["ifconfig"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return _parse_ifconfig(proc.stdout)
        except (OSError, subprocess.TimeoutExpired):
            pass

    # Portable stdlib fallback using socket.if_nameindex()
    if hasattr(socket, "if_nameindex"):
        try:
            return [
                {
                    "name": name,
                    "up": None,
                    "loopback": name.startswith("lo"),
                    "ipv4": [],
                    "ipv6": [],
                    "mac": None,
                }
                for _, name in socket.if_nameindex()
            ]
        except OSError:
            pass
    return []


def hotspot_status() -> dict[str, Any]:
    """Return an honest OS-specific local hotspot / Internet Sharing status."""
    plat = os_label()
    if plat == "macos":
        ifaces = network_interfaces()
        bridge = next((i for i in ifaces if i["name"] == "bridge100"), None)
        active = bool(bridge and bridge.get("up") and bridge.get("ipv4"))
        return {
            "supported": True,
            "active": active,
            "interface": "bridge100" if active else None,
            "ssid": None,
            "clients": None,
            "platform": plat,
            "note": (
                "macOS Internet Sharing / Personal Hotspot detected on bridge100"
                if active
                else "No active macOS bridge100 hotspot interface detected"
            ),
        }

    if plat == "linux":
        if have("nmcli"):
            try:
                proc = subprocess.run(
                    ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                )
                if proc.returncode == 0:
                    for line in proc.stdout.splitlines():
                        parts = line.split(":")
                        if len(parts) >= 3 and "hotspot" in parts[0].lower():
                            return {
                                "supported": True,
                                "active": True,
                                "interface": parts[2] or None,
                                "ssid": parts[0] or None,
                                "clients": None,
                                "platform": plat,
                                "note": "Active NetworkManager hotspot connection detected",
                            }
                    return {
                        "supported": True,
                        "active": False,
                        "interface": None,
                        "ssid": None,
                        "clients": None,
                        "platform": plat,
                        "note": "No active NetworkManager hotspot detected",
                    }
            except (OSError, subprocess.TimeoutExpired):
                pass
        return {
            "supported": False,
            "active": None,
            "interface": None,
            "ssid": None,
            "clients": None,
            "platform": plat,
            "note": "Hotspot inspection requires nmcli on Linux",
        }

    if plat == "windows" and have("netsh"):
        try:
            proc = subprocess.run(
                ["netsh", "wlan", "show", "hostednetwork"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            active = "Status                 : Started" in (proc.stdout or "")
            return {
                "supported": True,
                "active": active,
                "interface": None,
                "ssid": None,
                "clients": None,
                "platform": plat,
                "note": "Inspected via netsh wlan show hostednetwork",
            }
        except (OSError, subprocess.TimeoutExpired):
            pass

    return {
        "supported": False,
        "active": None,
        "interface": None,
        "ssid": None,
        "clients": None,
        "platform": plat,
        "note": f"Hotspot status inspection is not available on {plat} without elevated OS permissions",
    }


def _parse_host_port(target: str, default_port: int) -> tuple[str, int]:
    """Parse ``host:port`` or URL into ``(host, port)``."""
    if "://" in target:
        parsed = urllib.parse.urlparse(target)
        host = parsed.hostname or ""
        if parsed.port:
            port = parsed.port
        elif parsed.scheme in ("https", "wss"):
            port = 443
        else:
            port = 80
        return host, port
    if ":" in target:
        host, port_str = target.rsplit(":", 1)
        try:
            return host.strip("[]"), int(port_str)
        except ValueError:
            pass
    return target.strip("[]"), default_port


def _probe_tcp(host: str, port: int, timeout: float = 3.0) -> tuple[bool, float, str | None]:
    """Perform a TCP connect probe and return ``(reachable, latency_ms, error)``."""
    start = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            latency = round((time.monotonic() - start) * 1000.0, 2)
            return True, latency, None
    except OSError as exc:
        latency = round((time.monotonic() - start) * 1000.0, 2)
        return False, latency, str(exc)


def _probe_http(url: str, timeout: float = 3.0) -> tuple[bool, float, int | None, str | None]:
    """Perform an HTTP/HTTPS GET probe and return ``(reachable, latency_ms, status, error)``."""
    start = time.monotonic()
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "wormcroc-health/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            latency = round((time.monotonic() - start) * 1000.0, 2)
            return True, latency, getattr(resp, "status", 200), None
    except urllib.error.HTTPError as exc:
        # An HTTP 4xx/5xx still proves the relay HTTP endpoint is reachable.
        latency = round((time.monotonic() - start) * 1000.0, 2)
        return True, latency, exc.code, None
    except Exception as exc:
        latency = round((time.monotonic() - start) * 1000.0, 2)
        return False, latency, None, str(exc)


def check_relays(cfg: dict[str, Any] | None = None, timeout: float = 3.0) -> list[dict[str, Any]]:
    """Run TCP/HTTP health probes for configured croc, wormhole, and custom relays."""
    relays_cfg = (cfg or {}).get("relays", {}) if isinstance(cfg, dict) else {}
    if not isinstance(relays_cfg, dict):
        relays_cfg = {}

    croc_relay = (
        os.environ.get("WORMCROC_CROC_RELAY")
        or os.environ.get("CROC_RELAY")
        or relays_cfg.get("croc")
        or DEFAULT_CROC_RELAY
    )
    wormhole_mailbox = (
        os.environ.get("WORMCROC_WORMHOLE_RELAY")
        or relays_cfg.get("wormhole_mailbox")
        or DEFAULT_WORMHOLE_MAILBOX
    )
    wormhole_transit = (
        os.environ.get("WORMCROC_WORMHOLE_TRANSIT")
        or relays_cfg.get("wormhole_transit")
        or DEFAULT_WORMHOLE_TRANSIT
    )
    custom_relays = relays_cfg.get("custom") or []
    if isinstance(custom_relays, str):
        custom_relays = [c.strip() for c in custom_relays.split(",") if c.strip()]

    targets: list[tuple[str, str, int]] = [
        ("croc", str(croc_relay), 9009),
        ("wormhole_mailbox", str(wormhole_mailbox), 4000),
        ("wormhole_transit", str(wormhole_transit), 4001),
    ]
    for custom in custom_relays:
        if custom:
            targets.append(("custom", str(custom), 443))

    results: list[dict[str, Any]] = []
    for kind, target, default_port in targets:
        if target.startswith(("http://", "https://")):
            reachable, latency_ms, status_code, error = _probe_http(target, timeout=timeout)
            results.append(
                {
                    "kind": kind,
                    "target": target,
                    "probe_type": "http",
                    "reachable": reachable,
                    "latency_ms": latency_ms,
                    "status_code": status_code,
                    "error": error,
                }
            )
        else:
            host, port = _parse_host_port(target, default_port)
            if not host:
                results.append(
                    {
                        "kind": kind,
                        "target": target,
                        "probe_type": "tcp",
                        "reachable": False,
                        "latency_ms": 0.0,
                        "status_code": None,
                        "error": "invalid relay host",
                    }
                )
                continue
            reachable, latency_ms, error = _probe_tcp(host, port, timeout=timeout)
            results.append(
                {
                    "kind": kind,
                    "target": f"{host}:{port}",
                    "probe_type": "tcp",
                    "reachable": reachable,
                    "latency_ms": latency_ms,
                    "status_code": None,
                    "error": error,
                }
            )
    return results
