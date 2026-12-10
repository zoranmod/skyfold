"""The Fable pre-release review: a refused default folder is never a dead end, Settings applies only
what it changed (never an older copy of the rest), a settings file that can't be written still
reaches the engine, "Saved" never hides a warning, the update window shows only what's new, a
hand-written path with a space at its end is the same folder, the top-left of Settings moves the
window. Made-up settings and paths only."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QPushButton

from skyfold import app as appmod
from skyfold import updater
from skyfold.config import Settings
from skyfold.ui import dialogs, theme, toast
from skyfold.ui.toast import Toasts
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


class _Sig:
    def __init__(self, name, log):
        self.name, self.log = name, log

    def emit(self, *a):
        self.log.append((self.name, a))


def _controller(settings):
    """The controller's methods on a stand-in: what they send is recorded, nothing syncs."""
    log = []
    fake = SimpleNamespace(settings=settings, c=theme.LIGHT, log=log, _dialogs={}, state="idle")
    fake.worker = SimpleNamespace(_storage=None, api=None, cancel=lambda: log.append(("cancel", ())))
    fake.req = SimpleNamespace(**{n: _Sig(n, log) for n in ("applySettings", "trashDrivePaths", "restoreExcluded",
                                                             "syncNow", "signOut", "setApi")})
    fake.flyout = SimpleNamespace(hide=lambda: None, isVisible=lambda: False, state_text="",
                                  set_account=lambda a: None, show_at=lambda *a: None)
    fake.tray = SimpleNamespace(geometry=lambda: None)
    fake.toasts = SimpleNamespace(saved=lambda c=None: log.append(("saved-toast", ())), close_all=lambda: None)
    fake._on_state = lambda *a: None
    fake._browser_link = lambda: None
    fake._on_theme_changed = lambda: None
    fake._save_settings_again = lambda: log.append(("save-again", ()))
    fake.check_updates = lambda *a: None
    fake.open_login = lambda: log.append(("open_login", ()))
    fake.sign_out = lambda: log.append(("sign_out", ()))
    fake._show_dialog = lambda k, d: appmod.Controller._show_dialog(fake, k, d)
    fake.open_settings = lambda page=0: appmod.Controller.open_settings(fake, page)
    fake.open_setup = lambda: appmod.Controller.open_setup(fake)
    return fake


