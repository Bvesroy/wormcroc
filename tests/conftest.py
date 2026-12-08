"""Shared pytest fixtures for wormcroc 2.0 test suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Ensure the repository root is importable without requiring `pip install -e .`
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    """Point WORMCROC_CONFIG and HOME-related dirs to a clean temporary directory."""
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_file = cfg_dir / "config.json"
    monkeypatch.setenv("WORMCROC_CONFIG", str(cfg_file))
    # Clear shortlink env overrides so tests start from a clean slate
    for var in (
        "WORMCROC_SHORTLINK_PROVIDER",
        "WORMCROC_SHORTLINK_ENDPOINT",
        "WORMCROC_SHORTLINK_TOKEN",
        "WORMCROC_SHORTLINK_DOMAIN",
        "WORMCROC_MIRROR_URL",
    ):
        monkeypatch.delenv(var, raising=False)
    return cfg_file


@pytest.fixture
def sample_tree(tmp_path):
    """Create a directory tree with spaces and special characters for path/zip tests."""
    root = tmp_path / "My Folder (test) [v1]"
    root.mkdir(parents=True)
    f1 = root / "hello world.txt"
    f1.write_text("hello from wormcroc\n", encoding="utf-8")
    sub = root / "sub & dir"
    sub.mkdir()
    f2 = sub / "data[1].bin"
    f2.write_bytes(b"\x00\x01\x02\x03wormcroc")
    return {"root": root, "f1": f1, "sub": sub, "f2": f2}
