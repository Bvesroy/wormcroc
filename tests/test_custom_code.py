"""Tests for optional custom receiving code creation across croc and wormhole."""

from __future__ import annotations

import json
import re
import subprocess
from types import SimpleNamespace

import pytest

from wormcroc import cli, config, engines
from wormcroc.adapters.croc import CrocAdapter
from wormcroc.adapters.wormhole import WormholeAdapter


# ---------------------------------------------------------------------------
# 1. validate_custom_code & build_custom_code
# ---------------------------------------------------------------------------


def test_validate_custom_code_croc_accepts_and_normalizes():
    assert engines.validate_custom_code("croc", "my-secret") == "my-secret"
    assert engines.validate_custom_code("croc", "  'team_alpha share'  ") == "team-alpha-share"
    assert engines.validate_custom_code("croc", "secret123") == "secret123"


def test_validate_custom_code_croc_rejects_short_and_unsafe():
    with pytest.raises(ValueError, match="at least 6 characters"):
        engines.validate_custom_code("croc", "abc")

    for bad in ("", "   ", "bad;rm -rf", "$(whoami)-code", "../etc/passwd", "line1\nline2"):
        with pytest.raises(ValueError):
            engines.validate_custom_code("croc", bad)


def test_validate_custom_code_wormhole_preserves_numbered_and_auto_prefixes():
    assert engines.validate_custom_code("wormhole", "42-my-secret") == "42-my-secret"
    assert engines.validate_custom_code("wormhole", "7-hello") == "7-hello"

    prefixed = engines.validate_custom_code("wormhole", "my custom secret")
    assert re.fullmatch(r"\d+-my-custom-secret", prefixed)
    assert engines.detect_engine(prefixed) == "wormhole"

    with pytest.raises(ValueError, match=">= 1"):
        engines.validate_custom_code("wormhole", "0-zero-mode")

    with pytest.raises(ValueError, match="<number>-"):
        engines.validate_custom_code("wormhole", "no-number", auto_prefix_wormhole=False)


def test_build_custom_code_with_prefix_and_phrase():
    c_pref = engines.build_custom_code("croc", prefix="acme")
    assert c_pref.startswith("acme-")
    assert len(c_pref) >= 6

    w_pref = engines.build_custom_code("wormhole", prefix="acme")
    assert re.fullmatch(r"\d+-acme-[a-z]+-[a-z]+", w_pref)

    w_num_pref = engines.build_custom_code("wormhole", "drop", prefix="77-acme")
    assert w_num_pref == "77-acme-drop"


def test_detect_engine_supports_two_part_wormhole_custom_codes():
    assert engines.detect_engine("42-mysecret") == "wormhole"
    assert engines.detect_engine("7-hello-world") == "wormhole"
    assert engines.detect_engine("notacode") is None
    assert engines.detect_engine("two-words") is None


# ---------------------------------------------------------------------------
# 2. Adapter send() uses CROC_SECRET and normalizes custom codes
# ---------------------------------------------------------------------------


