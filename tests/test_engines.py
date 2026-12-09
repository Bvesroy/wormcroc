"""Unit tests for path resolution, code/engine detection, engine selection, zipping, and config."""

from __future__ import annotations

import os
import urllib.parse
import zipfile

import pytest

from wormcroc import config, engines, utils


# ---------------------------------------------------------------------------
# 1. resolve_paths: all 7 drag-and-drop path shapes
# ---------------------------------------------------------------------------


def test_resolve_paths_spaces(tmp_path):
    target = tmp_path / "my report final.pdf"
    target.write_text("pdf", encoding="utf-8")
    good, bad = utils.resolve_paths([str(target)])
    assert good == [os.path.abspath(target)]
    assert bad == []


def test_resolve_paths_backslash_escapes(tmp_path):
    target = tmp_path / "dir with spaces" / "file (1) [a]&b.txt"
    target.parent.mkdir(parents=True)
    target.write_text("ok", encoding="utf-8")
    # Terminal.app style backslash escapes
    escaped = str(target).replace(" ", "\\ ").replace("(", "\\(").replace(")", "\\)").replace("[", "\\[").replace("]", "\\]").replace("&", "\\&")
    good, bad = utils.resolve_paths([escaped])
    assert good == [os.path.abspath(target)]
    assert bad == []


def test_resolve_paths_single_and_double_quotes(tmp_path):
    f1 = tmp_path / "single quoted.txt"
    f2 = tmp_path / "double quoted.txt"
    f1.write_text("1", encoding="utf-8")
    f2.write_text("2", encoding="utf-8")
    good, bad = utils.resolve_paths([f"'{f1}'", f'"{f2}"'])
    assert good == [os.path.abspath(f1), os.path.abspath(f2)]
    assert bad == []


def test_resolve_paths_file_url(tmp_path):
    target = tmp_path / "dragged file (copy).txt"
    target.write_text("url", encoding="utf-8")
    file_url = "file://" + urllib.parse.quote(str(target))
    good, bad = utils.resolve_paths([file_url])
    assert good == [os.path.abspath(target)]
    assert bad == []


def test_resolve_paths_powershell_ampersand_quote(tmp_path):
    target = tmp_path / "ps dragged file.txt"
    target.write_text("ps", encoding="utf-8")
    raw = f"& '{target}'"
    good, bad = utils.resolve_paths([raw])
    assert good == [os.path.abspath(target)]
    assert bad == []


def test_resolve_paths_home_env_and_tilde(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    target = tmp_path / "home file.txt"
    target.write_text("home", encoding="utf-8")
    good, bad = utils.resolve_paths(["$HOME/home file.txt", "${HOME}/home file.txt", "~/home file.txt"])
    # Deduplicated to one resolved path
    assert good == [os.path.abspath(target)]
    assert bad == []


def test_resolve_paths_special_chars_and_missing(tmp_path):
    target = tmp_path / "weird(name)[1]&more.txt"
    target.write_text("ok", encoding="utf-8")
    missing = str(tmp_path / "does_not_exist.txt")
    good, bad = utils.resolve_paths([str(target), missing])
    assert good == [os.path.abspath(target)]
    assert bad == [missing]


# ---------------------------------------------------------------------------
# 2. clean_code & detect_engine
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected_code,expected_engine",
    [
        ("apple-banana-cherry", "apple-banana-cherry", "croc"),
        ("  'mango-tiger-delta'  ", "mango-tiger-delta", "croc"),
        ("https://getcroc.com/?code=alpha-bravo-charlie", "alpha-bravo-charlie", "croc"),
        ("http://getcroc.com/?foo=1&code=1234-amber-cobra", "1234-amber-cobra", "wormhole"),
        ("42-guitar-sunset", "42-guitar-sunset", "wormhole"),
        ("7-ocean-breeze-cloud", "7-ocean-breeze-cloud", "wormhole"),
        ("https://example.com/relay/maple-cedar-frost", "maple-cedar-frost", "croc"),
    ],
)
def test_clean_code_and_detect_engine(raw, expected_code, expected_engine):
    cleaned = engines.clean_code(raw)
    assert cleaned == expected_code
    assert engines.detect_engine(cleaned) == expected_engine


def test_detect_engine_unknown():
    assert engines.detect_engine("notacode") is None
    assert engines.detect_engine("two-words") is None
    assert engines.detect_engine("") is None


# ---------------------------------------------------------------------------
# 3. select_engine: interactive prompt when preferred_engine == "ask"
# ---------------------------------------------------------------------------


