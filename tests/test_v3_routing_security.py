"""Tests for WORMCROC 3.0 routing, benchmark, security, and connectivity."""

from __future__ import annotations

import os
import sqlite3
import stat
import time
from pathlib import Path

import pytest

from wormcroc.adapters import AdapterRegistry
from wormcroc.benchmark import run_benchmark
from wormcroc.connectivity import check_relays, hotspot_status, network_interfaces
from wormcroc.routing import MultipathManager, NetworkMonitor, evaluate_routes
from wormcroc.security import (
    consume_invitation,
    create_invitation,
    is_trusted,
    load_or_create_identity,
    redact_secrets,
    revoke_device,
    revoke_invitation,
    trust_device,
    validate_destination_path,
    validate_invitation,
)
from wormcroc.store import Store


class TestRouting:
    def _mock_registry(self, monkeypatch, available_names: set[str]) -> AdapterRegistry:
        reg = AdapterRegistry(autodiscover=True)
        for adapter in reg.all():
            is_avail = adapter.name in available_names
            monkeypatch.setattr(adapter, "is_available", lambda a=is_avail: a)
        return reg

    def test_evaluate_routes_modes_and_constraints(self, monkeypatch):
        reg = self._mock_registry(monkeypatch, {"localsend", "croc", "wormhole", "fsend"})

        # LAN target_host + offline_only favors localsend
        d_lan = evaluate_routes(
            registry=reg,
            target_host="192.168.1.42",
            offline_only=True,
            mode="auto",
        )
        assert d_lan.engine == "localsend"
        assert d_lan.alternatives

        # require_resume favors croc or localsend (both support resume, wormhole does not)
        d_resume = evaluate_routes(
            registry=reg,
            target_host=None,
            require_resume=True,
            mode="auto",
        )
        assert d_resume.engine in {"croc", "localsend"}

        # manual mode selects preferred engine and warns on conflicts
        d_manual = evaluate_routes(
            registry=reg,
            mode="manual",
            preferred="wormhole",
            offline_only=True,
            require_resume=True,
        )
        assert d_manual.engine == "wormhole"
        assert len(d_manual.warnings) >= 2

    def test_multipath_manager(self):
        mp = MultipathManager()
        ifaces = mp.inspect_interfaces()
        assert isinstance(ifaces, list)
        health = mp.interface_health()
        assert "multipath_supported" in health
        sel = mp.select_interface(target_host="127.0.0.1")
        assert "interface" in sel
        assert "reason" in sel

    def test_network_monitor_failover_callback(self, monkeypatch):
        events: list[dict] = []
        checkpoints: list[dict] = []

        probe_state = {"ok": True}
        monkeypatch.setattr("wormcroc.routing._probe_tcp", lambda *a, **kw: probe_state["ok"])

        mon = NetworkMonitor(
            interval=0.2,
            relays=[("127.0.0.1", 9009)],
            gateway_host="127.0.0.1",
            gateway_port=53,
            on_failover=events.append,
            checkpoint_cb=checkpoints.append,
        )
        monkeypatch.setattr(
            mon._mp,
            "active_interfaces",
            lambda include_loopback=False: [{"name": "en0", "type": "wifi", "up": True}],
        )

        s1 = mon.check_once()
        assert s1["internet_reachable"] is True
        assert len(events) == 0

        # Drop connectivity -> triggers failover + checkpoint callbacks
        probe_state["ok"] = False
        s2 = mon.check_once()
        assert s2["internet_reachable"] is False
        assert len(events) == 1
        assert len(checkpoints) == 1
        assert events[0]["event"] == "path_dropped"
        assert mon.status()["failover_count"] == 1


class TestBenchmark:
    def test_run_benchmark_1mb_loopback_and_persistence(self, tmp_path):
        db_path = tmp_path / "bench.db"
        res = run_benchmark(
            engines=["localsend"],
            size_bytes=1024 * 1024,
            store=db_path,
        )
        assert res["size_bytes"] == 1024 * 1024
        assert res["disk"]["write_mbps"] > 0
        assert res["hashing"]["primary_mbps"] > 0
        assert res["hashing"]["sha256_mbps"] > 0
        ls = res["engines"]["localsend"]
        assert ls["available"] is True
        assert ls["status"] == "measured"
        assert ls["throughput_mbps"] > 0
        assert res["stored_at"] == str(db_path)

        with sqlite3.connect(db_path) as conn:
            rows = conn.execute("SELECT * FROM benchmark_results").fetchall()
            assert len(rows) >= 1


