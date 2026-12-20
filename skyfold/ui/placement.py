"""Where everything that opens from the tray icon goes: one rule for the panel and the right-click menu.

Centred on the click, above it, and then kept inside the work area (the screen without the taskbar) of
the screen the click was on, 10 px from every edge. Qt's coordinates are logical, per screen, so those
10 px are the monitor's own 10 (12.5 physical pixels at 125 %, 20 at 200 %). Where the work area is
smaller than the window and both gaps, the gap goes on that axis: the window's edges stay on screen.

With the taskbar at the bottom the click is on the taskbar, under the work area, so the window ends up
10 px above the taskbar and centred on the click; near a side of the screen it stops 10 px from it. A
taskbar at the top or a side works out the same way, with no cases of its own.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QCursor, QGuiApplication

from . import tokens as D

GAP = D.METRIC['gutter']  # logical pixels between the window and every edge of the work area



def _axis(start: int, room: int, size: int, wanted: int) -> int:
    """One axis of the rule: wanted, kept inside start..start+room with the gap (without it when the
    room is smaller than the window and both gaps; a window larger than the room starts at its start)."""
    gap = GAP if room >= size + 2 * GAP else 0
    return max(start + gap, min(wanted, start + room - size - gap))


def place(size: QSize, click: QPoint, avail: QRect) -> QPoint:
    """The top-left corner of a window of this size opened by a click at this point, inside avail (the
    work area of the click's screen)."""
    w, h = size.width(), size.height()
    return QPoint(_axis(avail.x(), avail.width(), w, click.x() - w // 2),
                  _axis(avail.y(), avail.height(), h, click.y() - h))


def screen_at(point: QPoint | None):
    """The screen a point is on (the primary one for a point on none, or no point)."""
    screen = QGuiApplication.screenAt(point) if point is not None else None
    return screen or QGuiApplication.primaryScreen()


def click_point(anchor: QPoint | QRect | None = None, screen=None) -> QPoint:
    """The point a window opens at. anchor: the click itself (a QPoint: the cursor when the tray icon
    was clicked), or the tray icon's rectangle when nothing was clicked (the menu's "Show", a
    notification, start-up): its centre. Neither, or a rectangle Windows did not give: the work area's
    bottom right corner (of screen, or the primary one), where the window lands with the same gap."""
    if isinstance(anchor, QPoint):
        return QPoint(anchor)
    if isinstance(anchor, QRect) and anchor.isValid() and not anchor.isEmpty():
        return anchor.center()
    avail = (screen or QGuiApplication.primaryScreen()).availableGeometry()
    return QPoint(avail.x() + avail.width(), avail.y() + avail.height())


def cursor() -> QPoint:
    """The click point of a tray click: where the pointer is at that moment."""
    return QCursor.pos()


def place_at_click(size: QSize, click: QPoint, screen=None) -> QPoint:
    """place() on the click's own screen (screen: only for a caller that already knows it)."""
    return place(size, click, (screen or screen_at(click)).availableGeometry())
