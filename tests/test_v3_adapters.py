"""Tests for WORMCROC 3.0 engine adapters, registry, and LocalSend v2 loopback."""

from __future__ import annotations

import hashlib
import http.client
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from wormcroc.adapters import (
    AdapterRegistry,
    Capability,
    CrocAdapter,
    FilePizzaAdapter,
    FsendAdapter,
    LightningAdapter,
    LocalSendAdapter,
    SyncthingAdapter,
    WormholeAdapter,
    get_default_registry,
)
from wormcroc.adapters.localsend import start_receive_server


class TestAdapterRegistry:
    def test_discovery_and_kinds(self):
        reg = get_default_registry()
        names = {a.name for a in reg.all()}
        assert {
            "localsend",
            "lightning",
            "fsend",
            "croc",
            "wormhole",
            "syncthing",
            "filepizza",
        }.issubset(names)

        transfer_names = {a.name for a in reg.by_kind("transfer")}
        assert {"localsend", "lightning", "fsend", "croc", "wormhole"}.issubset(transfer_names)
        assert "syncthing" not in transfer_names
        assert "filepizza" not in transfer_names

        assert [a.name for a in reg.by_kind("sync")] == ["syncthing"]
        assert [a.name for a in reg.by_kind("gateway")] == ["filepizza"]
        assert reg.get("localsend") is not None
        assert reg.get("nonexistent") is None

    def test_capability_matrix_and_formatting(self):
        reg = AdapterRegistry(autodiscover=True)
        matrix = reg.capability_matrix()
        assert len(matrix) >= 7
        for row in matrix:
            assert {"name", "kind", "license", "available", "capabilities", "security_contract"} <= set(row.keys())
            assert isinstance(row["capabilities"], list)
            assert isinstance(row["security_contract"], dict)

        table = reg.format_capability_matrix()
        assert "ENGINE" in table
        assert "localsend" in table
        assert "croc" in table

        empty_reg = AdapterRegistry(autodiscover=False)
        assert empty_reg.format_capability_matrix() == "(no adapters registered)"

    def test_transfer_engines_excludes_sync_and_gateway(self, monkeypatch):
        reg = get_default_registry()
        for adapter in reg.all():
            monkeypatch.setattr(adapter, "is_available", lambda: True)
        engines = reg.transfer_engines(only_available=True)
        kinds = {a.kind for a in engines}
        assert kinds == {"transfer"}


class TestCrocAndWormholeAdapters:
    def test_croc_version_detection_and_env_secret(self, monkeypatch):
        adapter = CrocAdapter()
        monkeypatch.setattr("wormcroc.adapters.croc.have", lambda name: name == "croc")

        monkeypatch.setattr(
            "wormcroc.adapters.croc.subprocess.run",
            lambda *a, **kw: SimpleNamespace(stdout="croc version v11.7.2-abcdef\n", stderr="", returncode=0),
        )
        assert adapter.version() == "croc version v11.7.2-abcdef"
        assert adapter.version_tuple() == (11, 7, 2)
        assert adapter.uses_env_secret() is True

        monkeypatch.setattr(
            "wormcroc.adapters.croc.subprocess.run",
            lambda *a, **kw: SimpleNamespace(stdout="croc version v10.2.4\n", stderr="", returncode=0),
        )
        assert adapter.version_tuple() == (10, 2, 4)
        assert adapter.uses_env_secret() is False

    def test_wormhole_version_detection(self, monkeypatch):
        adapter = WormholeAdapter()
        monkeypatch.setattr("wormcroc.adapters.wormhole.have", lambda name: name == "wormhole")
        monkeypatch.setattr(
            "wormcroc.adapters.wormhole.subprocess.run",
            lambda *a, **kw: SimpleNamespace(stdout="magic-wormhole 0.14.0\n", stderr="", returncode=0),
        )
        assert adapter.version() == "magic-wormhole 0.14.0"
        health = adapter.probe_health()
        assert health["ok"] is True
        assert health["version"] == "magic-wormhole 0.14.0"

        monkeypatch.setattr("wormcroc.adapters.wormhole.have", lambda name: False)
        assert adapter.version() is None


