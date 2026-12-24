"""Light/dark palettes that follow the Windows theme.

Design tokens (1.1 redesign, "Skyfold as part of Windows 11"): a window is one calm surface (Mica on
Windows 11 where a window turns it on); content sits on quiet cards with a hairline stroke instead
of boxes; one accent for actions, focus and the current place; pink, blue, amber and violet only
mark the four services. Type: Inter, 12/14/16/20/28 px; spacing on a 4 px rhythm;
corners 6 (controls), 8 (cards), 12 (windows); shadows only on what floats.
"""

from __future__ import annotations

import atexit
import shutil
import sys
import tempfile
from pathlib import Path
from tempfile import mkdtemp

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication

from . import tokens as D
from .tokens import DARK, HUES, LIGHT, OLED, OLED_STEALTH, STEALTH, THEME_NAMES

# The palettes (LIGHT, DARK, OLED, STEALTH, OLED_STEALTH) are the Sky family's tokens: skyfold/ui/sky-tokens.json,
# read by tokens.py. Windows 11-like: the window a soft grey (light) or graphite (dark), cards and fields a
# step apart with hairline strokes. Stealth is Skyfold without colour: near-black graphite, every icon and
# service the same grey, the main button a quiet grey with light text; only errors stay red (so they are
# never missed), and the warning is a warm off-white. OLED Stealth: the same, on true black.

ACCENT = LIGHT["accent"]

# Each service keeps one colour everywhere (panel tiles, Settings, the website): Photos pink, Drive
# blue, Notes amber, Safari bookmarks violet. Darker shades on the light theme keep icons readable.
SERVICE_COLORS = {
    kind: {"photo": h["pink"], "folder": h["blue"], "note": h["amber"], "bookmark": h["violet"]}
    for kind, h in HUES.items()
}


def theme_kind(c: dict[str, str]) -> str:
    if c is OLED:
        return "oled"
    if c is STEALTH or c is OLED_STEALTH:
        return "stealth"
    return "light" if c is LIGHT or c.get("bg") == LIGHT["bg"] else "dark"


def monochrome(c: dict[str, str]) -> bool:
    """Stealth: no colour of its own anywhere (status colours come from the palette, not fixed ones)."""
    return c is STEALTH or c is OLED_STEALTH


def service_color(c: dict[str, str], glyph_name: str) -> str | None:
    """The colour of a service glyph (photo, folder, note, bookmark) on this palette; None for others."""
    return SERVICE_COLORS[theme_kind(c)].get(glyph_name)


def selection_tint(c: dict[str, str]) -> QColor:
    """Quiet persistent selection. Keep the normal text and a separate solid marker."""
    tile = D.TOKENS["hover_tile"]
    tint = QColor(c["fill"])
    strength = tile["in_use"]["fill_alpha"]
    if theme_kind(c) == "light":
        strength = round(strength * tile["fill_scale_light"])
    elif monochrome(c):
        strength = tile["row"]["fill_alpha"]
    tint.setAlpha(strength)
    return tint


def paint_selection_marker(p: QPainter, rect, ink: QColor) -> None:
    """Give every selected row a shape cue even when the tint is hard to see."""
    width, length = D.METRIC["marker"], min(rect.height(), D.METRIC["tab_glyph"])
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(ink)
    p.drawRoundedRect(QRectF(rect.left(), QRectF(rect).center().y() - length / 2, width, length),
                      width / 2, width / 2)
    p.restore()


def high_contrast() -> bool:
    try:
        hints = QApplication.styleHints()  # kept in a variable: a temporary would be deleted too soon
        acc = hints.accessibility()
        return acc.contrastPreference() == Qt.ContrastPreference.HighContrast
    except Exception:  # noqa: BLE001 - older Qt
        return False


