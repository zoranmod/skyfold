"""Diagnostic files and log filtering with made-up text, no outgoing requests."""

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import netdiag
from skyfold.app import _RedactEmails
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.mark.parametrize("line", [
    'password = "sample; HIDDEN value"',
    """{'password': 'sample HIDDEN value', 'status': 2}""",
    r'{"session_token": "value \" HIDDEN other"}',
    """{"firstName": "O'HIDDEN"}""",
    'Authorization="Bearer HIDDEN"',
    "trustToken = HIDDEN",
    'session_id= HIDDEN',
    """{'Cookie': 'first=123; second=HIDDEN'}""",
    'password="HIDDEN',
    'token=  "HIDDEN"',
    "dsWebAuthToken=HIDDEN",
    "x-apple-session-token='abc & HIDDEN'",
])
def test_log_removes_the_whole_quoted_or_delimited_value(line):
    record = logging.LogRecord("skyfold.auth", logging.ERROR, "", 0, "Failed: %s", (line,), None)
    assert _RedactEmails().filter(record)
    assert "HIDDEN" not in record.getMessage() and "Failed:" in record.getMessage()


def test_filter_of_an_incomplete_address_avoids_rescanning_the_entire_line():
    import time

    line = "xyz" * 6500 + "@broken"
    start = time.perf_counter()
    assert _RedactEmails.clean(line) == line
    assert _RedactEmails.clean("abc" * 6500 + "@broken") == "<redacted>@broken"
    assert time.perf_counter() - start < 1


def test_old_request_finishing_after_delete_and_restart_does_not_join_new_recording(tmp_path, monkeypatch):
    monkeypatch.setattr(netdiag, "_file", tmp_path / "connections.log")
    netdiag.start()
    request = SimpleNamespace(method="POST", url="https://idmsa.apple.com/appleauth/auth/signin")

    def finish_later(_session, _request):
        netdiag.delete()
        netdiag.start()
        return SimpleNamespace(status_code=401)

    assert netdiag.timed(finish_later, None, request, {}).status_code == 401
    netdiag.stop()
    lines = netdiag.file_path().read_text(encoding="utf-8")
    assert "recording started" in lines and "recording stopped" in lines and "401" not in lines


def test_delete_reports_a_busy_file_and_can_be_retried(tmp_path, monkeypatch):
    path = tmp_path / "connections.log"
    rotated = tmp_path / "connections.log.1"
    monkeypatch.setattr(netdiag, "_file", path)
    netdiag.start()
    rotated.write_bytes(b"previous")
    unlink = Path.unlink

    def busy(p, *a, **kw):
        if p == path:
            raise PermissionError("busy")
        unlink(p, *a, **kw)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", busy)
        assert netdiag.delete() is False
    assert not netdiag.on() and netdiag.files() == [path]
    assert netdiag.delete() and not netdiag.files()
    assert netdiag.delete()


def test_diagnostic_buttons_report_busy_files_and_missing_explorer(qapp, tmp_path, monkeypatch):
    import subprocess

    from PySide6.QtWidgets import QPushButton

    from skyfold.config import Settings
    from skyfold.ui import dialogs, theme

    monkeypatch.setattr(netdiag, "_file", tmp_path / "connections.log")
    netdiag.start()
    messages = []
    monkeypatch.setattr(dialogs, "inform", lambda parent, title, body: messages.append(body))
    monkeypatch.setattr(netdiag, "delete", lambda: False)

    def missing(*a, **kw):
        raise OSError("synthetic")

    dlg = dialogs.SettingsDialog(Settings(), theme.DARK)
    try:
        dlg.show_page("about")
        monkeypatch.setattr(subprocess, "Popen", missing)
        show = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Show the file")
        remove = next(b for b in show.parentWidget().findChildren(QPushButton) if b.text() == "Delete")
        show.click()
        remove.click()
        assert len(messages) == 2
        assert "File Explorer" in messages[0] and "delete" in messages[1] and remove.isEnabled()
    finally:
        netdiag.stop()
        dlg.close()
        dlg.deleteLater()
