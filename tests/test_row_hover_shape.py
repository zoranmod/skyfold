"""The service rows stand on the panel itself, with a thin line between them and no card around them:
the hover and the keyboard focus ring are one rounded shape per row. The header says when Skyfold last
checked, quietly after the state. Made-up data only."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QRegion
from PySide6.QtWidgets import QWidget

from skyfold.ui import flyout, theme
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture(params=["dark", "light"])
def panel(qapp, request):  # noqa: F811
    before = qapp.styleSheet()
    c = theme.palette(request.param)
    qapp.setStyleSheet(theme.stylesheet(c))
    f = flyout.Flyout(c)
    f.set_stats({"photos": 1284, "videos": 12, "bytes": 10**9, "last_sync": "2026-11-28T08:00:00+00:00",
                 "drive_enabled": True, "notes_enabled": True})
    f._anchor = None
    f.show()
    for _ in range(3):
        qapp.processEvents()
    yield f, c
    f.hide()
    f.deleteLater()
    qapp.processEvents()
    qapp.setStyleSheet(before)


def test_every_row_has_the_same_rounded_hover(panel):
    f, _ = panel
    for row in (f.row_photos, f.row_drive, f.row_notes):
        shape, r = row.hover_shape(), QRectF(row.rect())
        assert shape.boundingRect() == r
        assert shape.contains(r.center()) and shape.contains(QPointF(1.0, r.center().y()))
        for x in (0.5, r.width() - 0.5):
            for y in (0.5, r.height() - 0.5):
                assert not shape.contains(QPointF(x, y))


def test_hover_and_ring_come_from_the_style_sheet(panel):
    f, c = panel
    row = f.row_drive
    assert row.hoverFill.alpha() and row.ringColor.alpha()
    assert row.ringColor == QColor(c["focus_ring"])


def test_a_hovered_row_is_lit_and_a_calm_one_is_bare(panel):
    f, _ = panel
    row = f.row_drive

    def drawn(under: bool) -> QImage:
        row.setAttribute(Qt.WA_UnderMouse, under)
        img = QImage(row.size(), QImage.Format_ARGB32)
        img.fill(0)
        row.render(img, QPoint(), QRegion(), QWidget.RenderFlags(0))
        row.setAttribute(Qt.WA_UnderMouse, False)
        return img

    y = row.height() // 2
    assert drawn(False).pixelColor(2, y).alpha() == 0, "no card behind the rows"
    assert drawn(True).pixelColor(2, y).alpha() > 0


def test_the_header_says_when_it_last_checked(panel):
    f, _ = panel
    assert f.state == "idle" and not f.status_when.isHidden() and f.status_when.text().startswith("· ")
    assert f.status_icon.isHidden(), "all is well: the words say it"
    f.set_state("syncing", "Downloading")
    assert f.status_when.isHidden() and not f.status_icon.isHidden()


def test_sync_now_keeps_its_place_and_width(panel, qapp):  # noqa: F811
    f, _ = panel
    before = f.sync_btn.geometry()
    assert before.width() > 200
    f.set_state("syncing", "Downloading")
    qapp.processEvents()
    assert f.sync_btn.geometry() == before
    f.set_state("idle", "")
    qapp.processEvents()
    assert f.sync_btn.geometry() == before
