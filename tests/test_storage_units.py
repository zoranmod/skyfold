"""iCloud storage is shown in Apple's units: a "200 GB" plan is 200 x 1024^3 bytes."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

GIB = 1024 ** 3


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_200_gb_plan_reads_200_gb():
    from skyfold.ui.flyout import storage_text
    assert storage_text(200 * GIB) == "200 GB"
    assert storage_text(50 * GIB) == "50 GB"
    assert storage_text(2048 * GIB) == "2 TB"


def test_storage_bar_shows_the_plan_size(qapp):
    from skyfold.ui import flyout, theme
    bar = flyout.StorageBar(theme.palette("dark"))
    used = int(94.2e9)  # what was shown as "94.2 GB of 214.7 GB" before
    bar.set(used, 200 * GIB, [("Photos", int(7.5e9), "photos"), ("Drive", int(68.6e9), "docs")])
    assert bar.amount.text() == "87.7 / 200 GB"  # (1.1: as the design writes it; the unit once)
    assert "87.7 GB of 200 GB" in bar.accessibleName()  # (read out in words)
    assert "214" not in bar.accessibleName()


def test_pointing_at_the_storage_shows_what_takes_the_room(qapp):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QEnterEvent

    from skyfold.ui import flyout, theme

    bar = flyout.StorageBar(theme.palette("light"))
    gib = 1024**3
    bar.set(74 * gib, 200 * gib, [("Photos", 38 * gib, "photos"), ("Drive", 29 * gib, "docs"), ("Other", 7 * gib, "warn")])
    bar.resize(360, 30)
    bar.show()
    assert bar.card is None and not bar.toolTip()  # (no tooltip over the card)
    at = QPointF(5, 5)
    qapp.sendEvent(bar, QEnterEvent(at, at, at))
    card = bar.card
    assert card.isVisible() and card.width() == bar.width()
    assert card.windowFlags() & Qt.ToolTip == Qt.ToolTip and card.focusPolicy() == Qt.NoFocus
    assert [(name, flyout.storage_text(n)) for name, n, _ in card.lines()] == [
        ("Photos", "38 GB"), ("Drive", "29 GB"), ("Other", "7 GB"), ("Free", "126 GB")]
    assert not card.grab().isNull()
    big = flyout.StorageBar(theme.palette("light"), large=True)
    big.set(bar.used, bar.total, [])
    assert "Cascadia Mono" in big.title.text() and "200 GB" in big.title.text() and "126 GB" in big.amount.text()
    big.deleteLater()
    qapp.sendEvent(bar, QEvent(QEvent.Leave))
    assert not card.isVisible()
    qapp.sendEvent(bar, QEnterEvent(at, at, at))
    bar._toggle()  # a click keeps the same open below the bar: the card steps aside
    assert not card.isVisible() and not bar.details.isHidden()
    qapp.sendEvent(bar, QEnterEvent(at, at, at))
    assert not card.isVisible()
    assert bar.bar.parent() is bar  # one owner from the start (it was freed twice)
    bar.hide()
    bar.deleteLater()


def test_light_glass_stays_neutral_over_a_colourful_desktop(qapp):
    from PySide6.QtGui import QColor, QImage

    from skyfold.ui import glass

    shot = QImage(700, 600, QImage.Format_ARGB32)
    shot.fill(QColor(20, 90, 220))
    c = glass.compose(shot, (700, 600), "light").pixelColor(300, 300)
    assert c.blue() - c.red() < 14 and c.lightness() > 215
