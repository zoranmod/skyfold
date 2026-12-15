"""Changing the language offers a restart: Skyfold starts again once this copy has closed (the
portable exe, or the Store's copy through Windows)."""

from __future__ import annotations

import base64
from types import SimpleNamespace

from PySide6.QtWidgets import QMessageBox

from skyfold import app as appmod
from skyfold import restart


def test_the_starter_waits_for_this_copy_then_starts_the_exe():
    cmd = restart.command(4321, None, r"C:\Users\o'neil\Programs\Skyfold\Skyfold.exe")
    assert cmd.index("Wait-Process -Id 4321") < cmd.index("Start-Process")
    assert r"'C:\Users\o''neil\Programs\Skyfold\Skyfold.exe'" in cmd and "'--tray'" in cmd


def test_the_stores_copy_is_started_through_windows():
    cmd = restart.command(7, "Adaptiva.Skyfold_qzgrxz4ym7ar0", r"C:\Program Files\WindowsApps\x\Skyfold.exe")
    assert r"'shell:AppsFolder\Adaptiva.Skyfold_qzgrxz4ym7ar0!Skyfold'" in cmd and "WindowsApps" not in cmd


def test_relaunch_hands_a_hidden_encoded_command_to_powershell(monkeypatch):
    seen = []
    monkeypatch.setattr(restart.store, "family_name", lambda: None)
    restart.relaunch(99, popen=lambda args, **kw: seen.append(args))
    args = seen[0]
    assert args[0].lower().endswith("powershell.exe") and "Hidden" in args
    script = base64.b64decode(args[args.index("-EncodedCommand") + 1]).decode("utf-16-le")
    assert "Wait-Process -Id 99" in script


def _host(answer, calls):
    return SimpleNamespace(quit=lambda: calls.append("quit"))


def test_restart_now_starts_again_and_quits(monkeypatch):
    calls = []
    monkeypatch.setattr(appmod, "ask", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(restart, "relaunch", lambda *a, **k: calls.append("relaunch"))
    appmod.Controller._offer_restart(_host(True, calls))
    assert calls == ["relaunch", "quit"]


def test_later_changes_nothing(monkeypatch):
    calls = []
    monkeypatch.setattr(appmod, "ask", lambda *a, **k: QMessageBox.No)
    monkeypatch.setattr(restart, "relaunch", lambda *a, **k: calls.append("relaunch"))
    appmod.Controller._offer_restart(_host(False, calls))
    assert calls == []


def test_a_starter_that_cant_start_keeps_skyfold_running(monkeypatch):
    calls = []
    monkeypatch.setattr(appmod, "ask", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(appmod, "warn", lambda *a, **k: calls.append("warned"))

    def broken(*_a, **_k):
        raise OSError("no PowerShell")

    monkeypatch.setattr(restart, "relaunch", broken)
    appmod.Controller._offer_restart(_host(True, calls))
    assert calls == ["warned"]
