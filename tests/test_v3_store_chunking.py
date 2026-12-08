"""Tests for WORMCROC 3.0 SQLite Store and streaming chunking/integrity."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import time
from pathlib import Path

import pytest

from wormcroc.chunking import (
    CONFLICT_POLICIES,
    AdaptiveParallelismController,
    ChunkManifest,
    ChunkVerifier,
    iter_file_chunks,
    resolve_file_conflict,
    verify_file,
)
from wormcroc.store import Store


class TestStore:
    def test_wal_mode_integrity_and_schema(self, tmp_path):
        db_path = tmp_path / "wormcroc.db"
        with Store(db_path) as store:
            mode = store.query_one("PRAGMA journal_mode")
            assert mode is not None
            assert str(list(mode.values())[0]).lower() == "wal"

            assert store.integrity_check() is True
            assert store.schema_version() >= 1

            tables = {
                row["name"]
                for row in store.query_all(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            expected = {
                "schema_version",
                "transfers",
                "transfer_chunks",
                "transfer_history",
                "devices",
                "invitations",
                "network_routes",
                "benchmark_results",
                "events",
            }
            assert expected <= tables

    def test_transfer_and_chunk_lifecycle(self, tmp_path):
        with Store(tmp_path / "store.db") as store:
            tr = store.create_transfer(
                direction="send",
                engine="localsend",
                code="127.0.0.1:53317",
                state="pending",
                priority=1,
                source_path="/tmp/a.bin",
                total_bytes=1024,
                metadata={"note": "test"},
            )
            tid = tr["id"]
            assert tr["state"] == "pending"

            updated = store.update_transfer_state(
                tid,
                "running",
                transferred_bytes=512,
            )
            assert updated is not None
            assert updated["state"] == "running"
            assert updated["transferred_bytes"] == 512

            c0 = store.upsert_chunk(
                tid,
                0,
                file_key="a.bin",
                offset_bytes=0,
                size_bytes=512,
                hash_alg="sha256",
                chunk_hash="aaa",
                state="verified",
            )
            assert c0["state"] == "verified"

            c1 = store.upsert_chunk(
                tid,
                1,
                file_key="a.bin",
                offset_bytes=512,
                size_bytes=512,
                hash_alg="sha256",
                chunk_hash="bbb",
                state="pending",
                increment_attempts=True,
            )
            assert c1["attempts"] == 1

            pending = store.get_pending_chunks(tid, file_key="a.bin")
            assert [c["chunk_index"] for c in pending] == [1]

            done = store.update_transfer_state(tid, "completed", transferred_bytes=1024)
            assert done is not None
            assert done["completed_at"] is not None

    def test_history_search_export_and_cleanup(self, tmp_path):
        with Store(tmp_path / "hist.db") as store:
            store.record_history(
                transfer_id="tx-1",
                direction="send",
                engine="croc",
                peer="laptop",
                filename="report.pdf",
                size_bytes=2048,
                status="completed",
                sha256="deadbeef",
                duration_seconds=0.5,
            )
            store.record_history(
                transfer_id="tx-2",
                direction="receive",
                engine="localsend",
                peer="phone",
                filename="photo.jpg",
                size_bytes=4096,
                status="failed",
            )

            hits = store.search_history("report")
            assert len(hits) == 1
            assert hits[0]["transfer_id"] == "tx-1"

            only_failed = store.search_history(status="failed")
            assert len(only_failed) == 1
            assert only_failed[0]["filename"] == "photo.jpg"

            exported_json = json.loads(store.export_history("json"))
            assert len(exported_json) == 2

            exported_csv = store.export_history("csv")
            rows = list(csv.DictReader(io.StringIO(exported_csv)))
            assert len(rows) == 2

            # Age one record 100 days into the past and clean up > 90 days
            old_ts = time.time() - (100 * 86400)
            with store.transaction() as conn:
                conn.execute(
                    "UPDATE transfer_history SET created_at = ? WHERE transfer_id = ?",
                    (old_ts, "tx-2"),
                )
            counts = store.cleanup_old_records(days=90)
            assert counts["transfer_history"] == 1
            remaining = store.search_history()
            assert len(remaining) == 1
            assert remaining[0]["transfer_id"] == "tx-1"


class TestChunkingAndIntegrity:
    def test_streaming_chunking_verify_and_reconstruct(self, tmp_path):
        src = tmp_path / "source.bin"
        payload = (b"0123456789ABCDEF" * 4096) + b"TAIL"  # > 64 KiB
        src.write_bytes(payload)

        chunks = list(iter_file_chunks(src, chunk_size=16384))
        assert len(chunks) == 5
        assert b"".join(data for _, data in chunks) == payload

        manifest = ChunkManifest.from_file(src, chunk_size=16384)
        assert manifest.file_size == len(payload)
        assert len(manifest.chunks) == 5

        v_ok = verify_file(
            src,
            expected_hash=manifest.file_digest,
            expected_alg=manifest.algorithm,
            expected_sha256=manifest.file_sha256,
        )
        assert v_ok["verified"] is True

        # Create a .part file with chunk 2 corrupted
        part = tmp_path / "dest.bin.part"
        part.write_bytes(payload)
        with part.open("r+b") as fh:
            fh.seek(manifest.chunks[2].offset)
            fh.write(b"CORRUPT!" * 10)

        report = ChunkVerifier.verify_part_file(part, manifest)
        assert report.is_complete is False
        assert report.corrupted_chunks == [2]
        assert 2 not in report.valid_chunks

        # Reconstruct repairs only missing/corrupted chunks and atomically commits dest
        repaired_indices: list[int] = []

        def _provider(entry):
            repaired_indices.append(entry.index)
            return payload[entry.offset : entry.offset + entry.size]

        dest = tmp_path / "dest.bin"
        out = ChunkVerifier.reconstruct_file(manifest, dest, chunk_provider=_provider, part_path=part)
        assert out == dest
        assert dest.read_bytes() == payload
        assert not part.exists()
        assert repaired_indices == [2]

    def test_adaptive_parallelism_controller_bounded(self, monkeypatch):
        monkeypatch.setattr("wormcroc.chunking.os.cpu_count", lambda: 8)
        monkeypatch.setattr("wormcroc.chunking.available_ram_bytes", lambda: 64 * 1024 * 1024)

        # 64 MiB RAM * 0.25 = 16 MiB budget -> with 4 MiB chunks, ram_cap = 4
        high = AdaptiveParallelismController(profile="high", chunk_size=4 * 1024 * 1024)
        assert high.recommended_workers() == 4
        assert high.recommended_workers(requested=100) == 4

        cons = AdaptiveParallelismController(profile="conservative", chunk_size=4 * 1024 * 1024)
        assert cons.recommended_workers() == 2

        bal = AdaptiveParallelismController(profile="balanced", chunk_size=4 * 1024 * 1024)
        assert 1 <= bal.recommended_workers() <= 4
        with bal.executor() as ex:
            assert ex._max_workers == bal.recommended_workers()

    def test_all_seven_conflict_policies(self, tmp_path):
        assert len(CONFLICT_POLICIES) == 7
        src = tmp_path / "src.txt"
        src.write_text("identical content", encoding="utf-8")
        src_info = verify_file(src)

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()
        existing = dest_dir / "file.txt"
        existing.write_text("identical content", encoding="utf-8")

        assert resolve_file_conflict(dest_dir, "file.txt", "skip").action == "skip"
        assert resolve_file_conflict(dest_dir, "file.txt", "replace").action == "replace"

        r_rename = resolve_file_conflict(dest_dir, "file.txt", "rename")
        assert r_rename.action == "rename"
        assert r_rename.target_path.name == "file (1).txt"

        r_keep = resolve_file_conflict(dest_dir, "file.txt", "keep_both")
        assert r_keep.action == "rename"
        assert r_keep.target_path != existing

        r_cmp_same = resolve_file_conflict(
            dest_dir,
            "file.txt",
            "compare_hash",
            source_hash=src_info["digest"],
            source_alg=src_info["algorithm"],
            source_size=src_info["size_bytes"],
        )
        assert r_cmp_same.action == "identical"
        assert r_cmp_same.identical is True

        r_ident_diff = resolve_file_conflict(
            dest_dir,
            "file.txt",
            "detect_identical",
            source_hash="0" * 64,
            source_alg=src_info["algorithm"],
            source_size=src_info["size_bytes"],
        )
        assert r_ident_diff.action == "rename"
        assert r_ident_diff.identical is False

        # resume_partial with existing .part file
        part_target = dest_dir / "partial.bin"
        Path(f"{part_target}.part").write_bytes(b"123")
        r_resume = resolve_file_conflict(dest_dir, "partial.bin", "resume_partial")
        assert r_resume.action == "resume"
        assert r_resume.part_path == Path(f"{part_target}.part")