def contrast_colors() -> dict[str, QColor] | None:
    """The Windows contrast theme's own colours (window, text, highlight, highlighted text), or
    None when no contrast theme is on. Read from Windows itself: Skyfold's palette replaces Qt's."""
    if not high_contrast():
        return None
    pal = QApplication.style().standardPalette()
    out = {"window": pal.color(QPalette.Base), "text": pal.color(QPalette.Text),
           "high": pal.color(QPalette.Highlight), "high_text": pal.color(QPalette.HighlightedText)}
    if sys.platform == "win32":
        try:
            import ctypes

            get = ctypes.windll.user32.GetSysColor

            def col(i: int) -> QColor:
                v = get(i)
                return QColor(v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)

            out = {"window": col(5), "text": col(8), "high": col(13), "high_text": col(14)}
        except Exception:  # noqa: BLE001
            pass
    return out


def state_color(c: dict[str, str], state: str) -> str:
    """Text/icon colour of a sync state on this palette (readable on its surfaces)."""
    return {"idle": c["ok"], "syncing": c["accent_fg"], "paused": c["warn"], "offline": c["offline"],
            "error": c["err"], "auth": c["err"], "setup": c["warn"], "attention": c["warn"],
            "note": c["offline"]}.get(state, c["ok"])


def is_dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:
        return False


THEMES = THEME_NAMES  # the family's order and English names (keys saved, names shown)


def palette(mode: str = "system") -> dict[str, str]:
    if mode == "oled":
        return OLED
    if mode == "stealth":
        return STEALTH
    if mode == "oled_stealth":
        return OLED_STEALTH
    if mode == "light":
        return LIGHT
    if mode == "dark":
        return DARK
    return DARK if is_dark() else LIGHT


_image_dir: Path | None = None


def _images() -> Path:
    """A folder of our own (new and private to this run) for the small images style sheets need: a
    file someone else has in the temp folder is never written over."""
    global _image_dir
    if _image_dir is None or not _image_dir.is_dir():
        _image_dir = Path(mkdtemp(prefix="skyfold-ui-", dir=tempfile.gettempdir()))
        atexit.register(shutil.rmtree, _image_dir, True)
    return _image_dir


def chevron_file(color: str) -> str:
    """Combo-box arrow drawn once into a PNG of our own (QSS can only reference image files)."""
    path = _images() / f"chevron_{color.lstrip('#')}.png"
    if not path.exists():
        pm = QPixmap(24, 24)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), D.STROKE["chevron"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(6, 9), QPointF(12, 15), QPointF(18, 9)])
        p.end()
        pm.save(str(path))
    return path.as_posix()


def branch_file(color: str, open_: bool) -> str:
    """A tree's expand arrow as the app's thin chevron (right when closed, down when open), instead of
    the style's small filled triangle. Drawn at 1x and 2x (Qt picks "@2x" on high-DPI screens)."""
    name = f"branch_{'open' if open_ else 'closed'}_{color.lstrip('#')}"
    base = _images() / f"{name}.png"
    for scale, path in ((1, base), (2, _images() / f"{name}@2x.png")):
        if path.exists():
            continue
        pm = QPixmap(16 * scale, 16 * scale)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(scale, scale)
        p.setPen(QPen(QColor(color), D.STROKE["icon"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if open_:
            p.drawPolyline([QPointF(4.5, 6.5), QPointF(8, 10), QPointF(11.5, 6.5)])
        else:
            p.drawPolyline([QPointF(6.5, 4.5), QPointF(10, 8), QPointF(6.5, 11.5)])
        p.end()
        pm.save(str(path))
    return base.as_posix()


def mark_file(color: str, kind: str) -> str:
    """Tick ("check") or dash ("part") for tree check boxes, drawn into a temp PNG like the chevron."""
    path = _images() / f"{kind}_{color.lstrip('#')}.png"
    if not path.exists():
        pm = QPixmap(32, 32)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), D.STROKE["dash"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if kind == "check":
            p.drawPolyline([QPointF(8, 16.5), QPointF(13.5, 22), QPointF(24, 10.5)])
        else:
            p.drawLine(QPointF(9, 16), QPointF(23, 16))
        p.end()
        pm.save(str(path))
    return path.as_posix()


def qpalette(c: dict[str, str]) -> QPalette:
    pal = QPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.Base, "surface"), (QPalette.AlternateBase, "surface2"),
                      (QPalette.Button, "surface2"), (QPalette.Text, "text"), (QPalette.WindowText, "text"),
                      (QPalette.ButtonText, "text"), (QPalette.Highlight, "accent"), (QPalette.Link, "accent_fg"),
                      (QPalette.ToolTipBase, "surface"), (QPalette.ToolTipText, "text"),
                      (QPalette.PlaceholderText, "muted")):
        pal.setColor(role, QColor(c[key]))
    pal.setColor(QPalette.HighlightedText, QColor(c["accent_text"]))
    return pal


def _rgba(c: QColor, alpha: float) -> str:
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {max(0, min(255, int(alpha * 255)))})"


