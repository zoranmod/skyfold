"""The Photos and Notes windows in one piece: their own title row instead of Windows' title bar.

Offscreen there is no Windows window: the arithmetic (what lies under the pointer, the maximized
insets) is tested as such, and Windows' side through a stand-in for user32."""
import ctypes
from ctypes import wintypes

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from skyfold.ui import backdrop, theme
from skyfold.ui import window_chrome as wc
from skyfold.ui.notes_window import NotesWindow
from skyfold.ui.photos_window import PhotosWindow

KINDS = ["notes", "photos"]
PALETTES = [("light", theme.LIGHT), ("dark", theme.DARK), ("oled", theme.OLED)]


def _window(kind, palette=theme.DARK):
    QApplication.instance() or QApplication([])
    return NotesWindow(palette, lambda: None) if kind == "notes" else PhotosWindow(palette, lambda: None, lambda: None)


@pytest.fixture
def shown(request):
    app = QApplication.instance() or QApplication([])
    made = []

    def make(kind, palette=theme.DARK, size=(1000, 640)):
        w = _window(kind, palette)
        made.append(w)
        w.resize(*size)
        w.show()
        app.processEvents()
        return w

    yield make
    for w in made:
        try:
            w.close()
        except RuntimeError:  # (closed by the test: already deleted)
            pass
    app.processEvents()


# --- what lies where ------------------------------------------------------------------------------
def test_maximized_the_client_area_is_moved_in_by_the_frame():
    assert wc.top_inset(False, 8) == 0  # the title row is the window's top edge
    assert wc.top_inset(True, 8) == 8  # maximized: Windows puts the window 8 px past the screen's edges
    assert wc.top_inset(True, 16) == 16  # (200 %)


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_hit_test_at_every_scaling(scale):
    width, title, strip = round(1000 * scale), round(32 * scale), max(1, round(4 * scale))
    buttons = {"min": 1000 - 3 * 46, "max": 1000 - 2 * 46, "close": 1000 - 46}

    def zone(x, y):  # (screen pixels in, as Windows gives them)
        lx = x / scale
        if lx >= buttons["close"]:
            return "control"
        if lx >= buttons["max"]:
            return "max"
        if lx >= buttons["min"]:
            return "control"
        return "icon" if 15 <= lx < 39 else "caption"

    def at(lx, ly, maximized=False):
        return wc.hit_test(round(lx * scale), round(ly * scale), width, strip=strip, maximized=maximized,
                           title_height=title, zone=zone)

    assert at(500, 0) == wc.HTTOP and at(500, 3) == wc.HTTOP
    assert at(0, 0) == wc.HTTOPLEFT and at(999, 0) == wc.HTTOPRIGHT
    assert at(980, 1) == wc.HTTOP  # over the close button too: its top edge resizes
    assert at(995, 1) == wc.HTTOPRIGHT and at(5, 1) == wc.HTTOPLEFT  # (the corners: twice the border)
    assert at(500, 16) == wc.HTCAPTION  # the empty title row: drag, double click, snapping
    assert at(27, 16) == wc.HTSYSMENU  # the icon: the window menu
    assert at(buttons["max"] + 23, 16) == wc.HTMAXBUTTON  # Windows 11's Snap Layouts come out over it
    assert at(buttons["min"] + 23, 16) == wc.HTCLIENT and at(buttons["close"] + 23, 16) == wc.HTCLIENT
    assert at(500, 31) == wc.HTCAPTION
    assert at(500, 33) is None and at(500, 400) is None  # the content: Windows' own answer
    assert at(-3, 16) is None and at(1001, 16) is None  # the frame left and right: Windows' own
    # maximized: no resizing; the top row of pixels is the title row (and the close button's corner)
    assert at(500, 0, maximized=True) == wc.HTCAPTION
    assert at(999, 0, maximized=True) == wc.HTCLIENT
    assert at(buttons["max"] + 1, 0, maximized=True) == wc.HTMAXBUTTON


