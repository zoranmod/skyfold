"""Regression checks for the compact Sky dialogs on large and very short displays."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QStyle, QStyleOptionButton

from skyfold import i18n
from skyfold.ui import backdrop, dialogs, theme


@pytest.fixture(params=["en", "de"])
def app(request, monkeypatch):
    application = QApplication.instance() or QApplication([])
    original = application.styleSheet(), i18n.language()
    i18n.set_language(request.param)
    monkeypatch.setattr(backdrop, "glass_supported", lambda: False)
    monkeypatch.setattr(dialogs, "check_photos_dir", lambda path: (None, None))
    application.setStyleSheet(theme.stylesheet(theme.DARK))
    yield application
    application.setStyleSheet(original[0])
    i18n.set_language(original[1])
    application.processEvents()


def test_caption_fits_first_run_without_scrolling_on_desktop(app, monkeypatch):
    monkeypatch.setattr(type(app.primaryScreen()), "availableGeometry", lambda _: QRect(0, 0, 1920, 1040))
    setup = dialogs.FolderSetupDialog("C:/Synthetic", theme.DARK)
    try:
        setup.show()
        app.processEvents()
        assert setup._steps_scroll.verticalScrollBar().maximum() == 0
        assert setup.height() >= setup.hero.heightForWidth(setup.width()) + setup.title_bar.height()
        assert setup.size() == dialogs.FolderSetupDialog.usual_size(theme.DARK)
    finally:
        setup.close()
        setup.deleteLater()


def test_consent_visible_on_short_screen_even_after_scrolling(app, monkeypatch):
    monkeypatch.setattr(type(app.primaryScreen()), "availableGeometry", lambda _: QRect(0, 0, 683, 336))
    setup = dialogs.FolderSetupDialog("C:/Synthetic", theme.DARK)
    try:
        setup.show()
        app.processEvents()
        assert not setup.agree.isVisible()
        scroll = setup._steps_scroll.verticalScrollBar()
        scroll.setValue(scroll.maximum())
        setup.ok.click()
        app.processEvents()
        assert setup.height() <= 336
        assert not setup.ok.isEnabled()
        if setup.agree.parentWidget() is setup.back.parentWidget():
            assert scroll.value() == 0
        assert setup.agree.visibleRegion().boundingRect().height() == setup.agree.height()
        assert setup.agree.width() >= setup.agree.sizeHint().width()
        setup.agree.click()
        assert setup.ok.isEnabled()
        setup.back.click()
        assert not setup.agree.isVisible() and setup.steps.currentIndex() == 0
    finally:
        setup.close()
        setup.deleteLater()


def test_find_my_lead_and_focused_footer_fit_after_loading(app, monkeypatch):
    monkeypatch.setattr(type(app.primaryScreen()), "availableGeometry", lambda _: QRect(0, 0, 683, 336))
    callbacks = []
    monkeypatch.setattr(dialogs, "run_async", lambda _, done, fail: callbacks.append(done))
    d = dialogs.FindMyDialog(theme.DARK, lambda: object())
    try:
        d.show()
        app.processEvents()
        device = SimpleNamespace(id="test", name="Tablet", model="Tablet", battery=0.5, charging=False,
                                 online=False, located_at=None, lat=None, lon=None, can_sound=False)
        callbacks[0]([device] * 3)
        app.processEvents()
        intro = next(label for label in d.findChildren(QLabel) if "Google Maps" in label.text())
        assert intro.height() >= intro.heightForWidth(intro.width())
        assert d.height() <= 336 and d._devices_scroll.viewport().height() > 0
        link = next(b for b in d.findChildren(QPushButton) if b.objectName() == "Link")
        link.setFocus()
        app.processEvents()
        opt = QStyleOptionButton()
        link.initStyleOption(opt)
        contents = link.style().subElementRect(QStyle.SE_PushButtonContents, opt, link)
        assert contents.width() >= link.fontMetrics().horizontalAdvance(link.text())
    finally:
        d.close()


def test_drive_selection_releases_the_closed_dialog_on_the_ui_thread(app):
    import gc
    import weakref

    def choose():
        chooser = dialogs.DriveFoldersDialog(["Garden"], theme.LIGHT, lambda: None)
        chooser.add_children(None, [SimpleNamespace(path="Garden"), SimpleNamespace(path="Other")],
                             incomplete=True)
        assert chooser.selection() == ["Garden"]
        chooser.close()
        return weakref.ref(chooser)

    # A worker could be the next thread to collect Python cycles. Qt widgets
    # must already be gone by then. Never run collection on a worker in this test.
    enabled = gc.isenabled()
    gc.disable()
    try:
        ref = choose()
        assert ref() is None
    finally:
        if enabled:
            gc.enable()
        gc.collect()


def test_drive_screenshot_keeps_the_actual_localised_instruction():
    # The tool creates its own QApplication at module scope, so just check the demo setup here.
    source = (Path(__file__).parents[1] / "tools_screenshots.py").read_text(encoding="utf8")
    demo = source.split("def drive_folders()", 1)[1].split("\ndef ", 1)[0]
    assert "d.add_children(" in demo and "d.info.setText(" not in demo
