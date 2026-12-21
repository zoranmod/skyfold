"""Synthetic Settings controls. Never read settings or start a sync."""

from PySide6.QtCore import Qt, QVariantAnimation
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest

from skyfold.ui import dialogs, glow, settings_parts, theme, tokens
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def test_switch_honours_confirmation_and_can_reverse_mid_slide(qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(glow, "animations_on", lambda: True)
    switch = dialogs.Toggle("", theme.DARK, state=True)
    switch.show()
    try:
        changed = []
        switch.toggled.connect(changed.append)
        switch.ask_before_on = lambda: False
        QTest.keyClick(switch, Qt.Key_Space)
        anim = switch._slide
        assert not changed and anim.state() == QVariantAnimation.Stopped
        switch.ask_before_on = lambda: True
        QTest.keyClick(switch, Qt.Key_Space)
        assert changed == [True] and anim.duration() == tokens.TOKENS["motion"]["switch_ms"]
        anim.setCurrentTime(anim.duration() // 2)
        halfway = anim.currentValue()
        assert 0 < halfway < 1
        switch.click()
        assert changed == [True, False] and anim.startValue() == halfway
        assert anim.endValue() == 0
        switch.hide()
        assert anim.state() == QVariantAnimation.Stopped
        switch.setChecked(True)
        assert anim.state() == QVariantAnimation.Stopped
    finally:
        switch.close()


def test_switch_respects_windows_contrast_pairs_and_position(qapp, monkeypatch):  # noqa: F811
    hc = {name: QColor(colour) for name, colour in (
        ("window", Qt.black), ("text", Qt.white), ("high", Qt.yellow), ("high_text", Qt.black))}
    monkeypatch.setattr(theme, "contrast_colors", lambda: hc)
    switch = dialogs.Toggle("", theme.LIGHT, state=True)
    switch.resize(switch.sizeHint())
    x = switch.width() - switch.PAD - switch.SIZE["width"]
    for on in (False, True):
        switch.setChecked(on)
        image = switch.grab().toImage()
        ratio = image.devicePixelRatio()
        y = image.height() // 2
        left = image.pixelColor(round((x + switch.SIZE["height"] / 2) * ratio), y)
        right = image.pixelColor(round((x + switch.SIZE["width"] - switch.SIZE["height"] / 2) * ratio), y)
        assert (left, right) == ((hc["high"], hc["high_text"]) if on else (hc["text"], hc["window"]))


def test_sync_turn_is_brief_and_optional(qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(glow, "animations_on", lambda: True)
    tabs = settings_parts.SettingsTabs("Skyfold", "Settings", "Test", theme.DARK)
    tabs.add("General", "settings")
    tabs.add("Sync", "sync")
    tabs.resize(tabs.width(), tabs.needed_height())
    tabs.show()
    try:
        QTest.keyClick(tabs, Qt.Key_Down)
        anim = tabs._turn
        assert tabs.current == 1 and anim.state() == QVariantAnimation.Running
        assert anim.duration() == tokens.TOKENS["motion"]["tab_change_ms"]
        anim.setCurrentTime(anim.duration() // 2)
        in_motion = tabs.grab().toImage()
        anim.setCurrentTime(anim.duration())
        assert anim.state() == QVariantAnimation.Stopped
        assert tabs.grab().toImage() != in_motion
        tabs.set_current(0)
        tabs.set_current(1)
        tabs.set_current(0)
        assert anim.state() == QVariantAnimation.Stopped
        monkeypatch.setattr(glow, "animations_on", lambda: False)
        tabs.set_current(1)
        switch = dialogs.Toggle("Test", theme.DARK)
        switch.show()
        switch.click()
        assert switch.isChecked() and switch._slide.state() == QVariantAnimation.Stopped
        switch.close()
        assert tabs.current == 1 and anim.state() == QVariantAnimation.Stopped
    finally:
        tabs.close()
