"""Fixes from the full design review of December 2026 (one test or more per finding). Made-up data only."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer

from skyfold import i18n
from skyfold.i18n import t
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture(autouse=True)
def _english():
    yield
    i18n.set_language("en")


# --- 6. the panel, the tray menu and the tooltip give one answer about pending deletions -----------------

def _controller(pending):
    seen = {}
    review = SimpleNamespace(visible=None)
    review.setVisible = lambda v: setattr(review, "visible", v)
    ctl = SimpleNamespace(state="idle", _pending=pending, anim=QTimer(), m_review=review,
                          flyout=SimpleNamespace(set_state=lambda *a: None),
                          m_status=SimpleNamespace(setText=lambda v: seen.__setitem__("menu", v)),
                          menu=SimpleNamespace(set_state=lambda v: seen.__setitem__("tone", v)),
                          tray=SimpleNamespace(setToolTip=lambda v: seen.__setitem__("tip", v),
                                               setIcon=lambda _i: None))
    return ctl, seen, review


@pytest.mark.parametrize("lang", ["en", "de"])
def test_pending_deletions_are_named_in_the_menu_and_tooltip(qapp, lang):  # noqa: F811
    from skyfold import app

    i18n.set_language(lang)
    ctl, seen, review = _controller(pending=[("pc", 9)])
    app.Controller._on_state(ctl, "idle", t("Everything is in sync."))
    assert seen["menu"] == t("Waiting for your OK")
    assert t("Waiting for your OK") in seen["tip"] and t("Everything is in sync") not in seen["tip"]
    assert seen["tone"] == "attention" and review.visible is True


def test_without_pending_deletions_the_menu_says_in_sync(qapp):  # noqa: F811
    from skyfold import app

    ctl, seen, review = _controller(pending=None)
    app.Controller._on_state(ctl, "idle", t("Everything is in sync."))
    assert seen["menu"] == t("Everything is in sync") and review.visible is False


# --- 13. a Drive error stays on the Drive row -------------------------------------------------------------

def _dot(row) -> str:
    return row.dot.styleSheet()


def test_a_drive_error_marks_only_the_drive_row(qapp):  # noqa: F811
    from skyfold.ui import flyout, theme

    f = flyout.Flyout(theme.palette("dark"))
    f.set_stats({"photos": 3, "drive_enabled": True, "notes_enabled": True,
                 "last_sync": "2026-12-01T08:00:00+00:00"})
    f.set_error_areas(["drive"])
    f.set_state("error", "Drive: couldn't read 2 folders")
    assert "transparent" in _dot(f.row_photos) and "transparent" in _dot(f.row_notes)
    assert "transparent" not in _dot(f.row_drive)
    assert t("Sync problem") in f.row_drive.accessibleName()
    f.set_error_areas([])  # the whole app (e.g. the sync folder is missing): every row
    assert "transparent" not in _dot(f.row_photos)
    f.close()


def test_the_worker_names_the_service_of_an_error(qapp):  # noqa: F811
    import threading

    from skyfold import worker

    sent = []
    w = SimpleNamespace(_state_lock=threading.Lock(), _drive_ui=("idle", ""), _last_state=("idle", ""),
                        errorAreas=SimpleNamespace(emit=lambda a: sent.append(("areas", a))),
                        stateChanged=SimpleNamespace(emit=lambda *a: sent.append(("state", a))))
    worker.SyncWorker._set_state(w, "error", "Notes: couldn't read", areas=["notes"])
    assert sent[-2] == ("areas", ["notes"])
    worker.SyncWorker._set_state(w, "error", "2 folders couldn't be read", "drive")
    assert sent[-2] == ("areas", ["notes", "drive"])  # (the app's error is shown; Drive's too)
    worker.SyncWorker._set_state(w, "idle", "")
    worker.SyncWorker._set_state(w, "error", "folder missing")
    assert sent[-2] == ("areas", [])  # an app-wide problem: every row


# --- 14. a problem's whole text is one Tab away ---------------------------------------------------------

def test_a_problem_on_the_card_has_a_details_button(qapp, monkeypatch):  # noqa: F811
    from PySide6.QtCore import Qt

    from skyfold.ui import dialogs, flyout, theme

    f = flyout.Flyout(theme.palette("dark"))
    message = t("Can't access the sync database. Check free disk space and try Sync now.")
    f.set_state("error", message)
    f.show()
    assert f.details_btn.isVisibleTo(f) and f.details_btn.focusPolicy() & Qt.TabFocus
    shown = {}
    monkeypatch.setattr(dialogs, "choose", lambda *a, **k: shown.update(text=a[2], detail=k["detail"]) or "again")
    asked = []
    f.syncNow.connect(lambda: asked.append(1))
    f.details_btn.click()
    assert shown["detail"] == message and "disk" in shown["text"].lower() and asked
    f.set_state("idle", "")
    assert not f.details_btn.isVisibleTo(f)
    f.close()


# --- 40 / 41. counts are never cut in the middle; one card shape for a sync pass -------------------------

def test_a_narrow_service_row_drops_the_size_before_the_counts(qapp):  # noqa: F811
    from skyfold.ui import flyout, theme

    i18n.set_language("de")
    f = flyout.Flyout(theme.palette("dark"))
    f.set_stats({"photos": 128456, "videos": 3412, "bytes": 86_400_000_000, "drive_enabled": True,
                 "drive_files": 30065, "drive_bytes": 12 * 10**9, "last_sync": "2026-12-01T08:00:00+00:00",
                 "drive_last_sync": "2026-12-01T08:00:00+00:00"})
    f.row_photos.resize(230, f.row_photos.height())
    f.row_photos._fit_detail()
    text = f.row_photos.detail.text()
    assert not f.row_photos.detail.clipped() or "Videos" in text
    if text != f.row_photos._detail_full:  # the shorter line: both counts whole, the size in the tooltip
        assert text == t("{photos} photos · {videos} videos", photos="128.456", videos="3.412")
        assert f.row_photos._detail_full in f.row_photos.toolTip()
    f.row_photos.resize(600, f.row_photos.height())
    f.row_photos._fit_detail()
    assert f.row_photos.detail.text() == f.row_photos._detail_full
    f.close()


def test_sync_pass_cards_use_the_card_radius_in_both_places():
    import inspect

    from skyfold.ui import activity_window, flyout, tokens

    assert tokens.RADIUS["card"] == 8 and activity_window._Rows.GAP == tokens.SPACE["s"]
    for src in (inspect.getsource(flyout), inspect.getsource(activity_window)):
        assert 'tokens.RADIUS["card"])' in src