def test_croc_adapter_send_uses_env_secret_on_modern_croc(tmp_path, monkeypatch):
    payload = tmp_path / "doc.txt"
    payload.write_text("hello", encoding="utf-8")

    captured: dict[str, object] = {}

    def fake_run(cmd, env=None, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = env
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("wormcroc.adapters.croc.have", lambda name: name == "croc")
    monkeypatch.setattr("wormcroc.adapters.croc.subprocess.run", fake_run)

    adapter = CrocAdapter()
    monkeypatch.setattr(adapter, "uses_env_secret", lambda: True)

    res = adapter.send(payload, code="my-custom-croc")
    assert res.ok is True
    assert res.code == "my-custom-croc"
    assert captured["env"]["CROC_SECRET"] == "my-custom-croc"
    assert "--code" not in captured["cmd"]

    # Reject too-short custom code cleanly before invoking subprocess
    bad_res = adapter.send(payload, code="ab")
    assert bad_res.ok is False
    assert "at least 6 characters" in bad_res.error


def test_wormhole_adapter_send_auto_prefixes_custom_phrase(tmp_path, monkeypatch):
    payload = tmp_path / "doc.txt"
    payload.write_text("hello", encoding="utf-8")

    captured: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("wormcroc.adapters.wormhole.have", lambda name: name == "wormhole")
    monkeypatch.setattr("wormcroc.adapters.wormhole.subprocess.run", fake_run)

    adapter = WormholeAdapter()
    res = adapter.send(payload, code="custom-phrase")
    assert res.ok is True
    assert re.fullmatch(r"\d+-custom-phrase", res.code)
    assert "--code" in captured["cmd"]
    assert res.code in captured["cmd"]


# ---------------------------------------------------------------------------
# 3. CLI `code`, `send --custom-code / --code-prefix`, and interactive prompt
# ---------------------------------------------------------------------------


def test_cli_code_subcommand_json_both_and_single(capsys, isolated_config):
    rc = cli.main(["code", "team-drop", "--both", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert data["codes"]["croc"] == "team-drop"
    assert re.fullmatch(r"\d+-team-drop", data["codes"]["wormhole"])

    rc_wh = cli.main(["code", "--wormhole", "42-alpha-drop", "--json"])
    assert rc_wh == 0
    data_wh = json.loads(capsys.readouterr().out)
    assert data_wh["engine"] == "wormhole"
    assert data_wh["code"] == "42-alpha-drop"

    rc_pref = cli.main(["code", "--croc", "--prefix", "projx", "--json"])
    assert rc_pref == 0
    data_pref = json.loads(capsys.readouterr().out)
    assert data_pref["engine"] == "croc"
    assert data_pref["code"].startswith("projx-")


def test_cli_send_custom_code_and_prefix(tmp_path, monkeypatch, isolated_config):
    sample = tmp_path / "note.txt"
    sample.write_text("hi", encoding="utf-8")

    calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_call(cmd, env=None, **kwargs):
        calls.append((list(cmd), dict(env or {})))
        return 0

    monkeypatch.setattr(cli, "have", lambda name: name in ("croc", "wormhole"))
    monkeypatch.setattr("wormcroc.engines.have", lambda name: name in ("croc", "wormhole"))
    monkeypatch.setattr(cli, "croc_uses_env_secret", lambda: True)
    monkeypatch.setattr(cli.subprocess, "call", fake_call)
    monkeypatch.setattr(cli, "copy_to_clipboard", lambda _v: None)

    rc = cli.main(["send", "--croc", "--no-qr", "--custom-code", "my custom drop", str(sample)])
    assert rc == 0
    assert calls[-1][1]["CROC_SECRET"] == "my-custom-drop"

    rc2 = cli.main(["send", "--wormhole", "--no-qr", "--code", "team-drop", str(sample)])
    assert rc2 == 0
    assert calls[-1][0][0:3] == ["wormhole", "send", "--code"]
    assert re.fullmatch(r"\d+-team-drop", calls[-1][0][3])

    rc3 = cli.main(["send", "--croc", "--no-qr", "--code-prefix", "ops", str(sample)])
    assert rc3 == 0
    assert calls[-1][1]["CROC_SECRET"].startswith("ops-")


def test_interactive_prompt_optional_custom_code(monkeypatch, isolated_config):
    cfg = config.load_config()
    assert cfg["custom_code_prompt"] is True

    # Pressing Enter skips custom code (optional)
    monkeypatch.setattr("builtins.input", lambda _p="": "")
    assert cli._prompt_optional_custom_code("croc", cfg) is None

    # Invalid short croc code re-prompts, then accepts valid code
    answers = iter(["ab", "valid-croc-code"])
    monkeypatch.setattr("builtins.input", lambda _p="": next(answers))
    assert cli._prompt_optional_custom_code("croc", cfg) == "valid-croc-code"

    # Wormhole phrase without number auto-prefixes
    monkeypatch.setattr("builtins.input", lambda _p="": "my-drop")
    wh = cli._prompt_optional_custom_code("wormhole", cfg)
    assert wh is not None and re.fullmatch(r"\d+-my-drop", wh)

    # Disabling via config skips prompt completely
    cfg["custom_code_prompt"] = False
    monkeypatch.setattr("builtins.input", lambda _p="": (_ for _ in ()).throw(AssertionError("should not prompt")))
    assert cli._prompt_optional_custom_code("croc", cfg) is None
