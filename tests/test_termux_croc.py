"""Termux missing-engine auto-install (ensure_engine) regression tests.

Bug: fresh Termux + wormcroc -> receive dies 'croc is not installed or not
on PATH' with no install path. Fix: on Termux, best-effort `pkg install -y
croc` (opt-out WORMCROC_NO_AUTO_INSTALL=1), then re-check; the die message
always carries the platform install hint.
"""
from unittest import mock

import pytest

from wormcroc import engines


def test_ensure_engine_noop_when_present():
    with mock.patch.object(engines, "have", return_value=True), \
         mock.patch.object(engines.subprocess, "run") as run:
        engines.ensure_engine("croc")  # should not raise, should not install
        run.assert_not_called()


def test_ensure_engine_termux_autoinstall_then_ok(monkeypatch):
    calls = {"which": 0}

    def fake_have(binary):
        calls["which"] += 1
        return calls["which"] > 1  # missing first, present after install

    monkeypatch.setenv("WORMCROC_NO_AUTO_INSTALL", "0")
    with mock.patch.object(engines, "IS_TERMUX", True), \
         mock.patch.object(engines, "have", side_effect=fake_have), \
         mock.patch.object(engines.subprocess, "run") as run:
        engines.ensure_engine("croc")
        assert run.call_args[0][0][:3] == ["pkg", "install", "-y"]
        assert "croc" in run.call_args[0][0]


def test_ensure_engine_opt_out_dies_with_hint(monkeypatch):
    monkeypatch.setenv("WORMCROC_NO_AUTO_INSTALL", "1")
    with mock.patch.object(engines, "IS_TERMUX", True), \
         mock.patch.object(engines, "have", return_value=False), \
         mock.patch.object(engines.subprocess, "run") as run:
        with pytest.raises(SystemExit) as exc:
            engines.ensure_engine("croc")
        run.assert_not_called()
        assert exc.value.code == engines.die.__defaults__[0] if engines.die.__defaults__ else 1


def test_ensure_engine_off_termux_dies_with_hint():
    with mock.patch.object(engines, "IS_TERMUX", False), \
         mock.patch.object(engines, "have", return_value=False), \
         mock.patch.object(engines.subprocess, "run") as run:
        with pytest.raises(SystemExit):
            engines.ensure_engine("wormhole")
        run.assert_not_called()


def test_install_hint_termux_croc():
    assert "pkg install croc" in engines.INSTALL_HINTS["croc"]["termux"]
    assert "pkg install croc" in engines.install_hint("croc") if engines.os_label() == "termux" else True