def accent_fill(colour: str, alpha: float = 1.0) -> str:
    """The main buttons' fill: the accent with a little light at the top, as on Windows 11's accent
    buttons (alpha < 1: see-through over Windows' blur)."""
    base = QColor(colour)
    return (f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {_rgba(base.lighter(112), alpha)}, "
            f"stop:1 {_rgba(base, alpha)})")


def accent_edges(colour: str, alpha: float = 1.0) -> str:
    """Their edge: lighter along the top, darker along the bottom (a button that stands up a little)."""
    base = QColor(colour)
    return (f"border: {D.METRIC['hairline']}px solid {_rgba(base, alpha)}; border-top-color: {_rgba(base.lighter(135), min(1.0, alpha + 0.1))}; "
            f"border-bottom-color: {_rgba(base.darker(122), min(1.0, alpha + 0.1))};")


def focus_rules(c: dict[str, str]) -> str:
    """The keyboard focus of buttons and fields, to put last in a window's own style sheet.

    A window over glass gives its controls see-through edges (`border-color: rgba(...)`), and a
    window's own sheet wins over the app's whatever the selector: the app's `:focus` border kept its
    2 px but took that see-through colour. Qt draws a rounded border as four sides and four corners
    that overlap where they meet, over the control's own fill: in a see-through colour the overlaps
    and the fill show as steps round the corners, and the ring was hardly visible. Said again here
    in the solid colours, the ring is one smooth, clearly visible line."""
    ring, text, accent = c["focus_ring"], c["text"], c["accent"]
    return (
        f"QPushButton:focus, QToolButton#Bar:focus {{ border: {D.SPACE['xxs']}px solid {ring}; }}"
        f"QPushButton#Primary:focus, QPushButton#Destructive:focus, QToolButton#Bar[primary=\"true\"]:focus, QToolButton#Bar[wide=\"true\"]:focus"
        f" {{ border: {D.SPACE['xxs']}px solid {text}; }}"
        # (text-only links have no frame in the app's sheet: none here either)
        "QPushButton#Link:focus, QPushButton#ListLink:focus { border: none; text-decoration: underline; }"
        f"QLineEdit:focus, QSpinBox:focus {{ border-bottom: {D.SPACE['xxs']}px solid {accent}; }}")


def use_app_theme(c: dict[str, str]) -> str:
    """The app's theme now: the logo follows it (never a window's own theme), and its style sheet."""
    from . import icons

    icons.LOGO_MONO = monochrome(c)
    return stylesheet(c)


def action_pair(c: dict, role: str, *, hot: bool = False, down: bool = False) -> tuple[str, str]:
    """Pre-blend the tray tint on glass so the label stays readable over any wallpaper."""
    return D.action_colors(c, role, hot=hot, down=down)[:2]


def action_style(c: dict, selector: str, role: str) -> str:
    result = []
    for state in ("", ":hover", ":pressed"):
        fill, text, edge = D.action_colors(c, role, hot=state == ":hover", down=state == ":pressed")
        result.append(f"{selector}{state} {{ background: {fill}; color: {text}; border-color: {edge}; }}")
    # Window-local sheets override the application stylesheet, including disabled buttons.
    result.append(f"{selector}:disabled {{ background: {c['track']}; border-color: {c['track']}; color: {c['disabled']}; }}")
    return "\n".join(result)


def tray_action_style(c: dict) -> str:
    return (action_style(c, 'QToolButton#Bar[primary="true"]', 'primary') + "\n"
            + action_style(c, 'QToolButton#Bar[wide="true"]', 'destructive'))