def test_select_engine_ask_prompts_and_does_not_force_croc(monkeypatch, isolated_config):
    cfg = config.load_config()
    assert cfg["preferred_engine"] == "ask"

    # Both engines exist
    monkeypatch.setattr(engines, "have", lambda b: b in ("croc", "wormhole"))

    # User picks "2" (wormhole)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "2")
    chosen = engines.select_engine(preferred=None, cfg=cfg, interactive=True)
    assert chosen == "wormhole"

    # User picks "1" (croc)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")
    chosen = engines.select_engine(preferred=None, cfg=cfg, interactive=True)
    assert chosen == "croc"


def test_select_engine_preferred_config_override(monkeypatch, isolated_config):
    config.set_config_value("preferred_engine", "wormhole")
    cfg = config.load_config()

    monkeypatch.setattr(engines, "have", lambda b: b in ("croc", "wormhole"))
    # Should NOT prompt when preferred_engine is explicitly "wormhole"
    def fail_input(_prompt=""):
        raise AssertionError("Should not prompt when preferred_engine is set")

    monkeypatch.setattr("builtins.input", fail_input)
    assert engines.select_engine(preferred=None, cfg=cfg, interactive=True) == "wormhole"


def test_select_engine_missing_offers_fallback(monkeypatch, isolated_config, capsys):
    cfg = config.load_config()
    # Only wormhole is installed
    monkeypatch.setattr(engines, "have", lambda b: b == "wormhole")
    # User accepts fallback to wormhole
    monkeypatch.setattr("builtins.input", lambda _prompt="": "y")

    chosen = engines.select_engine(preferred="croc", cfg=cfg, interactive=True)
    assert chosen == "wormhole"
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "croc" in combined.lower()


def test_select_engine_missing_declines_fallback_exits(monkeypatch, isolated_config):
    cfg = config.load_config()
    monkeypatch.setattr(engines, "have", lambda b: b == "wormhole")
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")

    with pytest.raises(SystemExit) as exc_info:
        engines.select_engine(preferred="croc", cfg=cfg, interactive=True)
    assert exc_info.value.code != 0


def test_select_engine_neither_installed_dies(monkeypatch, isolated_config):
    cfg = config.load_config()
    monkeypatch.setattr(engines, "have", lambda _b: False)

    with pytest.raises(SystemExit) as exc_info:
        engines.select_engine(preferred=None, cfg=cfg, interactive=False)
    assert exc_info.value.code != 0


# ---------------------------------------------------------------------------
# 4. make_zip with multiple files & folders containing spaces/special chars
# ---------------------------------------------------------------------------


def test_make_zip_preserves_spaces_and_special_chars(sample_tree, tmp_path):
    extra = tmp_path / "standalone (1).txt"
    extra.write_text("standalone", encoding="utf-8")

    zip_path = engines.make_zip([str(sample_tree["root"]), str(extra)], name_hint="test bundle (1)")
    try:
        assert os.path.isfile(zip_path)
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            assert "standalone (1).txt" in names
            assert any("hello world.txt" in n for n in names)
            assert any("data[1].bin" in n for n in names)
            assert zf.read("standalone (1).txt") == b"standalone"
    finally:
        if os.path.exists(zip_path):
            os.remove(zip_path)


# ---------------------------------------------------------------------------
# 5. config: load_config, save_config, set_config_value, get_config_value, reset_config
# ---------------------------------------------------------------------------


def test_config_lifecycle(isolated_config):
    cfg = config.load_config()
    assert cfg["preferred_engine"] == "ask"
    assert cfg["overwrite_policy"] == "rename"
    assert cfg["shortlink"]["provider"] == "none"

    config.set_config_value("preferred_engine", "wormhole")
    assert config.get_config_value("preferred_engine") == "wormhole"

    config.set_config_value("shortlink.provider", "shlink")
    config.set_config_value("shortlink.auto", "true")
    assert config.get_config_value("shortlink.provider") == "shlink"
    assert config.get_config_value("shortlink.auto") is True

    # Verify persisted on disk
    reloaded = config.load_config()
    assert reloaded["preferred_engine"] == "wormhole"
    assert reloaded["shortlink"]["provider"] == "shlink"
    assert reloaded["shortlink"]["auto"] is True

    # save_config direct roundtrip
    reloaded["qr_format"] = "both"
    config.save_config(reloaded)
    assert config.get_config_value("qr_format") == "both"

    # reset_config restores defaults
    config.reset_config()
    reset_cfg = config.load_config()
    assert reset_cfg["preferred_engine"] == "ask"
    assert reset_cfg["qr_format"] == "svg"
    assert reset_cfg["shortlink"]["provider"] == "none"