class TestFsendAndLightningAdapters:
    def test_fsend_quic_send_deprecation_detection(self, monkeypatch, tmp_path):
        adapter = FsendAdapter()
        monkeypatch.setattr(
            "wormcroc.adapters.fsend.have",
            lambda name: name == "quic-send",
        )
        assert adapter.is_available() is False
        assert adapter.has_archived_quic_send() is True
        health = adapter.probe_health()
        assert health["ok"] is False
        assert health["archived_quic_send_detected"] is True
        assert any("quic-send" in w for w in health["warnings"])

        f = tmp_path / "sample.bin"
        f.write_bytes(b"abc")
        res = adapter.send(f)
        assert res.ok is False
        assert "deprecated" in res.error.lower()

    def test_lightning_adapter_capabilities_and_send(self, monkeypatch, tmp_path):
        adapter = LightningAdapter()
        assert Capability.QUIC in adapter.capabilities()
        assert "BLAKE3" in adapter.security_contract().integrity

        monkeypatch.setattr("wormcroc.adapters.lightning.have", lambda name: False)
        assert adapter.is_available() is False
        assert adapter.version() is None

        monkeypatch.setattr(
            "wormcroc.adapters.lightning.have",
            lambda name: name == "lightning-p2p",
        )
        monkeypatch.setattr(
            "wormcroc.adapters.lightning.subprocess.run",
            lambda cmd, **kw: SimpleNamespace(stdout="lightning-p2p 0.3.1\n", stderr="", returncode=0),
        )
        assert adapter.is_available() is True
        assert adapter.version() == "lightning-p2p 0.3.1"
        assert adapter.probe_health()["binary"] == "lightning-p2p"

        # Text mode rejected
        res_text = adapter.send([], text="hello")
        assert res_text.ok is False

        # Successful file send via mocked subprocess
        sample = tmp_path / "payload.dat"
        sample.write_bytes(b"lightning-payload")
        res_file = adapter.send(sample)
        assert res_file.ok is True
        assert res_file.bytes_transferred == len(b"lightning-payload")


class TestSyncthingAndFilePizzaAdapters:
    def test_syncthing_refuses_oneshot_send_and_receive(self, tmp_path):
        adapter = SyncthingAdapter()
        assert adapter.kind == "sync"
        send_res = adapter.send(tmp_path)
        recv_res = adapter.receive("1-alpha-beta", out_dir=tmp_path)
        assert send_res.ok is False
        assert "sync" in send_res.error.lower()
        assert recv_res.ok is False
        assert "sync" in recv_res.error.lower()

    def test_filepizza_gateway_probe(self, monkeypatch):
        class _OkHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

        httpd = HTTPServer(("127.0.0.1", 0), _OkHandler)
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            host, port = httpd.server_address[:2]
            adapter = FilePizzaAdapter()
            monkeypatch.setattr("wormcroc.adapters.filepizza.have", lambda _: False)
            health = adapter.probe_health(url=f"http://{host}:{port}")
            assert health["ok"] is True
            assert health["gateway_reachable"] is True
            assert health["status_code"] == 200
        finally:
            httpd.shutdown()
            httpd.server_close()
            t.join(timeout=2.0)

        # Unreachable gateway
        adapter = FilePizzaAdapter()
        monkeypatch.setattr("wormcroc.adapters.filepizza.have", lambda _: False)
        dead = adapter.probe_health(url="http://127.0.0.1:1")
        assert dead["gateway_reachable"] is False
        assert dead["ok"] is False


class TestLocalSendLoopback:
    def test_localsend_loopback_transfer_and_sha256(self, tmp_path):
        src_dir = tmp_path / "src"
        out_dir = tmp_path / "out"
        src_dir.mkdir()
        out_dir.mkdir()

        payload = b"WORMCROC-3.0-LOCALSEND-PAYLOAD-" * 2048
        src_file = src_dir / "artifact.bin"
        src_file.write_bytes(payload)
        expected_sha = hashlib.sha256(payload).hexdigest()

        adapter = LocalSendAdapter()
        with start_receive_server(out_dir, host="127.0.0.1", port=0, max_files=1) as srv:
            res = adapter.send(src_file, target_host=srv.host, target_port=srv.port, timeout=10.0)
            assert res.ok is True, res.error
            assert res.bytes_transferred == len(payload)
            assert srv.wait(timeout=5.0) is True
            assert len(srv.received_files) == 1
            rec = srv.received_files[0]
            assert rec["sha256"] == expected_sha
            recv_path = Path(rec["path"])
            assert recv_path.is_file()
            assert hashlib.sha256(recv_path.read_bytes()).hexdigest() == expected_sha

    def test_localsend_rejects_path_traversal_with_4xx(self, tmp_path):
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        adapter = LocalSendAdapter()

        with start_receive_server(out_dir, host="127.0.0.1", port=0) as srv:
            prep = adapter.prepare_upload(
                srv.host,
                srv.port,
                {
                    "bad": {
                        "id": "bad",
                        "fileName": "../evil",
                        "size": 4,
                        "fileType": "application/octet-stream",
                    }
                },
            )
            session_id = prep["sessionId"]
            token = prep["files"]["bad"]

            qs = urllib.parse.urlencode({"sessionId": session_id, "fileId": "bad", "token": token})
            conn = http.client.HTTPConnection(srv.host, srv.port, timeout=5.0)
            try:
                conn.request(
                    "POST",
                    f"/api/localsend/v2/upload?{qs}",
                    body=b"evil",
                    headers={
                        "Content-Type": "application/octet-stream",
                        "Content-Length": "4",
                    },
                )
                resp = conn.getresponse()
                body = json.loads(resp.read().decode("utf-8"))
                assert 400 <= resp.status < 500
                assert "error" in body
            finally:
                conn.close()

            assert not (tmp_path / "evil").exists()
