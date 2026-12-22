"""The family's drawn glass (glass.py, Skyshot's src/glass.rs): the numbers of tokens glass.drawn."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from skyfold.ui import glass, theme
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def _image(w: int, h: int, colour: str = "#ffffff") -> QImage:
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(colour))
    return img


def test_the_recipe_is_skyshots():
    assert (glass.DOWN, glass.DRAWN["blur_passes"], glass.DRAWN["calm_from"], glass.DRAWN["calm_span"]) == (4, 3, 192, 288)
    # blur radius: shorter side of the quarter-size image / 7, kept 5..22
    assert glass.box_radius(100, 100) == 5 and glass.box_radius(560, 1080) == 20 and glass.box_radius(4000, 4000) == 22
    # calming: all kept up to 192 units, 22 % at 480 and beyond
    assert glass.keep(192, 500) == 1.0 and glass.keep(480, 480) == pytest.approx(0.22) and glass.keep(2000, 900) == 0.22
    assert glass.keep(376, 52) == 1.0  # (a note keeps what is behind it)


def test_the_tint_follows_the_backdrop():
    # Skyshot's: a window starts at 132, a note at 150, both up to 215 over a bright page
    assert [glass.tint_alpha("dark", lum) for lum in (0, 255)] == [168, 222]
    assert [glass.tint_alpha("dark", lum, glass.NOTE_TINT) for lum in (0, 255)] == [150, 222]
    assert [glass.tint_alpha("light", lum) for lum in (255, 0)] == [190, 238]  # Light: the other way round
    assert [glass.tint_alpha("oled", lum) for lum in (0, 255)] == [238, 248]  # black glass
    assert [glass.tint_alpha("stealth", lum) for lum in (0, 255)] == [188, 228]
    assert all(glass.tint_alpha(k, lum) <= 240 for k in ("dark", "light", "stealth") for lum in range(256))  # (OLED: its own 238..248)


def test_each_palette_has_its_glass():
    assert glass.kind_of(theme.LIGHT) == "light" and glass.kind_of(theme.DARK) == "dark"
    assert glass.kind_of(theme.OLED) == glass.kind_of(theme.OLED_STEALTH) == "oled"
    assert glass.kind_of(theme.STEALTH) == "stealth"


def test_the_blur_keeps_the_edges_and_softens_a_line(qapp):  # noqa: F811
    img = _image(240, 240, "#000000")
    p = QPainter(img)
    p.fillRect(QRect(118, 0, 4, 240), QColor("#ffffff"))
    p.end()
    out = glass._blur(img, 6)
    assert out.pixelColor(0, 0).alpha() == 255 and out.pixelColor(0, 0).red() < 5  # the edge is not darkened or see-through
    middle = [out.pixelColor(x, 120).red() for x in range(240)]
    assert max(middle) < 200 and middle[110] > 10 and middle[60] < 3  # spread out, but not across the image


def test_glass_over_white_and_black(qapp):  # noqa: F811
    over_white = glass.compose(_image(400, 200), (400, 200), "dark")
    over_black = glass.compose(_image(400, 200, "#000000"), (400, 200), "dark")
    w, b = over_white.pixelColor(200, 100), over_black.pixelColor(200, 100)
    assert w.alpha() == b.alpha() == 255
    assert abs(b.red() - 30 * 168 // 255) <= 1 and abs(b.blue() - 39 * 168 // 255) <= 1  # (the tint over black)
    assert w.lightness() < 128 and w.lightness() > b.lightness()  # the white shows through, darkened
    oled = glass.compose(_image(400, 200), (400, 200), "oled").pixelColor(200, 100)
    assert oled.lightness() < 20  # only a trace


def test_a_large_surface_is_calmed(qapp):  # noqa: F811
    shot = _image(800, 800, "#000000")
    p = QPainter(shot)
    p.fillRect(QRect(0, 0, 800, 400), QColor("#ffffff"))
    p.end()
    small = glass.compose(shot.copy(QRect(300, 200, 200, 400)), (200, 400), "dark")
    large = glass.compose(shot, (800, 800), "dark")
    spread = lambda img: img.pixelColor(img.width() // 2, 10).lightness() - img.pixelColor(img.width() // 2, img.height() - 10).lightness()  # noqa: E731
    assert spread(large) < spread(small)


class _Fake:
    """A widget stand-in at (x, y) of a given size."""

    def __init__(self, x, y, w, h):
        self.pos, self._size = QPoint(x, y), QRect(0, 0, w, h)

    def mapToGlobal(self, _p):  # noqa: N802
        return self.pos

    def size(self):
        return self._size.size()

    def rect(self):
        return self._size


def test_the_snapshot_is_cut_where_the_window_is_and_then_forgotten(qapp):  # noqa: F811
    g = glass.Glass()
    g._shot = _image(1000, 800, "#000000")
    p = QPainter(g._shot)
    p.fillRect(QRect(500, 0, 500, 800), QColor("#ffffff"))
    p.end()
    g._origin, g._dpr = QPoint(0, 0), 1.0
    left = g.image(QRect(50, 50, 200, 100), "dark").pixelColor(100, 50)
    right = g.image(QRect(700, 50, 200, 100), "dark").pixelColor(100, 50)
    assert right.lightness() > left.lightness()
    out = QImage(200, 100, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    painter = QPainter(out)
    assert g.paint(painter, _Fake(700, 50, 200, 100), theme.DARK)
    painter.end()
    assert out.pixelColor(100, 50) == right
    g.forget()
    assert not g.ready and g.image(QRect(700, 50, 200, 100), "dark") is None


def test_no_snapshot_means_the_solid_surface(qapp):  # noqa: F811
    g = glass.Glass()
    out = QImage(10, 10, QImage.Format_ARGB32_Premultiplied)
    painter = QPainter(out)
    assert not g.paint(painter, _Fake(0, 0, 10, 10), theme.DARK)
    painter.end()


def test_each_theme_keeps_its_own_look_over_any_desktop():
    def over(colour, kind):
        return glass.compose(_image(400, 200, colour), (400, 200), kind).pixelColor(200, 100)

    assert over("#000000", "light").lightness() > 220  # light, never a dirty grey
    assert over("#ffffff", "dark").lightness() < 70
    assert over("#000000", "dark").lightness() > over("#000000", "oled").lightness() + 10  # Dark isn't OLED
    assert over("#000000", "stealth").lightness() > over("#000000", "oled").lightness() + 10
    green = over("#208040", "stealth")
    assert max(green.red(), green.green(), green.blue()) - min(green.red(), green.green(), green.blue()) <= 4
