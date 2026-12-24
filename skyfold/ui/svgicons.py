"""Skyfold's line icons (the 1.1 design): one set, drawn on a 20 x 20 grid with 1.6 px round strokes
and a soft fill of the same colour in the closed shape. Rendered sharp at any scale from SVG; the colour is given
per use (service colours, accent, muted text)."""

from __future__ import annotations

import functools

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap

from . import tokens as D

ICONS: dict[str, str] = {
    "photo": '<rect x="2.5" y="3" width="15" height="14" rx="3.5"/><circle cx="7.2" cy="7.6" r="1.4"/><path d="M3 14.4l3.5-3.3a1.7 1.7 0 0 1 2.3 0l5.6 5.6M11.7 13.9l1.5-1.4a1.7 1.7 0 0 1 2.3 0l1.8 1.7"/>',
    "folder": '<path d="M2.5 15V5.6a2 2 0 0 1 2-2h2.7a2 2 0 0 1 1.5.7l1.1 1.3h5.7a2 2 0 0 1 2 2V15a2 2 0 0 1-2 2h-11a2 2 0 0 1-2-2z"/><path d="M2.5 9.2h15"/>',
    "note": '<path d="M6 2.5h8A2.5 2.5 0 0 1 16.5 5v7.5l-5 5H6A2.5 2.5 0 0 1 3.5 15V5A2.5 2.5 0 0 1 6 2.5z"/><path d="M16.3 12.5h-2.8a2 2 0 0 0-2 2v2.8M7 6.8h6M7 10.2h3.2"/>',
    "bookmark": '<path d="M7 2.8h6a2 2 0 0 1 2 2v11.4a.8.8 0 0 1-1.25.65L10 14.2l-3.75 2.65A.8.8 0 0 1 5 16.2V4.8a2 2 0 0 1 2-2z"/><path d="M8 6.6h4"/>',
    # a cog with eight teeth (the earlier rays read as a sun: "theme", not "settings")
    "gear": '<path d="M8.17 4.08 L8.63 2.02 L11.37 2.02 L11.83 4.08 L12.89 4.52 L14.68 3.39 L16.61 5.32 L15.48 7.'
            '11 L15.92 8.17 L17.98 8.63 L17.98 11.37 L15.92 11.83 L15.48 12.89 L16.61 14.68 L14.68 16.61 L12.89 1'
            '5.48 L11.83 15.92 L11.37 17.98 L8.63 17.98 L8.17 15.92 L7.11 15.48 L5.32 16.61 L3.39 14.68 L4.52 12.'
            '89 L4.08 11.83 L2.02 11.37 L2.02 8.63 L4.08 8.17 L4.52 7.11 L3.39 5.32 L5.32 3.39 L7.11 4.52Z"/><cir'
            'cle cx="10" cy="10" r="2.6"/>',
    "sync": '<path d="M16.5 8.5A6.8 6.8 0 0 0 4.6 6M4 3v3.4h3.4M3.5 11.5A6.8 6.8 0 0 0 15.4 14M16 17v-3.4h-3.4"/>',
    "check": '<path d="M4.5 10.5l3.5 3.5 7.5-8"/>',
    "chevron": '<path d="M8 5l5 5-5 5"/>',
    "back": '<path d="M12 5l-5 5 5 5"/>',
    "down": '<path d="M5 8l5 5 5-5"/>',
    "pin": '<path d="M10 17.5s-5.5-4.8-5.5-9a5.5 5.5 0 0 1 11 0c0 4.2-5.5 9-5.5 9z"/><circle cx="10" cy="8.5" r="2"/>',
    "more": '<circle cx="4.6" cy="10" r="1"/><circle cx="10" cy="10" r="1"/><circle cx="15.4" cy="10" r="1"/>',
    "close": '<path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/>',
    "stop": '<rect x="5" y="5" width="10" height="10" rx="1.75"/>',  # (as tall as the capitals beside it)
    "upload": '<path d="M10 12.4V3.4M6.5 6.8L10 3.3l3.5 3.5M3.5 13v1.5A2.5 2.5 0 0 0 6 17h8a2.5 2.5 0 0 0 2.5-2.5V13"/>',
    "download": '<path d="M10 3v9.2M6.5 8.8l3.5 3.5 3.5-3.5M3.5 13v1.5A2.5 2.5 0 0 0 6 17h8a2.5 2.5 0 0 0 2.5-2.5V13"/>',
    "info": '<circle cx="10" cy="10" r="7.5"/><path d="M10 9v5M10 6.3v.2"/>',
    "error": '<circle cx="10" cy="10" r="7.5"/><path d="M10 6v5M10 13.8v.2"/>',
    "warning": '<path d="M8.6 3.7a1.6 1.6 0 0 1 2.8 0l5.7 10.4a1.6 1.6 0 0 1-1.4 2.4H4.3a1.6 1.6 0 0 1-1.4-2.4z"/><path d="M10 7.8v3.8M10 13.9v.1"/>',
    "clock": '<circle cx="10" cy="10" r="7.5"/><path d="M10 6v4.3l2.8 1.7"/>',
    "bell": '<path d="M5 8.2a5 5 0 0 1 10 0c0 3.6 1.6 4.4 1.6 5.9H3.4C3.4 12.6 5 11.8 5 8.2z"/><path d="M8.2 16.9a2.1 2.1 0 0 0 3.6 0"/>',
    "globe": '<circle cx="10" cy="10" r="7.5"/><path d="M2.5 10h15M10 2.5c2 2.2 3 4.7 3 7.5s-1 5.3-3 7.5c-2-2.2-3-4.7-3-7.5s1-5.3 3-7.5z"/>',
    "trash": '<path d="M5.1 5.8l.7 9.4a2 2 0 0 0 2 1.9h4.4a2 2 0 0 0 2-1.9l.7-9.4z"/><path d="M3.6 5.8h12.8M7.6 5.6V4.4A1.5 1.5 0 0 1 9.1 2.9h1.8a1.5 1.5 0 0 1 1.5 1.5v1.2"/>',
    "search": '<circle cx="9" cy="9" r="5"/><path d="M13 13l4 4"/>',
    "shield": '<path d="M10 2.5l6 2.3v4.6c0 3.9-2.6 6.7-6 8.1-3.4-1.4-6-4.2-6-8.1V4.8z"/>',
    "heart": '<path d="M10 16.5s-6.5-3.9-6.5-8.6A3.6 3.6 0 0 1 10 5.8a3.6 3.6 0 0 1 6.5 2.1c0 4.7-6.5 8.6-6.5 8.6z"/>',
    "pause": '<path d="M7.5 5.5v9M12.5 5.5v9"/>',
    "play": '<path d="M7 5l8 5-8 5z"/>',
    "cloud": '<path d="M6.5 15.5a3.5 3.5 0 0 1-.4-7A5 5 0 0 1 15.6 8a3.8 3.8 0 0 1-.3 7.5z"/>',
    "device": '<rect x="5.5" y="2.5" width="9" height="15" rx="2.5"/><path d="M9 14.8h2"/>',
    "file": '<path d="M6.5 2.5h5l4 4v9a2 2 0 0 1-2 2h-7a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2z"/><path d="M11.3 2.7v2.3a1.7 1.7 0 0 0 1.7 1.7h2.3"/>',
    "sliders": '<path d="M4 6h7M15 6h1M4 14h1M9 14h7"/><circle cx="13" cy="6" r="2"/><circle cx="7" cy="14" r="2"/>',
    "power": '<path d="M10 3v6"/><path d="M6 5.5a6 6 0 1 0 8 0"/>',
    "palette": '<path d="M10 2.8a7.2 7.2 0 1 0 0 14.4c1 0 1.5-.8 1.2-1.6-.5-1.2.2-2.3 1.5-2.3h1.7a2.8 2.8 0 0 0 2.8-2.8c0-4.3-3.2-7.7-7.2-7.7z"/><circle cx="6.5" cy="9" r=".9"/><circle cx="9" cy="6" r=".9"/><circle cx="12.6" cy="6.6" r=".9"/>',
    "speed": '<path d="M3.5 14a6.5 6.5 0 1 1 13 0"/><path d="M10 14l3.2-4.2"/>',
    "window": '<rect x="2.5" y="3.5" width="15" height="13" rx="3"/><path d="M2.5 7.5h15"/>',
    "compare": '<rect x="2.5" y="3.5" width="6" height="13" rx="2"/><rect x="11.5" y="3.5" width="6" height="13" rx="2"/><path d="M4.9 7.2h1.2M4.9 10h1.2M13.9 7.2h1.2M13.9 10h1.2"/>',
    "copies": '<rect x="7" y="7" width="10" height="10" rx="2.5"/><path d="M13 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/>',
    "history": '<path d="M4.1 6.2A7 7 0 1 1 3 10M3.7 3v3.4h3.4M10 6.3V10l2.6 1.6"/>',
    "star": '<path d="M10 2.9l2.2 4.5 4.9.7-3.55 3.45.85 4.9L10 14.1l-4.4 2.35.85-4.9L2.9 8.1l4.9-.7z"/>',
    "swap": '<path d="M3.5 6.6H16M13 3.6l3 3-3 3M16.5 13.4H4M7 10.4l-3 3 3 3"/>',
    "layout": '<rect x="3" y="3" width="14" height="14" rx="3"/><path d="M3 8h14M8 8v9"/>',
}
FILLED = {"more", "play"}  # (dots and the triangle read better filled)
# Two-tone (Sky design D27): the closed shape, always an icon's first element, gets a soft fill of its own colour.
SOFT = {"photo", "note", "bookmark", "gear", "pin", "stop", "info", "error", "warning", "clock", "bell", "globe", "trash",
        "search", "shield", "heart", "cloud", "device", "file", "palette", "window", "layout",
        "compare", "copies", "star"}
