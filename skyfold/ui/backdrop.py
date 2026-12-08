"""Windows' own frame around Skyfold's windows, in Skyfold's colours.

On Windows 11 the title bar takes the window's own background colour and a hairline border, and a
dark theme gets a dark title bar (Windows 10 2004+ honours the dark title bar too). Without this, a
dark Skyfold window had a white Windows title bar on top: the clearest "not quite finished" sign.
Everything here is cosmetic: any failure leaves Windows' default frame.
"""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget

from .tokens import GLASS  # the family's glass layers (sky-tokens.json: glass.light/dark/stealth/oled)

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def native_window() -> bool:
    """Whether Qt's windows are real Windows windows. Under the "offscreen" platform (tests, CI,
    screenshots) winId() is a made-up number 1, 2, 3…, which must never reach a Windows call as a
    window handle."""
    if sys.platform != "win32":
        return False
    try:
        from PySide6.QtGui import QGuiApplication

        return QGuiApplication.platformName() == "windows"
    except Exception:  # noqa: BLE001
        return False


def _colorref(c: QColor) -> int:
    return c.red() | (c.green() << 8) | (c.blue() << 16)


def match_frame(widget: QWidget, background: str | None = None, text: str | None = None,
                border: str | None = None) -> bool:
    """Colour the window's title bar and border like its content. background/text/border are
    '#rrggbb' (default: the widget's palette). Returns whether Windows took it."""
    if not native_window():
        return False
    try:
        import ctypes

        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        pal = widget.palette()
        bg = QColor(background) if background else pal.window().color()
        fg = QColor(text) if text else pal.windowText().color()
        dark = ctypes.c_int(1 if bg.lightness() < 128 else 0)
        ok = dwm.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark),
                                       ctypes.sizeof(dark)) == 0
        for attr, colour in ((DWMWA_CAPTION_COLOR, bg), (DWMWA_TEXT_COLOR, fg),
                             (DWMWA_BORDER_COLOR, QColor(border) if border else bg.darker(118) if dark.value
                              else bg.darker(112))):
            value = ctypes.c_uint(_colorref(colour))
            # Windows 10 doesn't know the caption/text/border colours: it says so, nothing changes
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
        return ok
    except Exception:  # noqa: BLE001 - purely cosmetic
        return False


DWMWA_SYSTEMBACKDROP_TYPE = 38
BACKDROPS = {"mica": 2, "acrylic": 3, "mica_alt": 4}


def glass_supported() -> bool:
    """Windows 11 22H2 or later, with Windows' own "Transparency effects" switched on (Settings →
    Personalization → Colors): only then do Skyfold's windows show the desktop through them."""
    if sys.platform != "win32":
        return False
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() != "windows":  # (offscreen renders: screenshots, tests)
            return False
        if sys.getwindowsversion().build < 22621:
            return False
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "EnableTransparency")[0] == 1
    except (OSError, AttributeError, ValueError):
        return False


def frame_margins() -> tuple[int, int, int, int]:
    """How far Windows' frame reaches into the window for the material (left, right, top, bottom):
    from the bottom edge up, further than any window is tall, and nothing from the top.

    Not the usual -1 all round ("the whole window is frame"): with the frame extended from the top,
    Windows draws the caption buttons of a maximized window as tall as in a normal one, although the
    maximized title bar is thinner. Minimize, maximize and close then sat lower than in every other
    window and their highlight hung below the title bar, over the window's content (at 200 %: buttons
    57 px tall in a title bar of 45). From the bottom, the material fills the window just the same."""
    return 0, 0, 0, FRAME_FILL


FRAME_FILL = 0x7FFF  # (taller than any screen)


def apply_backdrop(widget: QWidget, kind: str = "acrylic", dark: bool = True) -> bool:
    """Ask Windows for its acrylic (a popup: the tray panel) or Mica (a window) material behind the
    widget, which must have Qt.WA_TranslucentBackground. Returns whether Windows took it."""
    if not native_window():
        return False
    try:
        import ctypes

        class MARGINS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        mode = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(mode), ctypes.sizeof(mode))
        m = MARGINS(*frame_margins())
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
        value = ctypes.c_int(BACKDROPS.get(kind, 3))
        return dwm.DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(value),
                                         ctypes.sizeof(value)) == 0
    except Exception:  # noqa: BLE001 - purely cosmetic
        return False


def glass_colours(c: dict[str, str], dark: bool) -> dict[str, str]:
    """The layers over the window material: a tint over the whole window, then cards, the footer,
    hover and control fills, all partly see-through (rgba).

    The tint is about as dense as the design's material (80 % over the blurred desktop): enough for
    small text to stay readable over a bright wallpaper. OLED is its own, much blacker material,
    so it stays clearly apart from Dark."""
    from .glass import OLED_BG

    if c.get("bg", "").lower() == OLED_BG:  # OLED (and OLED Stealth): nearly black glass
        return dict(GLASS["oled"])
    if dark:  # Stealth's tint is a neutral grey, Dark's a little blue
        return dict(GLASS["stealth" if "glass_tint" in c else "dark"])
    return dict(GLASS["light"])


def rgba(text: str) -> QColor:
    """'rgba(30, 33, 39, 185)' as a QColor."""
    r, g, b, a = (int(x) for x in text.strip()[5:-1].split(","))
    return QColor(r, g, b, a)