def _pump(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


def test_a_refused_default_drive_folder_is_never_a_dead_end(qapp, tmp_path, monkeypatch):  # noqa: F811
    """Turning Drive on with a folder that is refused (too small a disk) leaves Drive off, but its folder
    can still be changed: the user picks another one, then turns Drive on."""
    s = Settings(photos_dir=str(tmp_path / "Photos"), photos_dir_confirmed=True, drive_enabled=False,
                 drive_dir=str(tmp_path / "Drive"), apple_id="someone@example.invalid")
    monkeypatch.setattr(dialogs, "choose", lambda *a, **k: "everything")
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    dlg = dialogs.SettingsDialog(s, theme.LIGHT, storage={"total": 10**15, "used": 9 * 10**14,
                                                          "parts": [("Docs", 8 * 10**14, "docs")]})
    try:
        change = next(b for b in dlg.findChildren(QPushButton)
                      if b.accessibleName() == dialogs.t("Choose a folder for iCloud Drive"))
        assert change.isEnabled()  # while Drive is off
        dlg.drive_on.setChecked(True)
        _pump()
        assert not dlg.drive_on.isChecked() and change.isEnabled()
        assert dlg.notes_dir.parentWidget().isEnabled() or dlg.notes_card.isEnabled()
    finally:
        dlg.close()


def test_settings_never_writes_back_what_changed_elsewhere(qapp, tmp_path):  # noqa: F811
    """The first-run folder window answered while Settings is open: the next switch in Settings keeps
    the folder just chosen (only what Settings changed is applied)."""
    old, picked = tmp_path / "Default Photos", tmp_path / "Picked"
    c = _controller(Settings(photos_dir=str(old), photos_dir_confirmed=False, apple_id="someone@example.invalid"))
    c.open_settings()
    settings_window = c._dialogs["settings"]
    c.open_setup()
    setup = c._dialogs["setup"]
    try:
        setup.chosen_path = lambda: str(picked)
        setup.chosen_layout = lambda: "year"
        setup.accepted.emit()
        assert c.settings.photos_dir == str(picked)
        settings_window.videos.setChecked(not settings_window.videos.isChecked())
        _pump()
        assert c.settings.photos_dir == str(picked) and c.settings.folder_structure == "year"
        assert c.settings.include_videos == settings_window.videos.isChecked()  # (the switch itself applied)
    finally:
        settings_window.close()
        setup.close()


def test_a_settings_file_that_cant_be_written_still_reaches_the_engine(qapp, tmp_path, monkeypatch):  # noqa: F811
    c = _controller(Settings(photos_dir=str(tmp_path / "P"), photos_dir_confirmed=True, apple_id="someone@example.invalid",
                             delete_pc_to_cloud=True))

    def busy(self):
        raise PermissionError(13, "The file is in use")

    monkeypatch.setattr(Settings, "save", busy)
    real = appmod.QTimer.singleShot

    def soon(ms, *a):  # (the second try at once; every other timer as it was)
        if ms >= 1000 and getattr(a[-1], "__name__", "") == "<lambda>" and len(a) == 1:
            return a[-1]()
        return real(ms, *a)

    monkeypatch.setattr(appmod.QTimer, "singleShot", staticmethod(soon))
    c.open_settings()
    d = c._dialogs["settings"]
    try:
        d.del_cloud.setChecked(False)
        _pump()
        sent = [a for n, a in c.log if n == "applySettings"]
        assert sent and sent[-1][0].delete_pc_to_cloud is False  # the engine has the change
        assert ("save-again", ()) in c.log  # (and the file is tried once more)
    finally:
        d.close()


def test_saved_never_hides_a_warning(qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(toast, "animations_on", lambda: False)
    toasts = Toasts(theme.DARK, quiet=lambda: None)
    try:
        warning = toasts.show("Couldn't reach iCloud", "Trying again in a minute.", tone="warn")
        assert toasts.saved() is None and toasts.visible() == [warning]
    finally:
        toasts.close_all()
        _pump()


def test_whats_new_is_only_whats_new():
    notes = ("**Skyfold 1.3.1: two small fixes.**\n\n- **A fix.** Words.\n\n"
             "Full list: [CHANGELOG](https://example.invalid).\n\n"
             "Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates.\n\n"
             "To check the download, compare it with `Skyfold-windows.zip.sha256`.\n\n"
             "Windows Defender may flag a new, unsigned version by mistake.\nPlease report it.")
    text = updater.whats_new(notes)
    assert "A fix" in text and "Full list" in text
    assert "Download `" not in text and "To check" not in text and "Defender" not in text and "report" not in text


def test_a_path_with_a_space_at_its_end_is_the_same_folder(qapp, tmp_path, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(dialogs, "ask", lambda *a, **k: asked.append(a[1]) or 0)
    s = Settings(photos_dir=str(tmp_path / "Photos") + " ", photos_dir_confirmed=True)
    d = dialogs.SettingsDialog(s, theme.DARK)
    applied = []
    d.changed.connect(lambda: applied.append(d.reset_state))
    try:
        d.videos.setChecked(not d.videos.isChecked())
        _pump()
        assert not asked and applied == [False]
    finally:
        d.close()


def test_the_top_left_of_settings_moves_the_window(qapp):  # noqa: F811
    d = dialogs.SettingsDialog(Settings(), theme.DARK)
    try:
        corner = QPointF(20, 20)  # the logo and "Skyfold / Settings": no tab there
        e = QMouseEvent(QEvent.MouseButtonPress, corner, corner, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        d.nav.mousePressEvent(e)
        assert not e.isAccepted()  # (it goes on to the window, which moves)
    finally:
        d.close()
