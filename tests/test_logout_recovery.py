"""A sign-out can be immediate for this process but not yet durable on Windows."""

from pathlib import Path

import pytest

from skyfold import app, auth
from tests.test_toasts import controller, qapp  # noqa: F401


def test_a_failure_to_record_logout_offers_a_retry_even_without_session_files(controller, monkeypatch):
    ctl, _ = controller
    write = Path.write_text
    blocked = True
    answers = []

    def save(path, *args, **kw):
        if path == auth.SIGNED_OUT and blocked:
            raise PermissionError("busy")
        return write(path, *args, **kw)

    def allow(*args, **kw):
        nonlocal blocked
        answers.append(auth.signed_out())
        assert blocked  # one retry
        blocked = False
        return app.QMessageBox.Yes

    monkeypatch.setattr(Path, "write_text", save)
    monkeypatch.setattr(app, "ask", allow)
    ctl.sign_out()
    assert answers == [True]
    monkeypatch.setattr(auth, "_SIGNED_OUT_NOW", False)  # as on restart
    assert auth.signed_out()


@pytest.mark.parametrize("retry", [False, True])
def test_when_windows_keeps_a_session_user_can_retry_or_leave_it_blocked(controller, monkeypatch, retry):
    ctl, _ = controller
    auth.SESSION_DIR.mkdir(exist_ok=True)
    session = auth.SESSION_DIR / "example.session"
    session.write_text("synthetic", encoding="utf-8")
    keep = auth.SESSION_DIR / "manual.txt"
    keep.write_bytes(b"unrelated")
    unlink = Path.unlink
    answers = []

    def busy(p, *args, **kw):
        if p == session and not answers:
            raise PermissionError("busy")
        return unlink(p, *args, **kw)

    def ask(*args, **kw):
        assert auth.signed_out() and session.is_file() and not answers
        answers.append(True)
        return app.QMessageBox.Yes if retry else app.QMessageBox.No

    monkeypatch.setattr(Path, "unlink", busy)
    monkeypatch.setattr(app, "ask", ask)
    ctl.sign_out()
    assert answers and session.exists() != retry
    assert keep.read_bytes() == b"unrelated"
    monkeypatch.setattr(auth, "_SIGNED_OUT_NOW", False)
    assert auth.signed_out() and auth.restore("sample@example.invalid") is None


def test_normal_sign_out_needs_no_second_confirmation(controller, monkeypatch):
    ctl, _ = controller
    monkeypatch.setattr(app, "ask", lambda *a, **kw: pytest.fail("spurious prompt"))
    ctl.sign_out()
    assert auth.signed_out() and auth.SIGNED_OUT.exists()


def test_retry_in_the_real_popup_does_not_close_a_deleted_window_twice(controller, qapp, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid

    from skyfold.ui import dialogs
    from tests.test_message_dialog import answering

    ctl, _ = controller
    ctl.open_settings()
    dlg = ctl._dialogs["settings"]
    save = Path.write_text
    blocked = True
    seen = []

    def busy(path, *args, **kw):
        if path == auth.SIGNED_OUT and blocked:
            raise PermissionError("busy")
        return save(path, *args, **kw)

    def retry(box):
        nonlocal blocked
        seen.append(box.button("yes").text())
        blocked = False
        box.button("yes").click()

    def confirm(box):
        seen.append(box.button("yes").text())
        answering(qapp, retry)
        box.button("yes").click()

    monkeypatch.setattr(Path, "write_text", busy)
    answering(qapp, confirm)
    dlg._sign_out()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert seen == [dialogs.t("Sign out"), dialogs.t("Try again")]
    assert auth.SIGNED_OUT.exists() and not isValid(dlg)
