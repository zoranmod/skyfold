"""Offline source marks for Bookmarks. No site requests or browser file access."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from . import theme, tokens as D
from .icons import glyph


def browser_icon(browser, palette):
    """Draw the local preview's vector shapes with the family colours."""
    ink = D.INK
    blue, sky, mint = ink["active"], ink["marker_blue"], ink["marker_mint"]
    red, gold, green, white = ink["alert"], ink["marker_orange"], ink["idle"], ink["paper"]
    if theme.monochrome(palette):
        blue = red = green = palette["border_strong"]
        sky = gold = palette["muted"]
        mint = palette["text"]
    if browser == "Safari":
        shape = f"""
            <circle cx="20" cy="20" r="19" fill="{white}"/>
            <circle cx="20" cy="20" r="17.5" fill="url(#sea)"/>
            <circle cx="20" cy="20" r="15" stroke="{white}" stroke-width="2.4"
                    stroke-dasharray=".7 1.92" fill="none"/>
            <path fill="{white}" d="M7 32 18 18 22 22Z"/>
            <path fill="{red}" d="M33 8 18 18 22 22Z"/>"""
    elif browser == "Edge":
        shape = f"""
            <path fill="{sky}" d="M37 28c-2 6-9 11-17 11A19 19 0 0 1 2 14Q8 1 21 7L20 13Q6 20 20 27q9 4 17 1Z"/>
            <path fill="{blue}" d="M38 27C26 33 13 26 15 17 3 19 2 32 16 38a19 19 0 0 0 22-11"/>
            <path fill="url(#wave)" d="M1 21C0 11 7 1 20 1c12 0 19 9 19 17 0 12-16 13-21 5
                                       9 5 13-8 3-11C13 9 5 13 1 21Z"/>"""
    elif browser in ("Chrome", "Chromium"):
        if browser == "Chromium":
            red, gold, green = blue, sky, palette["muted2"]
        shape = f"""
            <circle cx="20" cy="20" r="19" fill="{green}"/>
            <path d="M3.5 10.4A19 19 0 0 1 37 11.7H20L12 24Z" fill="{red}"/>
            <path fill="{gold}" d="M37 11.7A19 19 0 0 1 20 39l8-15-8-12.3Z"/>
            <circle cx="20" cy="20" r="9" stroke="{white}" stroke-width="2" fill="{blue}"/>"""
    elif browser == "Firefox":
        shape = f"""
            <circle cx="20" cy="22" r="16" fill="url(#sea)"/>
            <path fill="{red}" d="M7 9C-3 21 3 39 21 39C41 39 46 14 22 1Q27 6 25 10
                    C36 19 26 32 15 27C11 25 10 21 12 17L18 16L14 13L16 8L10 11Z"/>
            <path fill="{gold}" d="M16 15Q7 20 16 26Q25 31 32 21Q28 35 14 32Q3 28 5 16L7 8L11 12Z"/>"""
    elif browser in ("Opera", "Opera GX"):
        shape = f'<ellipse cx="20" cy="20" rx="14" ry="16" stroke="{red}" stroke-width="6" fill="none"/>'
    elif browser == "Vivaldi":
        shape = f"""<circle cx="20" cy="20" r="19" fill="{red}"/>
            <path d="M10 12L20 30L30 12" fill="none" stroke="{white}" stroke-linejoin="round"
                  stroke-linecap="round" stroke-width="6"/>"""
    elif browser == "Brave":
        shape = f"""<path fill="{red}" d="M4 9L11 2H29L36 9L32 30L20 39L8 30Z"/>
            <path fill="{white}" d="M10 11L17 9L20 12L23 9L30 11L24 15L26 23L20 30L14 23L16 15Z"/>"""
    else:
        return glyph("globe", palette["accent_fg"], D.METRIC["xxl"])
    art = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><defs>
        <linearGradient id="sea" x2="0" y2="1"><stop stop-color="{sky}"/><stop offset="1" stop-color="{blue}"/></linearGradient>
        <linearGradient id="wave"><stop stop-color="{sky}"/><stop offset="1" stop-color="{mint}"/></linearGradient>
        </defs>{shape}</svg>"""
    renderer = QSvgRenderer(art.encode())
    icon = QIcon()
    for size in (D.SIZE["icon_grid"], D.METRIC["xxl"]):
        for scale in (1, 2, 3):
            pm = QPixmap(size * scale, size * scale)
            pm.fill(Qt.transparent)
            painter = QPainter(pm)
            renderer.render(painter)
            painter.end()
            pm.setDevicePixelRatio(scale)
            icon.addPixmap(pm)
    return icon
