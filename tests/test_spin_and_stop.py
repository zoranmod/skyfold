"""The syncing ring turns smoothly, Stop is the red button, and the panel never shows "done" for a
moment between the Photos pass and the Drive pass. Made-up data only."""
from __future__ import annotations

import threading

from PySide6.QtGui import QColor

from skyfold import worker
from skyfold.config import Settings
from skyfold.ui import flyout, theme
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def test_the_ring_turns_at_a_steady_speed_without_jumping_back(qapp, monkeypatch):  # noqa: F811
    f = flyout.Flyout(theme.DARK)
    try:
        f.set_state("syncing", "Checking for changes…")
        monkeypatch.setattr(f, "isVisible", lambda: True)
        f._spin_base = f._spin_base or f.status_icon.pixmap()
        angles = []
        for ms in range(0, 4000, 16):  # four seconds, frame by frame
            monkeypatch.setattr(f._spin_clock, "elapsed", lambda ms=ms: ms)
            monkeypatch.setattr(f._spin_clock, "isValid", lambda: True)
            f._spin_tick()
            angles.append(f.badge.angle)
        steps = [(b - a) % 360 for a, b in zip(angles, angles[1:])]
        assert max(steps) - min(steps) < 0.5  # every frame moves the same amount, wrapping included
        assert f._spin.interval() <= 17
    finally:
        f.close()


def test_stop_uses_a_red_mark_and_quiet_tint_in_the_sync_button_slot(qapp):  # noqa: F811
    before = qapp.styleSheet()
    for pal in (theme.LIGHT, theme.DARK, theme.OLED, theme.STEALTH, theme.OLED_STEALTH):
        qapp.setStyleSheet(theme.stylesheet(pal))  # (as the app does)
        f = flyout.Flyout(pal)
        try:
            f.set_state("syncing", "")
            assert f.sync_btn.text() and f.sync_btn.icon_name == "stop"
            img = f.sync_btn.grab().toImage()
            size = img.size()
            fill = img.pixelColor(img.width() // 2, img.height() // 5)
            assert fill.red() > fill.green() and fill.red() > fill.blue()
            assert fill != QColor(pal["danger_fill"])
            assert f.sync_btn.palette().buttonText().color() == QColor(pal["err"])
            f.set_state("idle", "")
            assert f.sync_btn.icon_name == "sync"
            img = f.sync_btn.grab().toImage()
            assert img.size() == size and img.pixelColor(img.width() // 2, img.height() // 5) != fill
            assert f.sync_btn.palette().buttonText().color() == QColor(pal["accent_fg"])
        finally:
            f.close()
            qapp.setStyleSheet(before)


def test_drive_counts_as_syncing_from_the_moment_it_is_started(qapp, monkeypatch, tmp_path):  # noqa: F811
    w = worker.SyncWorker(Settings(drive_enabled=True, drive_dir=str(tmp_path)))
    shown = []
    w.stateChanged.connect(lambda s, _t: shown.append(s))
    go = threading.Event()
    monkeypatch.setattr(w, "_drive_passes", lambda: go.wait(5))
    w._kick_drive(full=True)
    w._set_state("idle", "Everything is in sync.")  # the Photos pass ends while Drive starts
    assert shown[-1] == "syncing"  # never a moment of "done" (Sync now) in between
    go.set()
    w._drive_thread.join(5)
    qapp.processEvents()  # (the state comes from Drive's thread)
    assert shown[-1] == "idle"  # Drive's thread ended: the panel is told


def test_the_main_button_has_no_tooltip_repeating_its_words(qapp):  # noqa: F811
    f = flyout.Flyout(theme.DARK)
    try:
        for state in ("idle", "syncing", "paused"):
            f.set_state(state, "")
            assert f.sync_btn.toolTip() == "" and f.sync_btn.accessibleName()
    finally:
        f.close()


def test_the_footer_buttons_have_names_but_no_tooltips(qapp):  # noqa: F811
    f = flyout.Flyout(theme.DARK)
    try:
        for b in (f.open_btn, f.folder_btn, f.more_btn):
            assert b.toolTip() == "" and b.accessibleName()
    finally:
        f.close()
