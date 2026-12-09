"""Tests for WORMCROC 3.0 TransferQueue, ScheduleManager, DaemonService, and CLI."""

from __future__ import annotations

import http.client
import json
import os
import stat
import time
from pathlib import Path

import pytest

from wormcroc import cli
from wormcroc.daemon import DaemonService
from wormcroc.queue_mgr import Priority, ScheduleManager, TransferQueue
from wormcroc.store import Store
import wormcroc.store as store_mod


class TestTransferQueueAndSchedules:
    def test_priority_ordering(self, tmp_path):
        with Store(tmp_path / "q.db") as store:
            q = TransferQueue(store=store)
            q.enqueue("low.bin", priority=Priority.LOW)
            q.enqueue("normal.bin", priority=Priority.NORMAL)
            q.enqueue("high.bin", priority=Priority.HIGH)
            q.enqueue("critical.bin", priority=Priority.CRITICAL)

            order: list[str] = []
            while True:
                nxt = q.next_pending()
                if nxt is None:
                    break
                order.append(nxt["source_path"])
                q.mark_completed(nxt["id"])

            assert order == ["critical.bin", "high.bin", "normal.bin", "low.bin"]

    def test_pause_resume_cancel_retry(self, tmp_path):
        with Store(tmp_path / "q2.db") as store:
            q = TransferQueue(store=store)
            t = q.enqueue("file.bin", engine="localsend")
            tid = t["id"]

            assert q.pause(tid)["state"] == "paused"
            assert q.next_pending() is None

            assert q.resume(tid)["state"] == "pending"
            assert q.next_pending()["id"] == tid

            assert q.cancel(tid)["state"] == "cancelled"
            retried = q.retry(tid)
            assert retried["state"] == "pending"

    def test_multi_recipient_fanout(self, tmp_path):
        with Store(tmp_path / "fanout.db") as store:
            q = TransferQueue(store=store)
            res = q.enqueue_multi_recipient(
                "bundle.tar.gz",
                ["alice", "bob", "carol"],
                engine="croc",
                priority="high",
            )
            gid = res["group_id"]
            assert res["total_recipients"] == 3

            # Fail bob, complete alice
            status = q.get_multi_recipient_status(gid)
            alice_id = status["recipients"]["alice"]["transfer_id"]
            bob_id = status["recipients"]["bob"]["transfer_id"]
            q.mark_completed(alice_id)
            q.mark_failed(bob_id, error="timeout")

            status2 = q.get_multi_recipient_status(gid)
            assert status2["counts"]["completed"] == 1
            assert status2["counts"]["failed"] == 1
            assert status2["counts"]["pending"] == 1

            # Retry bob independently
            q.retry_recipient(gid, "bob")
            status3 = q.get_multi_recipient_status(gid)
            assert status3["recipients"]["bob"]["state"] == "pending"

    def test_schedule_manager_evaluate_due(self, tmp_path):
        with Store(tmp_path / "sched.db") as store:
            sm = ScheduleManager(store=store)
            t0 = 1_700_000_000.0
            s1 = sm.add_schedule(
                {"source_path": "a.bin", "engine": "localsend"},
                every_seconds=60,
                when_device="phone",
                when_network="en0",
                now=t0,
            )

            # Not due yet
            assert sm.evaluate_due(now=t0 + 10, available_devices=["phone"], active_networks=["en0"]) == []
            # Due, but missing device
            assert sm.evaluate_due(now=t0 + 61, available_devices=[], active_networks=["en0"]) == []
            # Due and conditions met
            due = sm.evaluate_due(now=t0 + 61, available_devices=["phone"], active_networks=["en0"])
            assert len(due) == 1
            assert due[0]["schedule_id"] == s1["id"]
            assert due[0]["source_path"] == "a.bin"