def test_no_title_row_no_caption():
    """Full screen: no title row, so nothing of the content is taken for a caption."""
    assert wc.hit_test(500, 10, 1000, strip=4, maximized=True, title_height=0, zone=lambda *_: "caption") is None


# --- Windows' side, through a stand-in ---------------------------------------------------------------
class FakeUser32:
    def __init__(self, dpi=96, zoomed=False, framed=True, origin=(100, 50), client=(1000, 640)):
        self.dpi, self.zoomed, self.framed, self.origin, self.client = dpi, zoomed, framed, origin, client
        self.tracked = 0

    def frame(self):
        return round(8 * self.dpi / 96)

    def GetWindowLongW(self, _hwnd, _index):  # noqa: N802
        return (wc.WS_CAPTION | wc.WS_THICKFRAME) if self.framed else 0x80000000

    def DefWindowProcW(self, _hwnd, _msg, _wparam, lparam):  # noqa: N802
        rect = wintypes.RECT.from_address(lparam)  # Windows' frame: a caption above, the frame round it
        f = self.frame()
        rect.left += f
        rect.right -= f
        rect.bottom -= f
        rect.top += f + round(23 * self.dpi / 96)
        return 0

    def IsZoomed(self, _hwnd):  # noqa: N802
        return int(self.zoomed)

    def GetDpiForWindow(self, _hwnd):  # noqa: N802
        return self.dpi

    def GetSystemMetricsForDpi(self, what, dpi):  # noqa: N802
        return round(4 * dpi / 96)  # the resize border and its padding: 4 + 4 at 100 %

    def ScreenToClient(self, _hwnd, point):  # noqa: N802
        point._obj.x -= self.origin[0]
        point._obj.y -= self.origin[1]
        return 1

    def GetClientRect(self, _hwnd, rect):  # noqa: N802
        rect._obj.right, rect._obj.bottom = self.client
        return 1

    def TrackMouseEvent(self, _ask):  # noqa: N802
        self.tracked += 1
        return 1


def _msg(kind, wparam=0, lparam=0):
    msg = wintypes.MSG()
    msg.hWnd, msg.message, msg.wParam, msg.lParam = 1, kind, wparam, lparam
    return msg


