# -*- coding: utf-8 -*-
"""
Optional URL shortener integration (Shlink & YOURLS) for wormcroc.

Only croc browser URLs (`https://getcroc.com/?code=...`) are eligible for
shortening. Magic-wormhole codes are never sent to external shorteners.
"""

from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .config import load_config


@dataclass
class ShortLinkResult:
    """Result of attempting to create a short link for a transfer code."""

    url: str
    shortened: bool
    provider: str
    canonical_url: str | None
    error: str | None = None


def canonical_url(code: str, engine: str) -> str | None:
    """Return the canonical browser-receiving URL for `engine`, or None."""
    if engine == "croc":
        return f"https://getcroc.com/?code={code}"
    return None


def _sanitize_error(exc: Exception, api_key: str) -> str:
    """Ensure API keys never leak in error messages."""
    msg = str(exc)
    if api_key:
        msg = msg.replace(api_key, "***")
    return msg


def create_short_link(
    code: str,
    engine: str,
    cfg: dict | None = None,
) -> ShortLinkResult:
    """
    Create a shortened URL via Shlink or YOURLS when configured.

    Falls back gracefully to the canonical URL on missing config, network
    errors, timeouts, or invalid responses.
    """
    long_url = canonical_url(code, engine)
    if long_url is None:
        return ShortLinkResult(
            url=code,
            shortened=False,
            provider="none",
            canonical_url=None,
        )

    cfg = cfg if cfg is not None else load_config()
    sl_cfg = cfg.get("shortlink", {}) if isinstance(cfg, dict) else {}

    provider = (
        os.environ.get("WORMCROC_SHORTLINK_PROVIDER")
        or sl_cfg.get("provider")
        or "none"
    ).strip().lower()
    endpoint = (
        os.environ.get("WORMCROC_SHORTLINK_ENDPOINT")
        or sl_cfg.get("endpoint")
        or ""
    ).strip()
    api_key = (
        os.environ.get("WORMCROC_SHORTLINK_TOKEN")
        or sl_cfg.get("api_key")
        or ""
    ).strip()
    domain = (
        os.environ.get("WORMCROC_SHORTLINK_DOMAIN")
        or sl_cfg.get("domain")
        or ""
    ).strip()

    if not provider or provider == "none":
        return ShortLinkResult(
            url=long_url,
            shortened=False,
            provider="none",
            canonical_url=long_url,
        )

    if provider not in ("shlink", "yourls"):
        return ShortLinkResult(
            url=long_url,
            shortened=False,
            provider=provider,
            canonical_url=long_url,
            error=f"Unsupported shortlink provider: {provider}",
        )

    if not endpoint or not api_key:
        return ShortLinkResult(
            url=long_url,
            shortened=False,
            provider=provider,
            canonical_url=long_url,
            error=f"Shortlink provider '{provider}' requires endpoint and api_key",
        )

    try:
        if provider == "shlink":
            api_url = f"{endpoint.rstrip('/')}/rest/v3/short-urls"
            payload: dict[str, object] = {
                "longUrl": long_url,
                "findIfExists": True,
            }
            if domain:
                payload["domain"] = domain
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                api_url,
                data=data,
                method="POST",
                headers={
                    "X-Api-Key": api_key,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            key_name = "shortUrl"
        else:
            api_url = f"{endpoint.rstrip('/')}/yourls-api.php"
            form_data = urllib.parse.urlencode(
                {
                    "signature": api_key,
                    "action": "shorturl",
                    "format": "json",
                    "url": long_url,
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                api_url,
                data=form_data,
                method="POST",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
            )
            key_name = "shorturl"

        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8", errors="replace")

        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or not parsed.get(key_name):
            raise ValueError(f"Missing '{key_name}' in {provider} response")

        short_url = str(parsed[key_name])
        return ShortLinkResult(
            url=short_url,
            shortened=True,
            provider=provider,
            canonical_url=long_url,
        )
    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
        socket.timeout,
        json.JSONDecodeError,
        ValueError,
        OSError,
    ) as exc:
        return ShortLinkResult(
            url=long_url,
            shortened=False,
            provider=provider,
            canonical_url=long_url,
            error=_sanitize_error(exc, api_key),
        )