SOFT_SHAPE = {"folder": '<path d="M2.5 9.2h15V15a2 2 0 0 1-2 2h-11a2 2 0 0 1-2-2z"/>',  # the front of the folder
              "sliders": '<circle cx="13" cy="6" r="2"/><circle cx="7" cy="14" r="2"/>'}


def _soft(name: str, color: str) -> str:
    shape = SOFT_SHAPE.get(name) or (ICONS[name].partition("/>")[0] + "/>" if name in SOFT else "")
    return f'<g fill="{color}" fill-opacity="{D.SIZE["icon_soft"]}" stroke="none">{shape}</g>' if shape else ""


def svg(name: str, color: str, stroke: float = D.SIZE["icon_stroke"]) -> bytes:
    body = ICONS[name]
    fill = color if name in FILLED else "none"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="{fill}" stroke="{color}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{_soft(name, color)}{body}</svg>').encode()


def pixmap(name: str, color: str, size: int, dpr: float = 2.0, stroke: float = D.SIZE["icon_stroke"]) -> QPixmap:
    from PySide6.QtSvg import QSvgRenderer

    px = max(1, round(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    r = QSvgRenderer(QByteArray(svg(name, color, stroke)))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p, QRectF(0, 0, px, px))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, color: str, size: int = D.SIZE["icon_grid"]) -> QIcon:
    """Sharp on 100-300 % screens: drawn at 1x, 2x and 3x. (Kept: some widgets ask in every paint.)"""
    return QIcon(_icon(name, color, size))


@functools.lru_cache(512)
def _icon(name: str, color: str, size: int) -> QIcon:
    ic = QIcon()
    for dpr in (1.0, 2.0, 3.0):
        ic.addPixmap(pixmap(name, color, size, dpr))
    return ic
