"""The three service rows share one rounded card: the hover (and the keyboard focus ring) take the
card's shape, straight across between rows and rounded only at the card's own corners. (Each row had
its own 6 px corners: they showed in the middle of the card and stuck out past its 8 px corners.)
Made-up data only."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage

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


def _corner_in(path, rect: QRectF, top: bool) -> bool:
    y = rect.top() + 0.5 if top else rect.bottom() - 0.5
    return path.contains(QPointF(rect.left() + 0.5, y)) or path.contains(QPointF(rect.right() - 0.5, y))


def test_the_middle_row_is_lit_straight_across(panel):
    f, _ = panel
    shape = f.row_drive.shape_in_card()
    r = QRectF(f.row_drive.rect())
    # inside the card's edge line on the left and right, but square at all four corners
    assert shape.contains(QPointF(1.5, 0.5)) and shape.contains(QPointF(1.5, r.height() - 0.5))
    assert shape.contains(QPointF(r.width() - 1.5, 0.5)) and shape.contains(QPointF(r.width() - 1.5, r.height() - 0.5))


def test_the_end_rows_follow_the_cards_corners(panel):
    f, _ = panel
    card = f.services_card
    for row, top in ((f.row_photos, True), (f.row_notes, False)):
        shape = row.shape_in_card()
        rr = QRectF(row.rect())
        assert not _corner_in(shape, rr, top), "the card's rounded corner stays outside the hover"
        assert _corner_in(shape, rr, not top), "the corners next to the other rows stay square"
        # never past the card itself
        card_path = card.card_path().translated(-row.x(), -row.y())
        assert card_path.contains(shape)


def test_hover_and_ring_come_from_the_style_sheet(panel):
    f, c = panel
    row = f.row_drive
    assert row.hoverFill.alpha() and row.ringColor.alpha()
    assert row.ringColor == QColor(c["focus_ring"])


def test_a_hovered_middle_row_is_lit_into_its_corners(panel, qapp):  # noqa: F811
    f, _ = panel
    row = f.row_drive
    row.setAttribute(Qt.WA_UnderMouse, True)
    lit = QImage(row.size(), QImage.Format_ARGB32)
    lit.fill(0)
    row.render(lit)
    row.setAttribute(Qt.WA_UnderMouse, False)
    calm = QImage(row.size(), QImage.Format_ARGB32)
    calm.fill(0)
    row.render(calm)
    # 2 px in from the top-left corner: lit when hovered (a 6 px rounded corner left it unlit)
    assert lit.pixelColor(2, 1) != calm.pixelColor(2, 1)


def test_last_checked_is_quiet_and_centred(panel):
    """The footer's "Last checked" over "just now": one quiet style for both lines, centred."""
    f, _ = panel
    lab = f.checked_label
    cap, val = lab.caption, lab.value
    assert cap.alignment() & Qt.AlignHCenter and val.alignment() & Qt.AlignHCenter
    assert val.font().weight() == cap.font().weight()
    assert val.font().pointSizeF() == cap.font().pointSizeF()
    assert val.palette().color(val.foregroundRole()) == cap.palette().color(cap.foregroundRole())
