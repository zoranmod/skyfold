"""The Sky family logo (the sync cloud, D6/D15) and the tray icon's status badge (D10 B)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from skyfold.ui import icons, tokens
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture(autouse=True)
def _colour_logo():
    icons.LOGO_MONO = False
    icons.TRAY_STYLE = "mono"  # (the tests of the white / black tray icon; the blue one has its own)
    yield
    icons.LOGO_MONO = False
    icons.TRAY_STYLE = "colour"


def _logo(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    icons.draw_logo(p, size)
    p.end()
    return img


def _tray(state: str, size: int, light: bool, phase: int = 0) -> QImage:
    return icons.tray_icon(state, phase, light_taskbar=light).pixmap(size, size).toImage()


def test_native_icon_frames_at_each_windows_scale(qapp):  # noqa: F811
    for icon in (icons.app_icon(), icons.tray_icon("idle"), icons.tray_icon("syncing")):
        assert {16, 20, 24, 28, 32} <= {s.width() for s in icon.availableSizes() if s.width() == s.height()}


def test_the_glyph_is_the_family_master(qapp):  # noqa: F811
    path = icons.svg_path(icons.LOGO_PATH)
    r = path.boundingRect()
    assert (r.left(), r.top(), r.right(), r.bottom()) == (3, 11, 61.5, 52)
    assert path.fillRule() == Qt.OddEvenFill
    assert path.contains(QPointF(10, 45))  # the cloud
    assert not path.contains(QPointF(30, 29.5)) and not path.contains(QPointF(34, 38.5))  # the two arrows: cut out


def test_the_logo_is_the_bare_glyph_with_skyfolds_gradient(qapp):  # noqa: F811
    img = _logo(64)
    assert img.pixelColor(1, 1).alpha() == 0 and img.pixelColor(62, 62).alpha() == 0  # no tile any more
    low, high = img.pixelColor(10, 46), img.pixelColor(50, 27)
    stops = [QColor(c) for _s, c in tokens.LOGO_GRADIENT]
    assert stops[0].name() == "#2f6dff" and stops[-1].name() == "#8fd0ff"
    assert low.lightness() < high.lightness()  # darker blue at the bottom left, lighter towards the top right
    assert low.blue() > low.red() and high.blue() > high.red()


def test_the_logo_is_mono_in_stealth(qapp):  # noqa: F811
    icons.LOGO_MONO = True
    c = _logo(64).pixelColor(10, 46)
    assert c.name() == tokens.LOGO_MONO_COLOUR


@pytest.mark.parametrize("size,expected", [(16, 6), (20, 8), (24, 10), (32, 13)])
def test_the_badge_is_40_percent_on_whole_pixels(size, expected):
    r = icons.badge_rect(size)
    assert r.width() == r.height() == expected and r.right() == r.bottom() == size - 1


@pytest.mark.parametrize("light", [False, True])
def test_all_well_is_just_the_mark_in_the_taskbars_colour(qapp, light):  # noqa: F811
    img = _tray("idle", 32, light)
    want = tokens.TRAY_STATE["mark_on_light_taskbar" if light else "mark_on_dark_taskbar"]
    colours = {img.pixelColor(x, y).name() for x in range(32) for y in range(32) if img.pixelColor(x, y).alpha() == 255}
    assert colours == {want}


def test_stealth_greys_the_mark_on_a_dark_taskbar(qapp):  # noqa: F811
    icons.LOGO_MONO = True
    assert _tray("idle", 32, False).pixelColor(5, 35 // 2).name() == tokens.LOGO_MONO_COLOUR


@pytest.mark.parametrize("state,kind", [("syncing", "busy"), ("paused", "paused"), ("note", "paused"),
                                        ("offline", "offline"), ("error", "error"), ("auth", "error"),
                                        ("attention", "attention"), ("setup", "attention")])
@pytest.mark.parametrize("light", [False, True])
@pytest.mark.parametrize("size", [16, 20, 24, 28, 32])
def test_every_state_has_its_badge_in_the_taskbars_colours(qapp, state, kind, light, size):  # noqa: F811
    icons.LOGO_MONO = True  # (Stealth too: the badge keeps its colour)
    img = _tray(state, size, light)
    want = QColor(tokens.TRAY_STATE["light" if light else "dark"][kind])
    r = icons.badge_rect(size)
    found = [img.pixelColor(x, y) for x in range(r.left(), r.right() + 1) for y in range(r.top(), r.bottom() + 1)]
    assert any(c.alpha() == 255 and c.rgb() == want.rgb() for c in found), (state, size)
    # a ring of clear pixels between the badge and the mark
    assert img.pixelColor(r.center().x(), r.top() - 1).alpha() < 40  # (every shape reaches the top edge)


def test_shapes_differ_so_colour_is_not_the_only_cue(qapp):  # noqa: F811
    def mask(state):
        img = _tray(state, 32, False)
        r = icons.badge_rect(32)
        return tuple(img.pixelColor(x, y).alpha() > 128 for x in range(r.left(), r.right() + 1)
                     for y in range(r.top(), r.bottom() + 1))

    masks = {kind: mask(state) for state, kind in (("syncing", "busy"), ("paused", "paused"), ("offline", "offline"),
                                                   ("error", "error"), ("attention", "attention"))}
    assert len(set(masks.values())) == 5


def test_the_busy_arc_turns(qapp):  # noqa: F811
    assert _tray("syncing", 32, False, 0) != _tray("syncing", 32, False, 2)


def test_the_tray_icon_can_be_the_blue_logo(qapp):  # noqa: F811
    icons.TRAY_STYLE = "colour"  # (Settings -> General -> Tray icon: "Blue, as the app", the default)
    img = _tray("idle", 32, False)
    c = img.pixelColor(5, 23)
    assert c.alpha() == 255 and c.blue() > c.red() + 60  # the logo's blue, not white
    badge = _tray("error", 32, False)  # (a state still gets its badge)
    r = icons.badge_rect(32)
    want = QColor(tokens.TRAY_STATE["dark"]["error"])
    assert any(badge.pixelColor(x, y).rgb() == want.rgb() for x in range(r.left(), r.right() + 1)
               for y in range(r.top(), r.bottom() + 1))


def test_the_tray_icon_setting_is_kept_and_checked(tmp_path, monkeypatch):
    import json

    from skyfold import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    assert config.Settings().tray_icon == "colour"
    (tmp_path / "settings.json").write_text(json.dumps({"tray_icon": "mono"}), encoding="utf-8")
    assert config.Settings.load().tray_icon == "mono"
    (tmp_path / "settings.json").write_text(json.dumps({"tray_icon": "rainbow"}), encoding="utf-8")
    assert config.Settings.load().tray_icon == "colour"
