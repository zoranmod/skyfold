"""A window in one piece: Skyfold's own title row instead of Windows' title bar.

The Photos and Notes windows draw their title row themselves, on the same material as the rest of
the window: the app's icon and the window's name on the left, minimize / maximize / close on the
right. The window stays a normal Windows window (the same styles), so the shadow, the rounded
corners, Aero Snap, Win + arrows, the animations and the taskbar all work as in any other program:

- WM_NCCALCSIZE takes Windows' caption away (the client area starts at the window's top edge;
  maximized it is moved in by the frame's thickness, or it would hang off the screen);
- WM_NCHITTEST says what lies under the pointer: the top edge resizes, the empty part of the title
  row is the caption (drag, double-click, snapping), the icon is the system menu, and the maximize
  button is Windows' maximize button, which is what makes Windows 11 show its Snap Layouts over it.
  Windows then sends that button's pointer messages as non-client ones: they are handled here.

Offscreen (tests, screenshots) there is no Windows window: the title row is an ordinary widget
there and its buttons work with ordinary clicks.
"""

from __future__ import annotations

import ctypes

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from . import tokens as D
from ..i18n import t
from .backdrop import native_window

TITLE_HEIGHT = D.SIZE["title_bar_height"]
BUTTON_WIDTH = D.SIZE["caption_button_width"]
TILE = D.SIZE["caption_button_tile"]
ICON_LEFT, TEXT_LEFT = D.SIZE["title_icon_left"], D.SIZE["title_text_left"]
_CAPTION = D.QT["caption"]
_HOVER = D.TOKENS["hover_tile"]
_SINGLE = _HOVER["single"]

# Windows' messages and hit-test codes
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCRBUTTONUP = 0x00A5
WM_MOUSEMOVE = 0x0200
WM_NCMOUSELEAVE = 0x02A2
WM_SYSCOMMAND = 0x0112
HTCLIENT, HTCAPTION, HTSYSMENU, HTMAXBUTTON = 1, 2, 3, 9
HTTOP, HTTOPLEFT, HTTOPRIGHT = 12, 13, 14
WS_CAPTION, WS_THICKFRAME = 0x00C00000, 0x00040000

# --- what lies where (plain arithmetic: the same at every scaling) ----------------------------------
def top_inset(maximized: bool, frame: int) -> int:
    """How far the client area starts below the window's top edge, in screen pixels. Maximized,
    Windows puts the window `frame` pixels past every edge of the screen: the client area is moved
    in by as much, so the title row starts at the screen's top edge. Otherwise nothing: the title row
    is the window's top (Windows 11 draws the window's hairline border over it by itself)."""
    return frame if maximized else 0


def hit_test(x: int, y: int, width: int, *, strip: int, maximized: bool, title_height: int, zone) -> int | None:
    """Windows' hit-test code for a point of the client area (screen pixels from its top left), or
    None where Windows' own answer stands (the content; the frame left, right and below).

    strip: how many pixels at the top resize the window (none of them maximized).
    title_height: the title row's height in screen pixels (0: no title row, as in full screen).
    zone(x, y): what the title row has there: "max", "icon", "control" or "caption"."""
    if not 0 <= x < width:
        return None
    if not maximized and y < strip:
        if x < 2 * strip:
            return HTTOPLEFT
        if x >= width - 2 * strip:
            return HTTOPRIGHT
        return HTTOP
    if 0 <= y < title_height:
        what = zone(x, y)
        if what == "max":
            return HTMAXBUTTON
        if what == "icon":
            return HTSYSMENU
        if what == "caption":
            return HTCAPTION
        return HTCLIENT
    return None


