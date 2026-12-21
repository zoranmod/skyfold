"""Load the two UI faces locally for this Qt process, before creating windows."""

from PySide6.QtGui import QFontDatabase

from . import tokens as D


def install(app) -> bool:
    """Keep both weights together. Fall back to the system stack if either is missing."""
    if app.property("skyfoldFontsReady"):
        return True
    ids = []
    for filename in D.UI_FONT["files"].values():
        font_id = QFontDatabase.addApplicationFont(str(D.FONT_DIR / filename))
        if font_id >= 0:
            ids.append(font_id)
        if font_id < 0 or D.UI_FONT["family"] not in QFontDatabase.applicationFontFamilies(font_id):
            for registered in ids:
                QFontDatabase.removeApplicationFont(registered)
            return False
    # QPainter and unstyled controls inherit the same family as the styled labels.
    font = app.font()
    font.setFamilies(D.FONT["text"])
    app.setFont(font)
    app.setProperty("skyfoldFontsReady", True)
    return True
