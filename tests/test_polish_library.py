"""Responsive library controls with synthetic photos, notes and an empty activity log."""
import os
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QFontDatabase, QPalette
from PySide6.QtWidgets import QAbstractButton, QLineEdit, QWidget

from skyfold import i18n
from skyfold.i18n import t
from skyfold.ui import activity_window, theme
from tests.test_notes_window import library, select, window as notes_window  # noqa: F401
from tests.test_photos_window import made_up, qapp, window as photos_window  # noqa: F401


@pytest.fixture(scope="module", autouse=True)
def text_fonts(qapp):  # noqa: F811
    # Qt offscreen on Windows has no system font database. Match tools_screenshots.py.
    folder = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    ids = [QFontDatabase.addApplicationFont(str(folder / name))
           for name in ("SegUIVar.ttf", "segoeui.ttf", "seguisb.ttf") if (folder / name).exists()]
    yield
    for idx in ids:
        if idx >= 0:
            QFontDatabase.removeApplicationFont(idx)


@pytest.fixture(params=["en", "de"])
def styled(qapp, request):
    lang, css = i18n.language(), qapp.styleSheet()
    i18n.set_language(request.param)
    qapp.setStyleSheet(theme.stylesheet(theme.LIGHT))
    try:
        yield
    finally:
        i18n.set_language(lang)
        qapp.setStyleSheet(css)


def test_selection_count_stays_beside_delete(qapp, styled, made_up):  # noqa: F811
    w = photos_window(qapp, made_up)
    try:
        w.set_selecting(True)
        for ids in ({"A1", "A7"}, {"A1", "A2"}):
            w.grid.clearSelection()
            w._select_rows([i for i, item in enumerate(w.model.items) if item.asset_id in ids])
            for width in (760, 520, 1100):
                w.resize(width, 500)
                qapp.processEvents()
                qapp.processEvents()
                assert w.sel_count.isVisible() and w.sel_count.text() == t("{n} selected", n=2)
                assert w.del_btn.isVisible() and w.browse.rect().contains(w.selbar.geometry())
                assert not any(b.text() == t("Done") for b in w.selbar.findChildren(QAbstractButton))
                assert w.select_btn.isVisible() and w.select_btn.text() == t("Done")
    finally:
        w.close()


def test_note_viewport_stops_above_zoom_on_a_narrow_screen(qapp, styled, library):  # noqa: F811
    w = notes_window(qapp, library)
    try:
        select(w, "g")
        w.resize(683, 420)
        qapp.processEvents()
        assert w.zoom_pill.isVisible()
        assert w.reader.viewport().geometry().bottom() < w.zoom_pill.y()
        assert w.search.fontMetrics().horizontalAdvance(w.search.placeholderText()) <= w.search.width()
        w.resize(1400, 720)
        qapp.processEvents()
        assert w.reader.viewportMargins().bottom() == 0
        assert w.search.accessibleName() == t("Search notes")
    finally:
        w.close()


def test_filters_wrap_and_clear_requires_confirmation(qapp, styled, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(activity_window.ActivityDialog, "reload", lambda self: None)
    asked = []
    monkeypatch.setattr(activity_window, "ask", lambda *a, **kw: asked.append(kw["danger"]))
    w = activity_window.ActivityDialog(theme.LIGHT, tmp_path / "empty.db")
    try:
        w.show()
        for width in (760, 520, 760):
            w.resize(width, 420)
            qapp.processEvents()
            assert w.kind.y() == w.period.y() or w.kind.y() > w.period.geometry().bottom()
            if width == 760:
                assert w.kind.y() == w.period.y() == w.area.y()
            for box in (w.period, w.area, w.kind):
                assert box.width() >= box.sizeHint().width()
                assert not box.geometry().intersects(w.more.geometry())
        w.more.menu().actions()[0].trigger()
        assert asked == [True]
    finally:
        w.close()


@pytest.mark.parametrize("mode", ["light", "dark", "oled", "stealth", "oled_stealth"])
def test_search_placeholder_uses_opaque_theme_ink(qapp, mode, tmp_path, monkeypatch):  # noqa: F811
    c = theme.palette(mode)
    # A valid Windows TEMP path with braces used to terminate the style sheet
    # at the first unquoted tree indicator URL, discarding all later rules.
    folder = tmp_path / "profile {test}"
    folder.mkdir()
    monkeypatch.setattr(theme, "_image_dir", folder)
    css = qapp.styleSheet()
    try:
        qapp.setStyleSheet(theme.stylesheet(c))
        root = QWidget()
        search = QLineEdit(root)
        search.setPlaceholderText("Search")
        root.show()
        qapp.processEvents()
        ink = search.palette().color(QPalette.PlaceholderText)
        root.close()
        assert ink == QColor(c["muted"])
    finally:
        qapp.setStyleSheet(css)