# --- the buttons ------------------------------------------------------------------------------------
class CaptionButton(QAbstractButton):
    """Minimize, maximize / restore or close: a quiet sign that lights up on Skyshot's glowing tile
    (blue, red for close) under the pointer, in a hit area of Windows 11's size."""

    def __init__(self, kind: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.kind = kind
        self.c: dict = {}
        self._nc_hover = self._nc_down = False  # (the maximize button: driven by Windows' messages)
        self._keyboard = False  # the keyboard brought the focus here (Tab): only then the ring shows
        self.setFixedSize(BUTTON_WIDTH, TITLE_HEIGHT)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        name = {"min": t("Minimize"), "max": t("Maximize"), "restore": t("Restore"), "close": t("Close")}[kind]
        self.setAccessibleName(name)
        if kind in ("min", "close"):  # (over the maximize button Windows shows its Snap Layouts)
            self.setToolTip(name)
        self.update()

    def apply_palette(self, palette: dict) -> None:
        self.c = palette
        self.update()

    def set_nc_state(self, hover: bool, down: bool) -> None:
        if (hover, down) != (self._nc_hover, self._nc_down):
            self._nc_hover, self._nc_down = hover, down
            self.update()

    def hot(self) -> bool:
        return self._nc_hover or (self.underMouse() and self.isEnabled())

    def pressed(self) -> bool:
        return self._nc_down or self.isDown()

    def focusInEvent(self, e) -> None:  # noqa: N802
        self._keyboard = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:  # noqa: N802
        self._keyboard = False
        super().focusOutEvent(e)
        self.update()

    def enterEvent(self, e) -> None:  # noqa: N802
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(e)

    def _lit(self) -> tuple[QColor, QColor, QColor, float]:
        """Resolve all three colours together, including neutral Stealth controls."""
        role = _CAPTION["close" if self.kind == "close" else "ordinary"]
        palette = self.c or D.DARK
        return (QColor(palette[role]), QColor(palette[role + "_edge"]), QColor(palette[role + "_ink"]),
                1.0 if self._dark() else _HOVER["fill_scale_light"])

    def _dark(self) -> bool:
        return QColor(self.c.get("bg", D.INK['dark_base'])).lightness() < 128

    def colours(self) -> tuple[QColor | None, QColor]:
        """(the lit tile's colour or None at rest, the sign's colour) as the button is now."""
        c = self.c
        if self.hot() or self.pressed():
            colour, _edge, sign, _k = self._lit()
            if self.pressed():
                sign.setAlphaF(0.8)
            return colour, sign
        sign = QColor(c.get("muted", c.get("text", D.INK['inactive'])))  # at rest: the quiet sign, as Skyshot's ×
        win = self.window()
        if native_window() and not win.isActiveWindow():
            sign.setAlphaF(0.45)  # (a window in the background: quieter still)
        return None, sign

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        layer, sign = self.colours()
        tile = QRectF((self.width() - TILE) / 2, (self.height() - TILE) / 2, TILE, TILE)
        if layer is not None:  # Skyshot's glowing tile: a soft glow, the fill, a lighter edge
            colour, edge, _sign, k = self._lit()
            path = QPainterPath()
            path.addRoundedRect(tile, D.SIZE['caption_button_tile_radius'], D.SIZE['caption_button_tile_radius'])
            for width, alpha in _SINGLE["glow"]:
                glow = QColor(colour)
                glow.setAlpha(alpha)
                p.strokePath(path, QPen(glow, width))
            fill = QColor(colour)
            fill.setAlpha(round((_CAPTION["pressed_alpha"] if self.pressed() else _SINGLE["fill_alpha"]) * k))
            p.fillPath(path, fill)
            edge.setAlpha(_SINGLE["edge_alpha"])
            p.setPen(QPen(edge, D.STROKE["hairline"]))
            p.setBrush(Qt.NoBrush)
            inset = D.STROKE["hairline"] / 2
            radius = D.SIZE["caption_button_tile_radius"] - inset
            p.drawRoundedRect(tile.adjusted(inset, inset, -inset, -inset), radius, radius)
        if self.hasFocus() and self._keyboard:  # (reached with Tab only: the app's focus ring)
            p.setPen(QPen(QColor(self.c.get("focus_ring", D.INK['paper'])), D.STROKE["outline"]))
            p.setBrush(Qt.NoBrush)
            # Leave real air between the focus stroke and the outer window frame.
            margin = D.STROKE["hairline"]
            p.drawRoundedRect(tile.adjusted(-margin, -margin, margin, margin), D.RADIUS["card"], D.RADIUS["card"])
        self._draw_sign(p, sign)
        p.end()

    def _draw_sign(self, p: QPainter, colour: QColor) -> None:
        """The sign in the app's own line style (round ends, as the app's icons), 10 px."""
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(colour, _CAPTION["stroke"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        # All four signs share the same centred envelope. Snap the horizontal
        # stroke in device coordinates, including a fractional widget origin.
        center = QRectF(self.rect()).center()
        half = _CAPTION["sign"] / 2
        inset = D.STROKE["hairline"] / 2
        cx, cy = center.x(), center.y()
        side = _CAPTION["sign"] - 2 * inset
        box = QRectF(cx - side / 2, cy - side / 2, side, side)
        if self.kind == "min":
            transform = p.deviceTransform()
            scale = transform.m22()
            if scale > 0:
                physical = transform.map(center).y()
                offset = (round(_CAPTION["stroke"] * scale) % 2) / 2
                cy += (round(physical - offset) + offset - physical) / scale
            p.drawLine(QPointF(cx - half, cy), QPointF(cx + half, cy))
        elif self.kind == "max":
            p.drawRoundedRect(box, D.METRIC["outline"], D.METRIC["outline"])
        elif self.kind == "restore":
            shift = D.SPACE["xxs"]
            front = box.adjusted(0, shift, -shift, 0)
            p.drawRoundedRect(front, D.METRIC["outline"], D.METRIC["outline"])
            back = QPainterPath(QPointF(front.left() + shift, box.top()))
            radius = D.METRIC["outline"]
            back.lineTo(box.right() - radius, box.top())
            back.quadTo(box.topRight(), QPointF(box.right(), box.top() + radius))
            back.lineTo(box.right(), front.bottom() - shift)
            p.drawPath(back)
        else:
            p.drawLine(box.topLeft(), box.bottomRight())
            p.drawLine(box.topRight(), box.bottomLeft())


class TitleBar(QWidget):
    """The window's title row: its icon and name, then minimize, maximize / restore and close. It has
    no background of its own: the window's material (or its plain theme colour) shows through."""

    def __init__(self, window: QWidget, name: str, palette: dict | None = None, maximizable: bool = True) -> None:
        super().__init__(window)
        self.setObjectName("TitleRow")
        self.name = name
        self.maximizable = maximizable  # (Settings: no maximize button, as before)
        self.c: dict = palette or {}
        self.setFixedHeight(TITLE_HEIGHT)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)  # (the name never widens the window)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addStretch(1)
        self.min_button = CaptionButton("min", self)
        self.max_button = CaptionButton("max", self)
        self.close_button = CaptionButton("close", self)
        for button in (self.min_button, self.max_button, self.close_button):
            row.addWidget(button, 0, Qt.AlignTop)
        self.min_button.clicked.connect(window.showMinimized)
        self.max_button.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        self.max_button.setVisible(maximizable)
        self.apply_palette(self.c)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize((3 if self.maximizable else 2) * BUTTON_WIDTH, TITLE_HEIGHT)

    def apply_palette(self, palette: dict) -> None:
        self.c = palette
        for button in (self.min_button, self.max_button, self.close_button):
            button.apply_palette(palette)
        self.update()

    def toggle_maximized(self) -> None:
        win = self.window()
        if not self.maximizable:
            return
        if win.isMaximized():
            win.showNormal()
        else:
            win.showMaximized()

    def sync(self) -> None:
        """The window was maximized, restored or went full screen: the middle button's sign, and no
        title row over a full screen."""
        win = self.window()
        self.max_button.set_kind("restore" if win.isMaximized() else "max")
        self.max_button.set_nc_state(False, False)
        for button in (self.min_button, self.max_button, self.close_button):
            # (minimized from its button, the window never heard the pointer leave it: back on the
            # screen, minimize still looked hovered. The next move over a button lights it again.)
            button.setAttribute(Qt.WA_UnderMouse, False)
            button.setDown(False)
            button.update()
        self.setVisible(not win.isFullScreen())
        self.update()

    def icon_rect(self) -> QRect:
        size = D.METRIC["l"]
        return QRect(ICON_LEFT, (self.height() - size) // 2, size, size)

    def zone(self, pos: QPoint) -> str:
        """What the title row has at pos (its own coordinates): the maximize button ("max"), another
        control ("control"), the icon ("icon") or nothing: the caption."""
        child = self.childAt(pos)
        if child is self.max_button:
            return "max"
        if child is not None:
            return "control"
        if self.icon_rect().adjusted(-4, -4, 4, 4).contains(pos):
            return "icon"
        return "caption"

    def text_colour(self) -> QColor:
        colour = QColor(self.c.get("text", D.INK['paper']))
        if native_window() and not self.window().isActiveWindow():
            colour.setAlphaF(0.45)
        return colour

    def paintEvent(self, _e) -> None:  # noqa: N802
        from .icons import app_icon

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        app_icon().paint(p, self.icon_rect())
        font = QFont(self.font())
        font.setFamilies(D.FONT["text"])
        font.setPixelSize(D.PX['caption'])
        p.setFont(font)
        p.setPen(self.text_colour())
        # Hidden buttons keep stale positions. Also reserve the search field
        # and sidebar control when a library puts them in its title row.
        first = min((child.x() for child in self.findChildren(QWidget, options=Qt.FindDirectChildrenOnly)
                     if not child.isHidden() and child.x() >= TEXT_LEFT), default=self.width())
        room = max(0, first - D.SPACE["s"] - TEXT_LEFT)
        text = QFontMetricsF(font).elidedText(self.name, Qt.ElideRight, room)
        p.drawText(QRectF(TEXT_LEFT, 0, room, self.height() - 1), Qt.AlignVCenter | Qt.AlignLeft, text)
        p.end()


# --- Windows' side ----------------------------------------------------------------------------------
_USER32 = None


def _user32():
    """user32 with the handle-sized arguments declared (a window handle doesn't fit a C int)."""
    global _USER32
    if _USER32 is None:
        from ctypes import wintypes

        u = ctypes.WinDLL("user32", use_last_error=True)
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.DefWindowProcW.restype = ctypes.c_ssize_t
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.IsZoomed.argtypes = [wintypes.HWND]
        u.GetDpiForWindow.argtypes = [wintypes.HWND]
        u.GetDpiForWindow.restype = wintypes.UINT
        u.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
        u.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.UINT]
        u.TrackMouseEvent.argtypes = [ctypes.c_void_p]
        u.GetSystemMenu.argtypes = [wintypes.HWND, wintypes.BOOL]
        u.GetSystemMenu.restype = wintypes.HMENU
        u.EnableMenuItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
        u.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
        u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     wintypes.HWND, ctypes.c_void_p]
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.MonitorFromWindow.restype = wintypes.HMONITOR
        u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
        _USER32 = u
    return _USER32


def frame_thickness(dpi: int) -> int:
    """The window frame's thickness at this scaling, in screen pixels (the resize border and the
    padding Windows adds to it): how far a maximized window reaches past the screen's edges."""
    u = _user32()
    return u.GetSystemMetricsForDpi(32, dpi) + u.GetSystemMetricsForDpi(92, dpi)  # SM_CXSIZEFRAME, SM_CXPADDEDBORDER


def resize_strip(dpi: int) -> int:
    """How many pixels at the window's top edge resize it (Windows' own resize border)."""
    return max(1, _user32().GetSystemMetricsForDpi(33, dpi))  # SM_CYSIZEFRAME


def _signed_point(lparam: int) -> tuple[int, int]:
    """A message's screen position (two signed 16-bit numbers: negative left of or above the main screen)."""
    return ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value


def _hidden_taskbar_edge(hwnd: int) -> int | None:
    """The screen edge (0 left, 1 top, 2 right, 3 bottom) where an auto-hiding taskbar waits on the
    window's screen, or None. A maximized window that covers that edge completely would be taken for
    a full-screen program and the taskbar would never come out."""
    from ctypes import wintypes

    class APPBARDATA(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                    ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    shell = ctypes.WinDLL("shell32")
    shell.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.c_void_p]
    shell.SHAppBarMessage.restype = ctypes.c_size_t
    data = APPBARDATA()
    data.cbSize = ctypes.sizeof(data)
    if not shell.SHAppBarMessage(4, ctypes.byref(data)) & 1:  # ABM_GETSTATE, ABS_AUTOHIDE
        return None
    u = _user32()
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    if not u.GetMonitorInfoW(u.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):  # MONITOR_DEFAULTTONEAREST
        return None
    for edge in range(4):
        data.uEdge = edge
        data.rc = info.rcMonitor
        if shell.SHAppBarMessage(11, ctypes.byref(data)):  # ABM_GETAUTOHIDEBAREX
            return edge
    return None


class NativeChrome:
    """Windows' messages for a window with its own title row (see the module's text)."""

    def __init__(self, window: QWidget, bar: TitleBar) -> None:
        import weakref

        # (held weakly: the window holds this object, and a cycle between them was freed by Python's
        # garbage collector on whatever thread ran it, a Drive download thread too, and Qt aborts when
        # a window is destroyed off the UI thread)
        self._window = weakref.ref(window)
        self.bar = bar
        self._tracking = False

    @property
    def window(self) -> QWidget | None:
        return self._window()

    # (every message of the window passes here: the common ones leave at once)
    def handle(self, message) -> int | None:
        """The answer to a Windows message (a pointer to its MSG), or None: not ours."""
        from ctypes import wintypes

        if self.window is None:  # (the window is gone: Windows answers by itself)
            return None
        msg = wintypes.MSG.from_address(int(message))
        kind = msg.message
        if kind == WM_NCHITTEST:
            return self._hit(msg)
        if kind == WM_NCCALCSIZE:
            return self._calc_size(msg)
        if kind == WM_MOUSEMOVE:
            if self.bar.max_button._nc_hover:
                self.bar.max_button.set_nc_state(False, False)
            return None
        if kind == WM_NCMOUSEMOVE:
            over = msg.wParam == HTMAXBUTTON
            button = self.bar.max_button
            button.set_nc_state(over, over and button._nc_down)
            if over:
                self._track_leave(msg.hWnd)
            return None
        if kind == WM_NCMOUSELEAVE:
            self._tracking = False
            self.bar.max_button.set_nc_state(False, False)
            return None
        if kind in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK) and msg.wParam == HTMAXBUTTON:
            # (ours, not Windows': left to it, Windows would draw its own old button here)
            self.bar.max_button.set_nc_state(True, True)
            return 0
        if kind == WM_NCLBUTTONUP and msg.wParam == HTMAXBUTTON:
            button = self.bar.max_button
            was_down = button._nc_down
            button.set_nc_state(True, False)
            if was_down:
                button.click()
            return 0
        if kind == WM_NCRBUTTONUP and msg.wParam == HTCAPTION:
            self.system_menu(msg.hWnd, *_signed_point(msg.lParam))
            return 0
        return None

    def framed(self, hwnd: int) -> bool:
        """A normal window (not full screen, where Qt takes the frame away)."""
        style = _user32().GetWindowLongW(hwnd, -16)  # GWL_STYLE
        return style & WS_CAPTION == WS_CAPTION and bool(style & WS_THICKFRAME)

    def _calc_size(self, msg) -> int | None:
        from ctypes import wintypes

        if not msg.wParam or not self.framed(msg.hWnd):
            return None
        u = _user32()
        rect = wintypes.RECT.from_address(msg.lParam)  # (the first of NCCALCSIZE_PARAMS' rectangles)
        top = rect.top
        u.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, msg.lParam)  # Windows' frame left, right, below
        maximized = bool(u.IsZoomed(msg.hWnd))
        rect.top = top + top_inset(maximized, frame_thickness(u.GetDpiForWindow(msg.hWnd)))
        if maximized:
            edge = _hidden_taskbar_edge(msg.hWnd)
            if edge is not None:  # one pixel less there: the hidden taskbar still comes out
                if edge == 0:
                    rect.left += 1
                elif edge == 1:
                    rect.top += 1
                elif edge == 2:
                    rect.right -= 1
                else:
                    rect.bottom -= 1
        return 0

    def _hit(self, msg) -> int | None:
        from ctypes import wintypes

        hwnd = msg.hWnd
        if not self.framed(hwnd):
            return None
        u = _user32()
        x, y = _signed_point(msg.lParam)
        point = wintypes.POINT(x, y)
        u.ScreenToClient(hwnd, ctypes.byref(point))
        client = wintypes.RECT()
        u.GetClientRect(hwnd, ctypes.byref(client))
        bar, win = self.bar, self.window
        dpr = win.devicePixelRatioF() or 1.0
        shown = bar.isVisible()
        origin = bar.mapTo(win, QPoint(0, 0))

        def zone(px: int, py: int) -> str:
            return bar.zone(QPoint(int(px / dpr), int(py / dpr)) - origin)

        title = round((origin.y() + bar.height()) * dpr) if shown else 0
        return hit_test(point.x, point.y, client.right, strip=resize_strip(u.GetDpiForWindow(hwnd)),
                        maximized=bool(u.IsZoomed(hwnd)), title_height=title, zone=zone)

    def _track_leave(self, hwnd: int) -> None:
        """Ask for WM_NCMOUSELEAVE: the maximize button's highlight goes when the pointer does."""
        if self._tracking:
            return
        from ctypes import wintypes

        class TRACKMOUSEEVENT(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("hwndTrack", wintypes.HWND),
                        ("dwHoverTime", wintypes.DWORD)]

        ask = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 0x2 | 0x10, hwnd, 0)  # TME_LEAVE | TME_NONCLIENT
        self._tracking = bool(_user32().TrackMouseEvent(ctypes.byref(ask)))

    def system_menu(self, hwnd: int, x: int, y: int) -> None:
        """Windows' own window menu (Restore, Move, Size, Minimize, Maximize, Close) at a screen point."""
        u = _user32()
        menu = u.GetSystemMenu(hwnd, False)
        if not menu:
            return
        maximized = bool(u.IsZoomed(hwnd))
        on, off = 0x0, 0x1  # MF_ENABLED, MF_GRAYED (by command)
        for command, enabled in ((0xF120, maximized), (0xF010, not maximized), (0xF000, not maximized),
                                 (0xF020, True), (0xF030, not maximized and self.bar.maximizable), (0xF060, True)):
            u.EnableMenuItem(menu, command, on if enabled else off)  # SC_RESTORE, MOVE, SIZE, MINIMIZE, MAXIMIZE, CLOSE
        u.SetMenuDefaultItem(menu, 0xF060, False)
        command = u.TrackPopupMenu(menu, 0x0100 | 0x0002, x, y, 0, hwnd, None)  # TPM_RETURNCMD | TPM_RIGHTBUTTON
        if command:
            u.PostMessageW(hwnd, WM_SYSCOMMAND, command, 0)

    def frame_changed(self) -> None:
        """Windows' window was just made: have Windows ask for the client area again, so the caption
        is gone before the window is first shown."""
        if not native_window():
            return
        try:
            hwnd = int(self.window.internalWinId() or 0)  # (not winId(): asked for here, Qt announces it again)
            if hwnd:
                flags = 0x0020 | 0x0002 | 0x0001 | 0x0004 | 0x0010  # FRAMECHANGED, NOMOVE, NOSIZE, NOZORDER, NOACTIVATE
                _user32().SetWindowPos(hwnd, None, 0, 0, 0, 0, flags)
        except Exception:  # noqa: BLE001 - Windows' own title bar stays
            pass


