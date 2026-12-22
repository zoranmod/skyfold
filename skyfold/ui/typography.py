"""Load the two UI faces locally for this Qt process, before creating windows."""

from PySide6.QtGui import QFont, QFontDatabase, QTextCharFormat, QTextCursor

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


def semibold(document) -> None:
    """Bold text in a rich document uses the SemiBold face. Qt would smear it to make a heavier one."""
    spans = []
    block = document.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            piece = it.fragment()
            if piece.charFormat().fontWeight() > QFont.Weight.DemiBold:
                spans.append((piece.position(), piece.length()))
            it += 1
        block = block.next()
    lighter = QTextCharFormat()
    lighter.setFontWeight(QFont.Weight.DemiBold)
    cursor = QTextCursor(document)
    for start, length in spans:
        cursor.setPosition(start)
        cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
        cursor.mergeCharFormat(lighter)
