"""Persistent configuration management for wormcroc."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from .utils import IS_TERMUX, WINDOWS

DEFAULT_CONFIG: dict[str, Any] = {
    "preferred_engine": "ask",
    "default_receive_dir": "",
    "qr_export_dir": "",
    "qr_auto": True,
    "qr_format": "svg",
    "qr_mode": "uri",
    "landing_url": "",
    "overwrite_policy": "rename",
    "custom_code_prompt": True,
    "shortlink": {
        "provider": "none",
        "endpoint": "",
        "api_key": "",
        "domain": "",
        "auto": False,
    },
    "mirrors": [
        "https://raw.githubusercontent.com/Bvesroy/wormcroc/main",
        "https://gitlab.com/Bvesroy/wormcroc/-/raw/main",
    ],
}

_ENUM_VALIDATORS: dict[str, tuple[str, ...]] = {
    "preferred_engine": ("ask", "croc", "wormhole"),
    "qr_format": ("svg", "png", "both"),
    "qr_mode": ("uri", "https", "raw"),
    "overwrite_policy": ("rename", "ask", "overwrite", "skip"),
    "shortlink.provider": ("none", "shlink", "yourls"),
}


def config_path() -> Path:
    """Return the path to the wormcroc JSON configuration file."""
    override = os.environ.get("WORMCROC_CONFIG", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    if WINDOWS:
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "wormcroc" / "config.json"
    return Path.home() / ".config" / "wormcroc" / "config.json"


def default_downloads_dir() -> str:
    """Return the best default downloads directory for the current platform."""
    if IS_TERMUX:
        termux_dl = os.path.expanduser("~/storage/shared/Download")
        if os.path.isdir(termux_dl):
            return termux_dl
    downloads = os.path.expanduser("~/Downloads")
    if os.path.isdir(downloads):
        return downloads
    return os.path.expanduser("~")


def default_qr_dir() -> str:
    """Return the default directory for exported QR code SVG/PNG files."""
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return os.path.join(base, "wormcroc", "qr")
    return os.path.expanduser("~/.local/share/wormcroc/qr")


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge *override* into a copy of *base*."""
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config() -> dict[str, Any]:
    """Load configuration from disk, filling in any missing defaults."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    path = config_path()
    if not path.is_file():
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return _deep_merge(cfg, raw)
    except Exception:
        pass
    return cfg


def save_config(cfg: dict[str, Any]) -> Path:
    """Persist *cfg* as formatted JSON to ``config_path()``."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return path


def reset_config() -> dict[str, Any]:
    """Reset configuration to ``DEFAULT_CONFIG`` and save to disk."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    save_config(cfg)
    return cfg


def _resolve_dotted(cfg: dict[str, Any], key: str) -> tuple[dict[str, Any], str]:
    """Walk *cfg* along a dotted *key* and return ``(parent_dict, leaf_key)``."""
    parts = [p for p in key.split(".") if p]
    if not parts:
        raise KeyError("empty configuration key")
    cur: Any = cfg
    for part in parts[:-1]:
        if not isinstance(cur, dict) or part not in cur:
            raise KeyError(f"unknown configuration key: {key}")
        cur = cur[part]
    leaf = parts[-1]
    if not isinstance(cur, dict) or leaf not in cur:
        raise KeyError(f"unknown configuration key: {key}")
    return cur, leaf


def get_config_value(key: str, cfg: dict[str, Any] | None = None) -> Any:
    """Get a configuration value by dotted key (e.g. ``shortlink.provider``)."""
    data = cfg if cfg is not None else load_config()
    parent, leaf = _resolve_dotted(data, key)
    return parent[leaf]


def _coerce_value(key: str, raw: Any, current: Any) -> Any:
    """Coerce a CLI string value to match the expected type of *current*."""
    if not isinstance(raw, str):
        return raw
    s = raw.strip()
    if isinstance(current, bool):
        low = s.lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"expected boolean for '{key}', got {raw!r}")
    if isinstance(current, list):
        if s.startswith("["):
            parsed = json.loads(s)
            if not isinstance(parsed, list):
                raise ValueError(f"expected JSON list for '{key}'")
            return parsed
        return [item.strip() for item in s.split(",") if item.strip()]
    if isinstance(current, int):
        return int(s)
    return s


def set_config_value(key: str, value: Any, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Set a configuration value by dotted key, validate it, and save to disk."""
    data = copy.deepcopy(cfg) if cfg is not None else load_config()
    parent, leaf = _resolve_dotted(data, key)
    coerced = _coerce_value(key, value, parent[leaf])
    allowed = _ENUM_VALIDATORS.get(key)
    if allowed and coerced not in allowed:
        raise ValueError(
            f"invalid value {coerced!r} for '{key}'; expected one of: {', '.join(allowed)}"
        )
    parent[leaf] = coerced
    save_config(data)
    return data