def _point(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


@pytest.fixture
def fake(monkeypatch):
    def install(**kw):
        user = FakeUser32(**kw)
        monkeypatch.setattr(wc, "_user32", lambda: user)
        monkeypatch.setattr(wc, "_hidden_taskbar_edge", lambda _hwnd: None)
        return user

    return install


@pytest.mark.parametrize("dpi", [96, 120, 144, 192])
def test_the_caption_is_taken_away_and_the_frame_stays(shown, fake, dpi):
    user = fake(dpi=dpi)
    w = shown("notes")
    f = user.frame()
    rect = wintypes.RECT(100, 50, 1100, 700)
    msg = _msg(wc.WM_NCCALCSIZE, 1, ctypes.addressof(rect))
    assert w._chrome.handle(ctypes.addressof(msg)) == 0
    assert (rect.left, rect.top, rect.right, rect.bottom) == (100 + f, 50, 1100 - f, 700 - f)
    # maximized, Windows puts the window a frame past the screen on every side: the client area is
    # moved in by as much at the top too, so the title row starts exactly at the screen's edge
    user.zoomed = True
    rect = wintypes.RECT(-f, -f, 1920 + f, 1040 + f)
    msg = _msg(wc.WM_NCCALCSIZE, 1, ctypes.addressof(rect))
    assert w._chrome.handle(ctypes.addressof(msg)) == 0
    assert (rect.left, rect.top, rect.right, rect.bottom) == (0, 0, 1920, 1040)


def test_a_hidden_taskbar_still_comes_out_under_a_maximized_window(shown, fake, monkeypatch):
    user = fake(zoomed=True)
    monkeypatch.setattr(wc, "_hidden_taskbar_edge", lambda _hwnd: 3)  # (waiting at the bottom edge)
    w = shown("notes")
    f = user.frame()
    rect = wintypes.RECT(-f, -f, 1920 + f, 1080 + f)
    msg = _msg(wc.WM_NCCALCSIZE, 1, ctypes.addressof(rect))
    assert w._chrome.handle(ctypes.addressof(msg)) == 0
    assert (rect.left, rect.top, rect.right, rect.bottom) == (0, 0, 1920, 1079)  # one pixel left for it


def test_full_screen_and_plain_size_questions_are_left_to_windows(shown, fake):
    user = fake(framed=False)
    w = shown("notes")
    rect = wintypes.RECT(0, 0, 1920, 1080)
    msg = _msg(wc.WM_NCCALCSIZE, 1, ctypes.addressof(rect))
    assert w._chrome.handle(ctypes.addressof(msg)) is None  # (full screen: Qt took the frame away)
    msg = _msg(wc.WM_NCHITTEST, 0, _point(600, 60))
    assert w._chrome.handle(ctypes.addressof(msg)) is None
    user.framed = True
    msg = _msg(wc.WM_NCCALCSIZE, 0, ctypes.addressof(rect))
    assert w._chrome.handle(ctypes.addressof(msg)) is None  # (wParam 0: not the client-area question)
    assert (rect.left, rect.top, rect.right, rect.bottom) == (0, 0, 1920, 1080)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_windows_hit_test_reads_the_real_title_row(shown, fake, kind, scale):
    """Windows asks in screen pixels; the title row is laid out in Qt's own (scaled) points."""
    w = shown(kind)
    fake(dpi=round(96 * scale), origin=(300, 200), client=(round(w.width() * scale), round(w.height() * scale)))
    w.devicePixelRatioF = lambda: scale
    bar = w.title_bar

    def ask(lx, ly):  # a point of the window in Qt's points, asked as Windows asks it
        msg = _msg(wc.WM_NCHITTEST, 0, _point(300 + round(lx * scale), 200 + round(ly * scale)))
        return w._chrome.handle(ctypes.addressof(msg))

    def middle(button):
        c = button.mapTo(w, button.rect().center())
        return c.x(), c.y()

    assert ask(*middle(bar.max_button)) == wc.HTMAXBUTTON
    assert ask(*middle(bar.min_button)) == wc.HTCLIENT
    assert ask(*middle(bar.close_button)) == wc.HTCLIENT
    assert ask(w.width() // 2, 16) == wc.HTCAPTION
    assert ask(60, 16) == wc.HTCAPTION  # the window's name
    assert ask(27, 16) == wc.HTSYSMENU
    assert ask(w.width() // 2, 0) == wc.HTTOP
    assert ask(1, 0) == wc.HTTOPLEFT and ask(w.width() - 1, 0) == wc.HTTOPRIGHT
    assert ask(w.width() // 2, 200) is None
    # every pixel of the maximize button, edge to edge, is Windows' maximize button
    left = bar.max_button.mapTo(w, QPoint(0, 0)).x()
    assert ask(left + 0.5, 16) == wc.HTMAXBUTTON and ask(left + 45.4, 16) == wc.HTMAXBUTTON
    assert ask(left - 0.6, 16) == wc.HTCLIENT and ask(left + 46.1, 16) == wc.HTCLIENT


def test_a_screen_left_of_the_main_one_has_negative_coordinates():
    assert wc._signed_point(_point(-1500, -20)) == (-1500, -20)
    assert wc._signed_point(_point(3000, 12)) == (3000, 12)


def test_the_maximize_button_follows_windows_own_pointer_messages(shown, fake):
    """Under the pointer the button is Windows' (so Snap Layouts come out): Qt never hears of the
    pointer there, and the highlight, the press and the click come from the non-client messages."""
    app = QApplication.instance()
    user = fake()
    w = shown("photos")
    chrome, button = w._chrome, w.title_bar.max_button

    def send(kind, wparam=0):
        msg = _msg(kind, wparam, _point(900, 60))
        return chrome.handle(ctypes.addressof(msg))

    assert send(wc.WM_NCMOUSEMOVE, wc.HTMAXBUTTON) is None
    assert button.hot() and not button.pressed() and user.tracked == 1  # (asked to hear when it leaves)
    assert button.colours()[0] is not None
    assert send(wc.WM_NCMOUSELEAVE) is None
    assert not button.hot() and button.colours()[0] is None
    send(wc.WM_NCMOUSEMOVE, wc.HTMAXBUTTON)
    send(wc.WM_NCMOUSEMOVE, wc.HTCAPTION)  # on to the caption beside it
    assert not button.hot()
    send(wc.WM_NCMOUSEMOVE, wc.HTMAXBUTTON)
    send(wc.WM_MOUSEMOVE)  # or down into the window
    assert not button.hot()
    # a press is ours (answered, so Windows doesn't draw its own old button), the release clicks
    assert send(wc.WM_NCLBUTTONDOWN, wc.HTMAXBUTTON) == 0
    assert button.pressed() and not w.isMaximized()
    assert send(wc.WM_NCLBUTTONUP, wc.HTMAXBUTTON) == 0
    app.processEvents()
    assert w.isMaximized() and not button.pressed()
    # a release without a press here (pressed elsewhere, dragged over it) does nothing
    assert send(wc.WM_NCLBUTTONUP, wc.HTMAXBUTTON) == 0
    app.processEvents()
    assert w.isMaximized()
    # a press on the caption stays Windows' own (the drag, the double click)
    assert send(wc.WM_NCLBUTTONDOWN, wc.HTCAPTION) is None
    assert send(wc.WM_NCLBUTTONDBLCLK, wc.HTCAPTION) is None


@pytest.mark.parametrize("kind", KINDS)
def test_offscreen_no_message_reaches_windows(kind, shown, monkeypatch):
    """Tests and screenshots have no Windows window: nothing may be asked of one."""
    def never():
        raise AssertionError("a Windows call offscreen")

    monkeypatch.setattr(wc, "_user32", never)
    w = shown(kind)
    w._chrome.frame_changed()
    w.showMaximized()
    w.showNormal()
    assert w.nativeEvent(b"xcb_generic_event_t", 0) == (False, 0)


def test_a_failing_message_handler_leaves_the_answer_to_windows(shown, monkeypatch):
    w = shown("notes")

    def broken(_message):
        raise OSError("no such window")

    monkeypatch.setattr(w._chrome, "handle", broken)
    assert w.nativeEvent(b"windows_generic_MSG", 0) == (False, 0)
    monkeypatch.setattr(w._chrome, "handle", lambda _message: wc.HTCAPTION)
    assert w.nativeEvent(b"windows_generic_MSG", 0) == (True, wc.HTCAPTION)


# --- the title row itself ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind", KINDS)
def test_the_title_row_is_the_top_of_the_window(kind, shown):
    w = shown(kind)
    bar = w.title_bar
    assert bar.isVisible() and bar.parentWidget() is w
    assert (bar.x(), bar.y(), bar.width(), bar.height()) == (0, 0, w.width(), wc.TITLE_HEIGHT)
    assert bar.name == ("Notes" if kind == "notes" else "Photos")
    assert w.windowTitle().startswith(bar.name)  # (the taskbar and Alt+Tab keep the full title)
    # minimize, maximize, close: Windows 11's size, flush with the top right corner, in that order
    buttons = (bar.min_button, bar.max_button, bar.close_button)
    for n, button in enumerate(buttons):
        assert (button.width(), button.height()) == (46, 32)
        assert button.mapTo(w, QPoint(0, 0)) == QPoint(w.width() - 46 * (3 - n), 0)
    assert [b.accessibleName() for b in buttons] == ["Minimize", "Maximize", "Close"]
    # the content pane starts under the row, never beneath it
    assert w.pane.mapTo(w, QPoint(0, 0)).y() >= wc.TITLE_HEIGHT
    # the icon and the name stand in line with the sidebar's icons and names
    assert (bar.icon_rect().left(), bar.icon_rect().width()) == (19, 16) and wc.TEXT_LEFT == 46


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("glass", [True, False])
@pytest.mark.parametrize("name,palette", PALETTES)
def test_the_title_row_has_the_windows_own_colour(kind, glass, name, palette, shown, monkeypatch):
    """One piece: the row is the same material (or the same plain colour) as the sidebar below it,
    with no line between them, in every theme."""
    monkeypatch.setattr(backdrop, "glass_supported", lambda: glass)
    monkeypatch.setattr(backdrop, "apply_backdrop", lambda *_a, **_k: True)
    if kind == "notes":
        monkeypatch.setattr(NotesWindow, "own_theme", None)
    w = shown(kind, palette)
    w.apply_palette(palette)
    QApplication.instance().processEvents()
    image = w.grab().toImage().convertToFormat(QImage.Format_ARGB32)
    row = image.pixelColor(400, 16)  # the empty title row
    side = image.pixelColor(3, w.height() - 60)  # the window's material beside the sidebar's rows
    assert row == side
    for y in range(0, wc.TITLE_HEIGHT):  # no line, no step, down to the content
        assert image.pixelColor(400, y) == row
    for x in range(120, 700, 40):
        assert image.pixelColor(x, 2) == row
    if glass:
        assert 1 < row.alpha() < 255  # see-through over Windows' material
        tint = backdrop.rgba(backdrop.glass_colours(palette, name != "light")["tint"])
        assert row.alpha() == tint.alpha()  # the window's veil and nothing over it
        assert all(abs(a - b) <= 3 for a, b in zip(row.getRgb()[:3], tint.getRgb()[:3]))  # (rounding of see-through)
    else:
        assert row == QColor(palette["bg"])
    # the name is written in the theme's text colour
    text = QColor(palette["text"])
    strip = [image.pixelColor(x, y) for x in range(wc.TEXT_LEFT, wc.TEXT_LEFT + 40) for y in range(8, 24)]
    far = max(strip, key=lambda px: abs(px.lightness() - row.lightness()))
    assert (far.lightness() > row.lightness()) == (text.lightness() > QColor(palette["bg"]).lightness())
    assert abs(far.lightness() - row.lightness()) > 60


@pytest.mark.parametrize("name,palette", PALETTES)
def test_caption_buttons_in_windows_colours(name, palette, shown):
    w = shown("photos", palette)
    bar = w.title_bar
    close, least = bar.close_button, bar.min_button
    for button in (close, least):  # (wherever an earlier test left the pointer)
        button.setAttribute(Qt.WA_UnderMouse, False)
    assert close.colours()[0] is None and least.colours()[0] is None  # at rest: only the sign
    assert close.colours()[1].rgb() == QColor(palette["text"]).rgb()
    close.setAttribute(Qt.WA_UnderMouse, True)
    layer, sign = close.colours()
    assert layer == QColor("#C42B1C") and sign == QColor("#ffffff")  # Windows 11's close button
    image = close.grab().toImage()
    assert image.pixelColor(3, 3) == QColor("#C42B1C") and image.pixelColor(42, 28) == QColor("#C42B1C")
    close.setAttribute(Qt.WA_UnderMouse, False)
    least.setAttribute(Qt.WA_UnderMouse, True)
    layer, sign = least.colours()
    assert 0 < layer.alpha() < 40  # a faint layer of the theme, lighter on dark and darker on light
    assert (layer.lightness() > 128) == (name != "light")
    assert sign.rgb() == QColor(palette["text"]).rgb()
    least.setAttribute(Qt.WA_UnderMouse, False)


def test_the_signs_are_drawn_with_and_without_windows_icon_font(shown, monkeypatch):
    w = shown("notes", theme.LIGHT)
    for font in (None, "real"):
        if font is None:
            monkeypatch.setattr(wc, "_icon_font", lambda: None)  # (as on a system without the font)
        else:
            monkeypatch.undo()
        for kind in ("min", "max", "restore", "close"):
            button = wc.CaptionButton(kind, w)
            button.apply_palette(theme.LIGHT)
            button.setAttribute(Qt.WA_UnderMouse, False)
            image = QImage(46, 32, QImage.Format_ARGB32)
            image.fill(0)
            button.render(image, QPoint(), QRegion(), QWidget.DrawChildren)  # (the sign alone, no window behind it)
            inked = [(x, y) for x in range(46) for y in range(32) if image.pixelColor(x, y).alpha() > 100]
            assert inked, (font, kind)
            xs, ys = [x for x, _ in inked], [y for _, y in inked]
            assert 16 <= min(xs) and max(xs) <= 30 and 9 <= min(ys) and max(ys) <= 23, (font, kind)  # ~10 px, centred
            button.deleteLater()


# --- what the buttons do ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", KINDS)
def test_minimize_maximize_restore_and_close(kind, shown):
    app = QApplication.instance()
    w = shown(kind)
    bar = w.title_bar
    size = w.size()
    QTest.mouseClick(bar.max_button, Qt.LeftButton)
    app.processEvents()
    assert w.isMaximized()
    assert bar.max_button.kind == "restore" and bar.max_button.accessibleName() == "Restore"
    assert (bar.x(), bar.y(), bar.width()) == (0, 0, w.width())  # still the top of the window, edge to edge
    assert w.childAt(w.width() - 1, 0) is bar.close_button  # (the screen's corner closes: no gap round it)
    QTest.mouseClick(bar.max_button, Qt.LeftButton)
    app.processEvents()
    assert not w.isMaximized() and w.size() == size
    assert bar.max_button.kind == "max" and bar.max_button.accessibleName() == "Maximize"
    QTest.mouseClick(bar.min_button, Qt.LeftButton)
    app.processEvents()
    assert w.isMinimized()
    w.showNormal()
    app.processEvents()
    assert not w.isMinimized() and bar.isVisible()
    QTest.mouseClick(bar.close_button, Qt.LeftButton)
    app.processEvents()
    assert w.closed  # (the window's own closing ran: timers and loaders stopped)


@pytest.mark.parametrize("kind", KINDS)
def test_the_keyboard_reaches_the_buttons_last(kind, shown):
    """Tab goes through the window's own controls first; nothing in the title row takes the keyboard
    when the window opens. On a button, Space presses it and a ring shows where the keyboard is."""
    app = QApplication.instance()
    w = shown(kind)
    bar = w.title_bar
    buttons = [bar.min_button, bar.max_button, bar.close_button]
    assert app.focusWidget() not in buttons
    chain, widget = [], w.nextInFocusChain()
    while widget is not w and widget not in chain:
        chain.append(widget)
        widget = widget.nextInFocusChain()
    stops = [x for x in chain if x.focusPolicy() & Qt.TabFocus and x.isVisibleTo(w)]
    assert stops[-3:] == buttons and len(stops) > 3
    assert all(b.focusPolicy() == Qt.TabFocus for b in buttons)  # (a click never moves the keyboard there)
    bar.max_button.setAttribute(Qt.WA_UnderMouse, False)
    ring = QColor(w.c["focus_ring"])

    def away(image):  # how far the ring's line (2 px in from the top edge) is from the ring's colour
        return sum(abs(a - b) for a, b in zip(image.pixelColor(23, 2).getRgb()[:3], ring.getRgb()[:3]))

    before = away(bar.max_button.grab().toImage())
    bar.max_button.setFocus(Qt.TabFocusReason)
    app.processEvents()
    assert bar.max_button.hasFocus()
    assert away(bar.max_button.grab().toImage()) < before / 2  # the ring is drawn, in the theme's ring colour
    QTest.keyClick(bar.max_button, Qt.Key_Space)
    app.processEvents()
    assert w.isMaximized()


def test_full_screen_has_no_title_row(shown):
    app = QApplication.instance()
    w = shown("notes")
    bar = w.title_bar
    w.toggle_full_screen()
    app.processEvents()
    assert w.isFullScreen() and not bar.isVisible()
    assert w.pane.mapTo(w, QPoint(0, 0)).y() == 0  # the note's pane reaches the top of the screen
    w.toggle_full_screen()
    app.processEvents()
    assert not w.isFullScreen() and bar.isVisible() and bar.y() == 0


def test_without_the_sidebar_the_photos_pane_keeps_its_margins(shown):
    app = QApplication.instance()
    w = shown("photos")
    assert w.body.contentsMargins().left() == 0
    w.toggle_sidebar()
    app.processEvents()
    assert w.side.isHidden() and w.body.contentsMargins().left() == 8  # as much material as on the right
    assert w.pane.mapTo(w, QPoint(0, 0)) == QPoint(8, wc.TITLE_HEIGHT + 4)
    w.showMaximized()
    app.processEvents()
    assert w.body.contentsMargins().top() == 4  # (no thinner Windows title bar to make room for any more)
    w.toggle_sidebar()
    app.processEvents()
    assert w.body.contentsMargins().left() == 0


def test_a_long_name_never_widens_the_window(shown):
    w = shown("notes", size=(520, 420))
    assert w.title_bar.minimumSizeHint().width() == 3 * wc.BUTTON_WIDTH
    w.title_bar.name = "A very long name of a window " * 20
    w.title_bar.updateGeometry()
    QApplication.instance().processEvents()
    assert w.minimumSizeHint().width() < 1000
    w.title_bar.grab()  # (drawn cut short with an ellipsis: no error)


def test_settings_has_the_same_title_row_without_maximize(qapp=None):
    """Settings draws its own title row too (one piece with its material), with minimize and close
    only: it never had a maximize button."""
    from skyfold.config import Settings
    from skyfold.ui import dialogs

    app = QApplication.instance() or QApplication([])
    d = dialogs.SettingsDialog(Settings(), theme.DARK)
    try:
        bar = d.title_bar
        assert isinstance(bar, wc.TitleBar) and isinstance(d, wc.OwnTitleBar)
        assert bar.name == "Settings" and not bar.maximizable
        d.show()
        app.processEvents()
        assert bar.isVisible() and bar.mapTo(d, QPoint(0, 0)) == QPoint(0, 0)
        # it opens with the keyboard in its content, not on minimize (with a ring): the buttons are last
        buttons = [bar.min_button, bar.max_button, bar.close_button]
        assert app.focusWidget() not in buttons and d.focusWidget() not in buttons
        chain, widget = [], d.nextInFocusChain()
        while widget is not d and widget not in chain:
            chain.append(widget)
            widget = widget.nextInFocusChain()
        stops = [x for x in chain if x.focusPolicy() & Qt.TabFocus and x.isVisibleTo(d)]
        assert stops[-2:] == [bar.min_button, bar.close_button] and len(stops) > 2
        bar.min_button.setFocus(Qt.MouseFocusReason)  # (not the keyboard: no ring)
        assert not bar.min_button._keyboard
        d.nav.setFocus(Qt.OtherFocusReason)
        bar.min_button.setFocus(Qt.TabFocusReason)
        app.processEvents()
        assert bar.min_button._keyboard
        assert not bar.max_button.isVisible() and bar.min_button.isVisible() and bar.close_button.isVisible()
        assert bar.zone(bar.max_button.geometry().center()) != "max"
        bar.toggle_maximized()
        app.processEvents()
        assert not d.isMaximized()
        d.apply_palette(theme.LIGHT)
        assert bar.c is theme.LIGHT and bar.close_button.c is theme.LIGHT
        assert bar.minimumSizeHint().width() == 2 * wc.BUTTON_WIDTH
    finally:
        d.close()


def test_minimize_does_not_stay_lit_after_the_window_comes_back(shown):
    """Minimized from its button, the window never hears the pointer leave it: shown again, the
    button must not still look hovered."""
    app = QApplication.instance()
    w = shown("photos")
    bar = w.title_bar
    bar.min_button.setAttribute(Qt.WA_UnderMouse, True)
    assert bar.min_button.hot()
    w.showMinimized()
    app.processEvents()
    w.showNormal()
    app.processEvents()
    assert not bar.min_button.hot() and bar.min_button.colours()[0] is None