def stylesheet(c: dict[str, str]) -> str:
    """The style sheet for a palette. Pure: a window with its own theme (Notes) changes nothing else."""
    chev = chevron_file(c["muted"])
    check_fill, check_ink = action_pair(c, "primary")
    tick, dash = mark_file(check_ink, "check"), mark_file(check_ink, "part")
    return f"""
QTreeView {{ background: {c['surface']}; border: {D.METRIC['hairline']}px solid {c['border']}; border-radius: {D.RADIUS['card']}px; padding: {D.SPACE['xs']}px; }}
QTreeView {{ outline: 0; }}
QTreeView::item {{ padding: {D.SPACE['xs']}px {D.SPACE['xxs']}px; border: none; }}
QTreeView::item:hover, QTreeView::item:selected {{ background: {c['hover']}; color: {c['text']}; border-radius: {D.RADIUS['control']}px; }}
QTreeView::branch:has-children:closed {{ image: url("{branch_file(c['muted'], False)}"); }}
QTreeView::branch:has-children:open {{ image: url("{branch_file(c['muted'], True)}"); }}
QTreeView::indicator {{ width: {D.SPACE['l']}px; height: {D.SPACE['l']}px; border-radius: {D.RADIUS['menu_item']}px; border: {D.METRIC['outline']}px solid {c['border_strong']}; background: transparent; }}
QTreeView::indicator:checked {{ background: {check_fill}; border-color: {check_ink}; image: url("{tick}"); }}
QTreeView::indicator:indeterminate {{ background: {check_fill}; border-color: {check_ink}; image: url("{dash}"); }}
* {{ font-family:{D.stack('text')}; font-size: {D.PT['body']}pt; color: {c['text']}; }}
QToolTip {{ background: {c['surface']}; color: {c['text']}; border: {D.METRIC['hairline']}px solid {c['border']};
  padding: {D.SPACE['xs']}px {D.SPACE['s']}px; font-size: {D.PT['caption']}pt; }}
QWidget#Root, QDialog {{ background: {c['bg']}; }}
QWidget#Footer {{ background: {c['bg']}; border-top: {D.METRIC['hairline']}px solid {c['border']}; }}
QWidget#NavPane {{ background: {c['bg']}; border: none; }}
QDialog QFrame#Card {{ background: {c['group']}; border: {D.METRIC['hairline']}px solid {c['border']}; border-radius: {D.RADIUS['card']}px; }}
QDialog QLabel#Section {{ font-size: {D.PT['tiny']}pt; letter-spacing: {D.METRIC['fine']}px; }}
QFrame#Card, QFrame#Tile {{ background: {c['group']}; border: {D.METRIC['hairline']}px solid {c['border']}; border-radius: {D.RADIUS['card']}px; }}
QFrame#Card[hot="true"] {{ background: {c['hover']}; }}
SoftCard {{ qproperty-fill: {c['group']}; qproperty-stroke: {c['border']};
  qproperty-shade: {D.css_layer('black_16') if QColor(c['bg']).lightness() > 128 else D.css_layer('black_70')}; }}
SoftCard[hot="true"] {{ qproperty-fill: {c['hover']}; }}
SoftCard#SetCard[hot="true"] {{ qproperty-fill: {c['surface2'] if c['bg'] != c['group'] else c['hover']}; }}
ServiceRow#Row {{ background: transparent; border: none;
  qproperty-hoverFill: {c['hover']}; qproperty-ringColor: {c['focus_ring']}; }}
QFrame#Storage {{ background: transparent; border: {D.SPACE['xxs']}px solid transparent; border-radius: {D.RADIUS['card']}px; }}
QFrame#Storage:focus {{ border-color: {c['focus_ring']}; }}
QLabel#Brand {{ background: {c['accent_soft']}; border-radius: {D.RADIUS['brand_tile']}px; }}
QLabel#SvcTile {{ background: {c['tile']}; border-radius: {D.RADIUS['tile_small']}px; }}
QFrame#BottomBar {{ background: {c['bg']}; border: none; border-top: {D.METRIC['hairline']}px solid {c['border']};
    border-bottom-left-radius: {D.RADIUS['window']}px; border-bottom-right-radius: {D.RADIUS['window']}px; }}
QToolButton#Bar {{ background: transparent; border: {D.METRIC['hairline']}px solid transparent; border-radius: {D.RADIUS['card']}px; padding: 0;
    min-width: {D.SPACE['xxl']}px; max-width: {D.SPACE['xxl']}px; min-height: {D.SPACE['xxl']}px; max-height: {D.SPACE['xxl']}px; color: {c['muted']}; }}
QToolButton#Bar:hover {{ background: {c['hover']}; border-color: {c['border']}; color: {c['text']}; }}
QToolButton#Bar:pressed {{ background: {c['surface2']}; color: {c['muted']}; }}
QToolButton#Bar:disabled {{ color: {c['disabled']}; }}
QToolButton#Bar:focus {{ border: {D.SPACE['xxs']}px solid {c['focus_ring']}; }}
QToolButton#Bar::menu-indicator {{ image: none; width: 0; }}
QToolButton#Bar[primary="true"], QToolButton#Bar[wide="true"] {{ font-size: {D.PT['label']}pt; font-weight: 600;
    padding: 0 {D.SPACE['m']}px; min-width: {D.METRIC['filter']}px; max-width: {D.SIZE['tray_panel']['width']}px; }}
{tray_action_style(c)}
QToolButton#Bar[wide="true"]:focus {{ border: {D.SPACE['xxs']}px solid {c['text']}; }}
QToolButton#Bar[primary="true"]:focus {{ border: {D.SPACE['xxs']}px solid {c['text']}; }}
QFrame#FileTile {{ background: transparent; border: none; }}
QLabel#RowTitle {{ font-size: {D.PT['label']}pt; font-weight: 600; }}
QLabel#ActTitle {{ font-size: {D.PT['body']}pt; font-weight: 400; }}
QLabel#ActWhen {{ font-family:{D.stack('mono')}; font-size: {D.PT['time']}pt; color: {c.get('muted2', c['muted'])}; }}
QLabel#ListHead {{ font-size: {D.PT['caption']}pt; font-weight: 600; color: {c.get('muted2', c['muted'])}; }}
QPushButton#ListLink {{ background: transparent; border: none; color: {c['accent_fg']}; font-size: {D.PT['secondary']}pt; font-weight: 600;
    padding: 0; min-height: 0; }}
QPushButton#ListLink:hover {{ text-decoration: underline; }}
QLabel#PanelTitle {{ font-family:{D.stack('display')}; font-size: {D.PT['panel']}pt; font-weight: 600; }}
QLabel#HeroTitle {{ font-family:{D.stack('display')}; font-size: {D.PT['body']}pt; font-weight: 600; }}
QLabel#Amount {{ font-family:{D.stack('mono')}; font-size: {D.PT['amount']}pt; font-weight: 600; color: {c['muted']}; }}
QLabel#StatusLine {{ font-size: {D.PT['caption']}pt; color: {c['muted']}; }}
QLabel#HeroText {{ font-size: {D.PT['amount']}pt; color: {c['muted']}; }}
QLabel#HeroMono {{ font-family:{D.stack('mono')}; font-size: {D.PT['amount']}pt; color: {c['muted']}; }}
QLabel#Lead {{ font-size: {D.PT['body']}pt; color: {c['muted']}; }}
QLabel#HeroBig {{ font-family:{D.stack('display')}; font-size: {D.PT['hero']}pt; font-weight: 600; }}
QLabel#OptionTitle {{ font-size: {D.PT['label']}pt; font-weight: 600; }}
QLineEdit#PathField {{ font-family:{D.stack('mono')}; font-size: {D.PT['amount']}pt; min-height: {D.METRIC['field']}px;
    border-bottom: {D.SPACE['xxs']}px solid {c['accent']}; }}
QLabel#Mono {{ font-family:{D.stack('mono')}; font-size: {D.PT['caption']}pt; color: {c.get('muted2', c['muted'])}; }}
QFrame#Sep {{ background: {c['border']}; border: none; max-height: {D.METRIC['hairline']}px; min-height: {D.METRIC['hairline']}px; }}
QFrame#Warn {{ background: {c['warn_bg']}; border: {D.METRIC['hairline']}px solid {c['warn_border']}; border-radius: {D.RADIUS['card']}px; }}
QFrame#Err  {{ background: {c['err_bg']};  border: {D.METRIC['hairline']}px solid {c['err_border']};  border-radius: {D.RADIUS['card']}px; }}
QFrame#Info {{ background: {c['accent_soft']}; border: {D.METRIC['hairline']}px solid {c['accent_soft_border']}; border-radius: {D.RADIUS['card']}px; }}
QFrame#Info QLabel {{ color: {c['accent_fg']}; }}
QFrame#Info QPushButton {{ background: transparent; border: {D.METRIC['hairline']}px solid {c['accent_fg']}; color: {c['accent_fg']}; }}
QFrame#Info QPushButton:hover {{ background: {c['surface']}; }}
QFrame#Warn QLabel {{ color: {c['warn_text']}; }}
QFrame#Err QLabel {{ color: {c['err_text']}; }}
QFrame#Warn QPushButton {{ background: transparent; border: {D.METRIC['hairline']}px solid {c['warn_text']}; color: {c['warn_text']}; }}
QFrame#Err QPushButton  {{ background: transparent; border: {D.METRIC['hairline']}px solid {c['err_text']};  color: {c['err_text']}; }}
QFrame#Warn QPushButton:hover {{ background: {c['surface']}; }}
QFrame#Err QPushButton:hover  {{ background: {c['surface']}; }}
QLabel#Title {{ font-family:{D.stack('display')}; font-size: {D.PT['title']}pt; font-weight: 600; }}
QLabel#H2 {{ font-family:{D.stack('display')}; font-size: {D.PT['heading']}pt; font-weight: 600; }}
QLabel#Big {{ font-family:{D.stack('display')}; font-size: {D.PT['title']}pt; font-weight: 600; }}
QLabel#Section {{ font-size: {D.PT['fine']}pt; font-weight: 600; color: {c['muted']}; }}
QLabel#Small {{ font-size: {D.PT['caption']}pt; }}
QLabel#Legend {{ font-size: {D.PT['caption']}pt; color: {c['muted']}; }}
QFrame#ActRow {{ background: transparent; border: none; border-radius: {D.RADIUS['control']}px; }}
QFrame#ActRow[link="true"]:hover {{ background: {c['hover']}; }}
QFrame#ActRow:focus {{ border: {D.SPACE['xxs']}px solid {c['focus_ring']}; }}
QLabel#Muted, QLabel#Hint {{ font-size: {D.PT['amount']}pt; color: {c.get('muted2', c['muted'])}; }}
QLabel#ErrorText {{ color: {c['err_text']}; }}
QLabel#WarnText {{ color: {c['warn_text']}; }}
QFrame#Option {{ background: {c['group']}; border: {D.METRIC['hairline']}px solid {c['border']}; border-radius: {D.RADIUS['card']}px; }}
QFrame#Option:hover {{ background: {c['hover']}; }}
QFrame#Option[selected="true"] {{ border: {D.SPACE['xxs']}px solid {c['accent']}; background: {c['accent_soft']}; }}
QFrame#Option:focus {{ border: {D.SPACE['xxs']}px solid {c['focus_ring']}; }}
QFrame#Device {{ background: transparent; border: none; border-radius: {D.RADIUS['card']}px; }}
QLabel#DotOff {{ border: {D.SPACE['xxs']}px solid {c['border_strong']}; border-radius: {D.RADIUS['tile_small']}px; background: transparent; }}
QLabel#DotOn  {{ border: {D.METRIC['compact_pad']}px solid {c['accent']}; border-radius: {D.RADIUS['tile_small']}px; background: {D.INK['paper']}; }}

QPushButton {{ background: {c['surface']}; border: {D.METRIC['hairline']}px solid {c['border']}; border-bottom-color: {c['border_strong']};
    border-radius: {D.RADIUS['control']}px; padding: 0 {D.METRIC['glyph']}px; min-height: {D.SPACE['xxl']}px; font-size: {D.PT['caption']}pt; font-weight: 600; outline: none; }}
QPushButton:hover {{ background: {c['hover']}; }}
QPushButton:pressed {{ background: {c['surface2']}; color: {c['muted']}; }}
QPushButton:focus {{ border: {D.SPACE['xxs']}px solid {c['focus_ring']}; }}
QPushButton:disabled {{ color: {c['disabled']}; background: {c['surface2']}; border-color: {c['border']}; }}
{action_style(c, 'QPushButton#Primary', 'primary')}
QPushButton#Primary {{ font-weight: 600; }}
QPushButton#Primary:focus {{ border: {D.SPACE['xxs']}px solid {c['text']}; }}
QPushButton#Danger {{ color: {c['err_text']}; }}
QPushButton#Danger:hover {{ border-color: {c['err_border']}; background: {c['err_bg']}; }}
QPushButton#Danger:disabled {{ color: {c['disabled']}; }}
QLabel:disabled {{ color: {c['disabled']}; }}
QPushButton#Link {{ background: transparent; border: none; color: {c['accent_fg']}; padding: 0 {D.SPACE['xxs']}px; text-align: left; }}
QPushButton#Link:hover {{ text-decoration: underline; }}
QPushButton#Link:disabled {{ color: {c['disabled']}; }}
QToolButton {{ background: transparent; border: none; border-radius: {D.RADIUS['control']}px; padding: 0; min-width: {D.SPACE['xxl']}px; min-height: {D.SPACE['xxl']}px; }}
QToolButton:hover {{ background: {c['hover']}; }}
QToolButton:pressed {{ background: {c['surface2']}; }}
QToolButton:focus {{ border: {D.METRIC['hairline']}px solid {c['accent']}; }}
QLabel#Hint:disabled, QLabel#Muted:disabled {{ color: {c['disabled']}; }}

QLineEdit, QSpinBox, QComboBox {{ background: {c['surface']}; border: {D.METRIC['hairline']}px solid {c['border']};
    border-bottom-color: {c['border_strong']}; border-radius: {D.RADIUS['control']}px; padding: 0 {D.METRIC['gutter']}px; min-height: {D.SPACE['xxl']}px;
    selection-background-color: {c['accent']}; selection-color: {c['accent_text']}; }}
QLineEdit {{ placeholder-text-color: {c['muted']}; }}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{ background: {c['surface2']}; }}
QLineEdit:focus, QSpinBox:focus {{ border-bottom: {D.SPACE['xxs']}px solid {c['accent']}; }}
QComboBox:on {{ background: {c['surface2']}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {c['disabled']}; background: {c['surface2']};
    border-color: {c['border']}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}
QSpinBox QLineEdit {{ border: none; padding: 0; min-height: 0; background: transparent; }}
QComboBox {{ padding-right: {D.METRIC['list_row']}px; combobox-popup: 0; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: {D.METRIC['compact_row']}px; border: none; }}
QComboBox::down-arrow {{ image: url("{chev}"); width: {D.SPACE['m']}px; height: {D.SPACE['m']}px; }}
QComboBoxPrivateContainer {{ background: transparent; border: none; }}
QProgressBar {{ background: {c['track']}; border: none; border-radius: {D.RADIUS['progress']}px; min-height: {D.SPACE['xs']}px; max-height: {D.SPACE['xs']}px; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: {D.RADIUS['progress']}px; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: {D.METRIC['inset']}px {D.SPACE['xs']}px; border-bottom: {D.METRIC['hairline']}px solid {c['border']}; }}
QListWidget#Nav {{ font-size: {D.PT['body']}pt; }}
QLabel#StorageHead {{ font-size: {D.PT['body']}pt; color: {c['muted']}; }}
QLabel#StorageBig {{ font-family:{D.stack('mono')}; font-size: {D.PT['title']}pt; font-weight: 600; }}
QLabel#PageTitle {{ font-family:{D.stack('display')}; font-size: {D.PT['page']}pt; font-weight: 600; padding-bottom: {D.SPACE['xxs']}px; }}
QLabel#GroupLabel {{ font-size: {D.PT['body']}pt; font-weight: 600; }}
QLabel#SetTitle {{ font-size: {D.PT['body']}pt; font-weight: 600; }}
QLabel#SetHead {{ font-family:{D.stack('display')}; font-size: {D.PT['card']}pt; font-weight: 600; }}
QLabel#SetSub {{ font-size: {D.PT['amount']}pt; color: {c.get('muted2', c['muted'])}; }}
QLabel#InfoLine {{ font-size: {D.PT['label']}pt; color: {c['muted']}; }}
QLabel#WhoName {{ font-size: {D.PT['body']}pt; font-weight: 600; }}
QLabel#WhoSub {{ font-size: {D.PT['caption']}pt; color: {c.get('muted2', c['muted'])}; }}
QLabel#SetTitle:disabled, QLabel#SetHead:disabled, QLabel#GroupLabel:disabled, QLabel#SetSub:disabled,
QLabel#InfoLine:disabled {{ color: {c['disabled']}; }}
QLabel#TabTitle {{ font-family:{D.stack('display')}; font-size: {D.PT['title']}pt; font-weight: 600; }}
QLabel#RowLabel {{ font-size: {D.PT['body']}pt; }}
QLabel#PartValue {{ font-family:{D.stack('mono')}; font-size: {D.PT['body']}pt; font-weight: 600; }}
QLabel#RowHead {{ font-family:{D.stack('display')}; font-size: {D.PT['card']}pt; font-weight: 600; }}
QLabel#RowSub {{ font-size: {D.PT['amount']}pt; color: {c.get('muted2', c['muted'])}; }}
QLabel#SectionLabel {{ font-size: {D.PT['body']}pt; font-weight: 600; }}
QLabel#RowLabel:disabled, QLabel#RowHead:disabled, QLabel#RowSub:disabled,
QLabel#SectionLabel:disabled {{ color: {c['disabled']}; }}
QFrame#RowLine {{ background: {c['border']}; border: none; margin: 0 {D.SPACE['xs']}px; }}
QFrame#SetRow {{ background: transparent; }}
ClickCard#LinkRow {{ qproperty-fill: transparent; qproperty-stroke: transparent; qproperty-shade: transparent; }}
ClickCard#LinkRow[hot="true"] {{ qproperty-fill: {c['hover']}; }}
QToolButton#CloseX {{ background: transparent; border: none; border-radius: {D.RADIUS['control']}px; }}
QToolButton#CloseX:hover {{ background: {c['hover']}; }}
QListWidget#Nav::item {{ border: none; border-radius: {D.RADIUS['control']}px; padding: 0 {D.SPACE['m']}px; margin: {D.METRIC['hairline']}px 0; color: {c['text']}; }}
QListWidget#Nav::item:hover {{ background: {c['hover']}; }}
QListWidget#Nav::item:selected {{ background: {c['surface'] if QColor(c['bg']).lightness() > 128 else c['tile']}; color: {c['text']}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: {D.METRIC['gutter']}px; margin: {D.SPACE['xxs']}px; }}
QScrollBar::handle:vertical {{ background: {c['border_strong']}; border-radius: {D.RADIUS['scroll_thumb']}px; min-height: {D.METRIC['list_row']}px; margin: 0 {D.SPACE['xxs']}px; }}
QScrollBar::handle:vertical:hover {{ background: {c['muted']}; margin: 0; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QMenu {{ menu-scrollable: 1; background: {c['surface']}; border: {D.METRIC['hairline']}px solid {c['border']}; border-radius: {D.RADIUS['card']}px; padding: {D.SIZE['menu']['padding']}px; }}
QMenu::item {{ min-height: {D.METRIC['mini_action']}px; padding: {D.METRIC['inset']}px {D.METRIC['compact_row']}px {D.METRIC['inset']}px {D.SPACE['m']}px; border-radius: {D.RADIUS['menu_item']}px; }}
QMenu::item:selected {{ background: {c['hover']}; }}
QMenu::item:disabled {{ color: {c['disabled']}; }}
QMenu::separator {{ height: {D.METRIC['hairline']}px; background: {c['border']}; margin: {D.SPACE['xs']}px {D.SPACE['s']}px; }}
""" + (f"""
QDialog QFrame#Card {{ border-color: transparent; background: {c['group']}; }}
SoftCard {{ qproperty-stroke: transparent; }}
QFrame#BottomBar {{ background: {c['bg']}; }}
QLabel#DotOn {{ background: {c['accent_text']}; }}
""" if c is OLED or c is OLED_STEALTH else "")