class TestDaemonServiceHTTP:
    def test_http_api_bearer_auth_and_0600_token(self, tmp_path):
        with Store(tmp_path / "daemon.db") as store:
            q = TransferQueue(store=store)
            q.enqueue("item.txt", engine="localsend")
            token_file = tmp_path / "daemon.token"
            sock_file = tmp_path / "daemon.sock"
            pid_file = tmp_path / "daemon.pid"

            svc = DaemonService(
                queue=q,
                store=store,
                sock_path=sock_file,
                token_path=token_file,
                pid_path=pid_file,
                http_host="127.0.0.1",
                http_port=0,
                enable_unix_socket=False,
                enable_http=True,
                notifications=False,
            )
            assert token_file.is_file()
            if os.name != "nt":
                assert stat.S_IMODE(token_file.stat().st_mode) == 0o600

            svc.start_servers()
            try:
                port = svc.bound_http_port
                assert port is not None

                for path in ("/v1/health", "/v1/queue"):
                    # 401 without bearer token
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
                    try:
                        conn.request("GET", path)
                        resp = conn.getresponse()
                        resp.read()
                        assert resp.status == 401
                    finally:
                        conn.close()

                    # 200 with bearer token
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
                    try:
                        conn.request(
                            "GET",
                            path,
                            headers={"Authorization": f"Bearer {svc.token}"},
                        )
                        resp = conn.getresponse()
                        data = json.loads(resp.read().decode("utf-8"))
                        assert resp.status == 200
                        if path == "/v1/health":
                            assert data["ok"] is True
                        else:
                            assert len(data["queue"]) == 1
                    finally:
                        conn.close()
            finally:
                svc.stop()


class TestCLISubcommands:
    @pytest.fixture
    def isolated_db(self, tmp_path, monkeypatch, isolated_config):
        db_file = tmp_path / "cli_test.db"
        monkeypatch.setenv("WORMCROC_DB", str(db_file))
        monkeypatch.setattr(store_mod, "_DEFAULT_STORE", None)
        yield db_file
        if store_mod._DEFAULT_STORE is not None:
            store_mod._DEFAULT_STORE.close()
            store_mod._DEFAULT_STORE = None

    def test_engines_and_doctor(self, capsys, isolated_db):
        rc = cli.main(["engines", "--json"])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert isinstance(out, list)
        assert any(row["name"] == "localsend" for row in out)

        rc_doc = cli.main(["doctor", "--engines", "--no-net"])
        assert rc_doc == 0
        doc_out = capsys.readouterr().out
        assert "localsend" in doc_out.lower()

    def test_verify_json(self, tmp_path, capsys, isolated_db):
        sample = tmp_path / "verify_me.bin"
        sample.write_bytes(b"wormcroc-3.0-verify-payload")
        rc = cli.main(["verify", str(sample), "--json"])
        assert rc == 0
        data = json.loads(capsys.readouterr().out)
        assert data["size_bytes"] == len(b"wormcroc-3.0-verify-payload")
        assert len(data["sha256"]) == 64

    def test_history_devices_and_queue(self, capsys, isolated_db):
        with Store(isolated_db) as s:
            s.record_history(
                transfer_id="tx-cli-1",
                direction="send",
                engine="localsend",
                peer="peer-x",
                filename="cli_doc.txt",
                size_bytes=128,
                status="completed",
            )
            q = TransferQueue(store=s)
            q.enqueue("queued.bin", engine="croc", priority="high")

        assert cli.main(["history"]) == 0
        assert "cli_doc.txt" in capsys.readouterr().out

        assert cli.main(["devices"]) == 0
        capsys.readouterr()

        assert cli.main(["queue"]) == 0
        assert "queued.bin" in capsys.readouterr().out

    def test_benchmark_1mb_json(self, capsys, isolated_db):
        rc = cli.main(["benchmark", "--size", "1MB", "--json"])
        assert rc == 0
        data = json.loads(capsys.readouterr().out)
        assert data["size_bytes"] == 1024 * 1024
        assert data["disk"]["write_mbps"] > 0
        assert data["hashing"]["primary_mbps"] > 0
        assert data["hashing"]["sha256_mbps"] > 0