class TestSecurity:
    def test_device_identity_0600_perms(self, tmp_path):
        id_file = tmp_path / "sec" / "identity.json"
        ident = load_or_create_identity(path=id_file, device_name="test-node")
        assert ident["device_id"].startswith("wc-")
        assert ident["device_name"] == "test-node"
        assert id_file.is_file()
        if os.name != "nt":
            assert stat.S_IMODE(id_file.stat().st_mode) == 0o600

        # Reloading returns the exact same identity
        ident2 = load_or_create_identity(path=id_file)
        assert ident2["device_id"] == ident["device_id"]
        assert ident2["secret_key"] == ident["secret_key"]

    def test_trust_and_revoke_device(self, tmp_path):
        with Store(tmp_path / "sec.db") as store:
            trust_device("dev-1", "fp-abc", device_name="peer-a", store=store)
            assert is_trusted("dev-1", public_fingerprint="fp-abc", store=store) is True
            assert is_trusted("dev-1", public_fingerprint="wrong", store=store) is False

            assert revoke_device("dev-1", store=store) is True
            assert is_trusted("dev-1", store=store) is False
            assert revoke_device("dev-1", store=store) is False

    def test_expiring_single_use_invitations(self, tmp_path, monkeypatch):
        with Store(tmp_path / "inv.db") as store:
            # Valid + single-use replay rejection
            inv = create_invitation("sender-1", recipient_device_id="recv-1", ttl_seconds=60, store=store)
            v = validate_invitation(inv["token"], recipient_device_id="recv-1", store=store)
            assert v["valid"] is True

            c1 = consume_invitation(inv["token"], recipient_device_id="recv-1", store=store)
            assert c1["consumed"] is True

            # Replay must fail
            c2 = consume_invitation(inv["token"], recipient_device_id="recv-1", store=store)
            assert c2["consumed"] is False
            assert "consumed" in c2["reason"]

            # Expired invitation rejected
            inv_exp = create_invitation("sender-1", ttl_seconds=5, store=store)
            future = inv_exp["expires_at"] + 10.0
            monkeypatch.setattr("wormcroc.security.time.time", lambda: future)
            c_exp = consume_invitation(inv_exp["token"], store=store)
            assert c_exp["consumed"] is False
            assert "expired" in c_exp["reason"]

            monkeypatch.undo()

            # Revoked invitation rejected
            inv_rev = create_invitation("sender-1", ttl_seconds=60, store=store)
            assert revoke_invitation(inv_rev["invitation_id"], store=store) is True
            c_rev = consume_invitation(inv_rev["token"], store=store)
            assert c_rev["consumed"] is False
            assert "revoked" in c_rev["reason"]

    def test_redact_secrets_and_validate_destination_path(self, tmp_path):
        raw = "Authorization: Bearer super_secret_token_12345 CROC_SECRET=my-pass https://user:pw@example.com/path"
        redacted = redact_secrets(raw)
        assert "super_secret_token_12345" not in redacted
        assert "my-pass" not in redacted
        assert "pw@" not in redacted

        safe = validate_destination_path(tmp_path, "nested/ok.txt")
        assert safe == tmp_path.resolve() / "nested" / "ok.txt"

        for bad in ("../evil", "a/../../evil", "/etc/passwd", ""):
            with pytest.raises(ValueError):
                validate_destination_path(tmp_path, bad)


class TestConnectivity:
    def test_network_interfaces_hotspot_and_relays(self, monkeypatch):
        ifaces = network_interfaces()
        assert isinstance(ifaces, list)
        assert len(ifaces) >= 1

        hs = hotspot_status()
        assert isinstance(hs, dict)
        assert "active" in hs
        assert "platform" in hs

        # Avoid external network calls in unit tests by mocking TCP/HTTP probes
        monkeypatch.setattr("wormcroc.connectivity._probe_tcp", lambda h, p, timeout=3.0: (False, 1.2, "mocked"))
        monkeypatch.setattr("wormcroc.connectivity._probe_http", lambda u, timeout=3.0: (True, 2.5, 200, None))
        relays = check_relays(cfg={"relays": {"custom": ["http://127.0.0.1:8080"]}}, timeout=0.5)
        assert len(relays) >= 4
        custom = [r for r in relays if r["kind"] == "custom"]
        assert len(custom) == 1
        assert custom[0]["reachable"] is True
