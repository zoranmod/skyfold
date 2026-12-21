"""Settings opens at the selected tab's height. Hints sit under their own setting."""
from skyfold.config import Settings
from skyfold.ui import dialogs, theme
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def test_settings_opens_directly_on_a_short_page_and_returns_to_it(qapp, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    monkeypatch.setattr(type(screen), "availableGeometry", lambda self: QRect(0, 0, 1920, 1040))
    from skyfold.ui import glow

    monkeypatch.setattr(glow, "animations_on", lambda: False)
    dialog = dialogs.SettingsDialog(Settings(), theme.LIGHT)
    try:
        dialog.show_page("notes")
        dialog.show()
        qapp.processEvents()
        initial = dialog.size()
        assert initial.height() < dialog._height_cap()
        assert dialog.stack.currentWidget().verticalScrollBar().maximum() == 0
        for name in dialog.PAGES:
            dialog.show_page(name)
            qapp.processEvents()
            page = dialog.stack.currentWidget()
            assert page.verticalScrollBar().value() == 0
            assert dialog.width() == initial.width()
            if dialog.tab_height() <= dialog._height_cap():
                assert page.verticalScrollBar().maximum() == 0, name
            else:
                assert dialog.height() == dialog._height_cap()
            dialog.show_page("notes")
            qapp.processEvents()
            assert dialog.size() == initial
    finally:
        dialog.close()


def test_download_limit_hint_follows_the_download_limit(qapp):  # noqa: F811
    from PySide6.QtWidgets import QLabel

    dialog = dialogs.SettingsDialog(Settings(), theme.LIGHT)
    try:
        body = dialog.stack.widget(dialog.PAGES.index("sync")).widget()
        texts = [w.text() for w in body.findChildren(QLabel)]
        limit = texts.index("Download speed limit")
        hint = next(i for i, x in enumerate(texts) if x.startswith("Keeps some of your connection free"))
        upload = texts.index("Upload send buffer")
        assert limit < hint < upload, texts[limit:upload + 1]
    finally:
        dialog.close()


def test_sign_in_fields_have_screen_reader_names(qapp):  # noqa: F811
    from skyfold.ui.dialogs import LoginDialog

    dlg = LoginDialog("someone@example.invalid")
    try:
        assert dlg.code.accessibleName() == "Verification code"
        assert dlg.email.accessibleName() and dlg.password.accessibleName()
    finally:
        dlg.close()
