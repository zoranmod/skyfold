"""Real controller windows must not accumulate after repeated visits."""

import gc
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from shiboken6 import isValid

from skyfold import app
from skyfold.config import Settings
from skyfold.engine import Pending
from tests.test_toasts import controller, qapp  # noqa: F401


def drain(app):
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()


@pytest.mark.parametrize("key", ["settings", "pending", "login", "setup", "update"])
def test_finished_tray_dialog_releases_all_native_children(controller, qapp, key):
    ctl, _ = controller
    ctl._pending = Pending(["sample"], [])
    ctl._release = SimpleNamespace(version="9.0.0", notes="Sample", url="https://example.invalid")
    ctl._first_run_login = None
    for _ in range(3):
        getattr(ctl, "open_" + key)()
        dlg = ctl._dialogs[key]
        assert dlg.isVisible()
        if key == "login":
            dlg.reject()  # Escape can resume the same attempt
            drain(qapp)
            assert isValid(dlg) and ctl._dialogs[key] is dlg and not dlg.isVisible()
            ctl.open_login()
            assert ctl._dialogs[key] is dlg
            dlg._cancel_sign_in()
        else:
            dlg.close()
        drain(qapp)
        assert not isValid(dlg) and key not in ctl._dialogs


def test_immediate_close_flushes_a_valid_threshold_while_retiring_never_does(controller, qapp, monkeypatch):
    ctl, _ = controller
    writes = []
    monkeypatch.setattr(Settings, "save", lambda settings: writes.append(settings.delete_threshold))
    monkeypatch.setattr(ctl, "_browser_link", lambda: None)
    monkeypatch.setattr(ctl.toasts, "saved", lambda *args: None)
    ctl.req.applySettings.disconnect()
    ctl.open_settings()
    first = ctl._dialogs["settings"]
    first.threshold.setText("23")
    assert first._soon.isActive()
    first.close()
    drain(qapp)
    assert writes == [23] and ctl.settings.delete_threshold == 23
    ctl.open_settings()
    next_window = ctl._dialogs["settings"]
    next_window.threshold.setText("77")
    app._close_stale_settings(ctl)
    drain(qapp)
    assert writes == [23] and ctl.settings.delete_threshold == 23
    assert not isValid(first) and not isValid(next_window)


def test_closing_a_drive_picker_drops_both_late_answers(qapp, monkeypatch):
    from skyfold.ui import dialogs, theme

    calls = []
    monkeypatch.setattr(dialogs, "run_async", lambda fn, done, fail: calls.append((done, fail)))
    picker = dialogs.DriveFoldersDialog(None, theme.DARK, lambda: object())
    picker.deleteLater()
    drain(qapp)
    assert not isValid(picker)
    done, failed = calls.pop()
    done(([], False))
    failed("offline")


def test_quitting_a_confirmation_does_not_wait_for_its_thumbnails(qapp, tmp_path, monkeypatch):
    import threading

    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QWidget

    from skyfold.ui import photo_images
    from skyfold.ui.panel_parts import Thumbs

    path = tmp_path / "sample.png"
    path.touch()
    started, resume, timed_out = threading.Event(), threading.Event(), threading.Event()
    delivered = []

    def slow(*_):
        started.set()
        if not resume.wait(3):
            timed_out.set()
        return QImage()

    monkeypatch.setattr(photo_images, "load_image", slow)
    owner = QWidget()
    thumbs = Thumbs(owner)
    thumbs.ready.connect(lambda *_: delivered.append(True))
    thumbs.request(str(path))
    loader = thumbs._loader
    try:
        assert started.wait(2)
        owner.deleteLater()
        drain(qapp)
        assert not isValid(owner)
        assert not timed_out.is_set() and loader._stopped
    finally:
        resume.set()
        if isValid(loader):
            assert loader._pool.waitForDone(3000)
        drain(qapp)
    assert not delivered


def test_activity_does_not_keep_photo_paths_or_deliver_to_a_different_account(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QWidget

    from skyfold.ui import photo_images
    from skyfold.ui.panel_parts import Thumbs

    monkeypatch.setattr(photo_images.ImageLoader, "request", lambda *_a, **_kw: None)
    owner = QWidget()
    thumbs = Thumbs(owner)
    delivered = []
    thumbs.ready.connect(lambda path, _: delivered.append(path))
    paths = [tmp_path / f"sample{i}.png" for i in range(3)]
    try:
        for path in paths:
            path.touch()
            thumbs.request(str(path))
        old = thumbs._loader
        thumbs.keep_only({str(paths[1])})
        assert thumbs._asked == {str(paths[1])}
        old.loaded.emit(str(paths[0]), 80, False, QImage())
        thumbs.forget()
        thumbs.request(str(paths[1]))
        old.loaded.emit(str(paths[1]), 80, False, QImage())
        assert not delivered
        thumbs._loader.loaded.emit(str(paths[1]), 80, False, QImage())
        assert delivered == [str(paths[1])]
    finally:
        owner.deleteLater()
        drain(qapp)


def test_panel_tracks_only_the_60_visible_history_targets(controller, tmp_path, monkeypatch):
    from skyfold.ui import photo_images

    ctl, _ = controller
    monkeypatch.setattr(photo_images.ImageLoader, "request", lambda *_a, **_kw: None)
    panel = ctl.flyout
    panel.forget_activity()
    paths = [tmp_path / f"sample{i}.png" for i in range(63)]
    for path in paths:
        path.touch()
        panel.add_activity("2026-12-01T12:00:00", "download", path.name, str(path))
    assert panel.thumbs._asked == {str(p) for p in paths[-60:]}
    assert panel.thumbs._loader._wanted == panel.thumbs._asked
    panel.forget_activity()
    assert not panel.thumbs._asked and panel.thumbs._loader is None