# --- a window with the title row ---------------------------------------------------------------------
class OwnTitleBar:
    """Mixin for a top-level window (before its Qt base class) that draws its own title row: Photos,
    Notes and Settings. The window calls make_title_bar(name) AFTER building its content and inserts
    the row at the top of its layout: made last, its buttons are last for Tab, so the window never
    opens with the keyboard (and a ring) on minimize."""

    title_bar: TitleBar | None = None
    _chrome: NativeChrome | None = None

    def make_title_bar(self, name: str, maximizable: bool = True) -> TitleBar:
        self.title_bar = TitleBar(self, name, getattr(self, "c", None), maximizable=maximizable)
        self._chrome = NativeChrome(self, self.title_bar)
        return self.title_bar

    def nativeEvent(self, event_type, message):  # noqa: N802
        chrome = self._chrome
        if chrome is not None and event_type == b"windows_generic_MSG":
            try:
                answer = chrome.handle(message)
            except Exception:  # noqa: BLE001 - never out of a Windows message: Windows' own answer stands
                answer = None
            if answer is not None:
                return True, answer
        return False, 0

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        bar = self.title_bar
        if bar is None:
            return
        if event.type() == QEvent.WindowStateChange:
            bar.sync()
        elif event.type() == QEvent.ActivationChange:
            bar.update()  # (in the background: a quieter name and signs, as Windows' own title bars)
            for button in (bar.min_button, bar.max_button, bar.close_button):
                button.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.title_bar is not None:
            self.title_bar.sync()
            self._keep_asked_size()

    def setVisible(self, visible: bool) -> None:  # noqa: N802
        if visible and not self.testAttribute(Qt.WA_WState_Created):
            self._asked_size = self.size()  # (Windows' window is made now: see _keep_asked_size)
        super().setVisible(visible)

    def _keep_asked_size(self) -> None:
        """Qt makes Windows' window as tall as the size it was given and a Windows title bar together.
        Without that title bar the content came out a title bar taller than asked: put back here,
        before the window is first seen (from then on Qt measures the frame as it really is)."""
        asked, self._asked_size = getattr(self, "_asked_size", None), None
        if asked is None or not native_window() or self.isMaximized() or self.isFullScreen():
            return
        if self.width() == asked.width() and 0 < self.height() - asked.height() <= 80:
            self.resize(asked)

    def event(self, event) -> bool:
        if event.type() == QEvent.WinIdChange and self._chrome is not None:
            self._chrome.frame_changed()  # Windows' window was just made: without its caption from the start
        return super().event(event)
