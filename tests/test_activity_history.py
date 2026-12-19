"""The activity history (1.5): each entry knows its part of iCloud, its sync pass and how many files
it stands for; the panel shows one pass together; the Activity window counts by period."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from skyfold import state as state_mod
from skyfold.engine import report_many
from skyfold.state import State
from skyfold.ui import activity_window as aw
from skyfold.ui import flyout, theme
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture(autouse=True)
def _finish_window_deletes():
    yield
    # processEvents() without a running event loop leaves deleteLater() pending.
    # Dispose the previous panel/dialog on its own thread before the next async read.
    if QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def _iso(minutes_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def test_an_entry_keeps_its_area_pass_and_count(tmp_path):
    s = State(tmp_path / "state.sqlite3")
    then, now = _iso(1), _iso(0)  # (once: a slow machine can pass a second between two calls)
    s.log_activity(then, "download", "Downloaded 12 new files", "C:/a.jpg", "photos", "17", 12)
    s.log_activity(now, "error", "Download failed (x)")
    assert s.recent_activity() == [
        (now, "error", "Download failed (x)", "", "", ""),
        (then, "download", "Downloaded 12 new files", "C:/a.jpg", "photos", "17")]
    assert [e.count for e in aw.load(tmp_path / "state.sqlite3")] == [1, 12]
    assert [e.text for e in aw.load(tmp_path / "state.sqlite3", area="photos")] == ["Downloaded 12 new files"]


def test_a_database_from_before_gets_the_new_columns(tmp_path):
    db = tmp_path / "state.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE activity (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, "
                "text TEXT NOT NULL, target TEXT NOT NULL DEFAULT '')")
    when = _iso(5)  # (once: a slow machine can pass a second between two calls)
    con.execute("INSERT INTO activity(ts, kind, text) VALUES(?, 'download', 'old')", (when,))
    con.commit()
    con.close()
    s = State(db)
    assert s.recent_activity() == [(when, "download", "old", "", "", "")]
    assert aw.load(db)[0].count == 1


def test_the_history_keeps_90_days(tmp_path, monkeypatch):
    s = State(tmp_path / "state.sqlite3")
    s.log_activity(_iso(91 * 24 * 60), "download", "too old")
    s.log_activity(_iso(89 * 24 * 60), "download", "kept")
    s._logged = 0  # (the next entry trims)
    s.log_activity(_iso(0), "download", "new")
    assert [r[2] for r in s.recent_activity()] == ["new", "kept"]
    monkeypatch.setattr(state_mod, "ACTIVITY_ROWS", 1)
    s._logged = 0
    s.log_activity(_iso(0), "download", "newest")
    assert [r[2] for r in s.recent_activity()] == ["newest"]


def test_a_count_reaches_only_a_callback_that_takes_it():
    seen = []

    class Old:
        def activity(self, kind, text, target=""):
            seen.append((kind, text, target))

    class New:
        def activity(self, kind, text, target="", count=1):
            seen.append((kind, text, target, count))

    report_many(Old(), "download", "Downloaded 3", "C:/x", 3)
    report_many(New(), "download", "Downloaded 3", "C:/x", 3)
    assert seen == [("download", "Downloaded 3", "C:/x"), ("download", "Downloaded 3", "C:/x", 3)]


def test_numbers_count_files_by_period(tmp_path):
    st = State(tmp_path / "state.sqlite3")
    for ts, kind, area, n in ((_iso(5), "download", "photos", 12), (_iso(6), "upload", "drive", 1),
                              (_iso(3 * 24 * 60), "trash", "photos", 2), (_iso(3 * 24 * 60), "cloud", "drive", 1),
                              (_iso(20 * 24 * 60), "error", "", 1), (_iso(1), "local", "photos", 1),
                              (_iso(2), "move", "drive", 1)):
        st.log_activity(ts, kind, "x", "", area, "p", n)
    db = tmp_path / "state.sqlite3"
    now = datetime.now().astimezone()
    assert aw.totals(db, aw.period_start("week", now)) == {"down": 12, "up": 1, "deleted": 3, "problems": 0}
    assert aw.totals(db, aw.period_start("all", now))["problems"] == 1
    assert aw.totals(db, aw.period_start("all", now), "drive") == {"down": 0, "up": 1, "deleted": 1, "problems": 0}


def test_the_week_starts_at_a_local_midnight():
    now = datetime(2026, 3, 30, 15, 0).astimezone()
    start = aw.period_start("week", now)
    assert (start.year, start.month, start.day, start.hour, start.minute) == (2026, 3, 24, 0, 0)


def test_a_day_holds_its_passes_together():
    base = datetime.now(timezone.utc).replace(microsecond=0)
    if base.astimezone().hour == 0:
        base += timedelta(hours=1)
    ts = lambda m: (base - timedelta(minutes=m)).isoformat(timespec="seconds")  # noqa: E731
    entries = [aw.Entry(5, ts(1), "download", "a", "", "drive", "D", 1),
               aw.Entry(4, ts(2), "download", "b", "", "photos", "P", 1),
               aw.Entry(3, ts(3), "download", "c", "", "drive", "D", 1),
               aw.Entry(2, ts(4), "error", "d", "", "", "", 1)]
    lines = aw.arrange(entries)
    assert lines[0][0] == "day"
    shown = [(e.text, starts, first) for kind, (e, starts, first, _ends) in
             ((k, d) for k, d in lines if k == "entry")]
    assert shown == [("a", True, True), ("c", False, True), ("b", True, False), ("d", True, False)]


def test_the_panel_shows_one_sync_pass_together(qapp):  # noqa: F811
    f = flyout.Flyout(theme.palette("dark"))
    try:
        for ts, pass_id in ((_iso(30), "1"), (_iso(10), "2"), (_iso(9), "2"), (_iso(1), "")):
            f.add_activity(ts, "download", f"Drive: downloaded: f{ts}.txt", "", "drive", pass_id)
        rows = f._activity_rows()  # newest first
        assert [(r.group_start, r.divider) for r in rows] == [(True, False), (True, True), (False, False),
                                                               (True, True)]  # (no pass, other minutes: alone)
        assert rows[2].when.text() == "" and rows[1].when.text() != ""
    finally:
        f.deleteLater()


def test_the_same_entry_in_another_pass_is_a_new_row(qapp):  # noqa: F811
    f = flyout.Flyout(theme.palette("dark"))
    try:
        f.add_activity(_iso(2), "error", "Couldn't reach iCloud", "", "", "1")
        f.add_activity(_iso(1), "error", "Couldn't reach iCloud", "", "", "1")
        f.add_activity(_iso(0), "error", "Couldn't reach iCloud", "", "", "2")
        assert [r.count for r in f._activity_rows()] == [1, 2]
    finally:
        f.deleteLater()


def test_an_entrys_area_decides_its_colour_in_any_language(qapp):  # noqa: F811
    row = flyout.ActivityRow(_iso(0), "download", "Notizen: 3 heruntergeladen", theme.palette("dark"), "", "notes")
    assert row._service_key() == "note"
    row.deleteLater()


def test_the_cards_show_when_each_service_was_checked(qapp):  # noqa: F811
    f = flyout.Flyout(theme.palette("dark"))
    try:
        f.set_stats({"photos": 3, "videos": 1, "bytes": 10, "last_sync": _iso(0), "drive_enabled": True,
                     "drive_files": 2, "drive_bytes": 5, "drive_last_sync": None})
        assert f.row_photos.when.text() and not f.row_photos.when.isHidden()
        assert f.row_drive.when.isHidden()  # (not read yet: "first sync in progress" says so)
    finally:
        f.deleteLater()


@pytest.fixture
def history(tmp_path):
    s = State(tmp_path / "state.sqlite3")
    s.log_activity(_iso(60 * 30), "download", "Downloaded 9 new files", "", "photos", "1", 9)
    s.log_activity(_iso(3), "download", "Drive: downloaded: Projects/a.xlsx", "", "drive", "2")
    s.log_activity(_iso(2), "error", "Download failed (x): y", "", "photos", "3")
    return tmp_path / "state.sqlite3"


def _settle(qapp, d, seconds: float = 3.0) -> None:  # noqa: F811
    import time

    gen = d._gen
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qapp.processEvents()
        if d._gen == gen and (d.numbers["down"].value.text() != "–" or not d.retry.isHidden()):
            break
    qapp.processEvents()


def _shown(d) -> list[str]:
    out = []
    for i in range(d.list.count()):
        kind, data = d.list.item(i).data(aw.ROLE)
        if kind == "entry":
            out.append(data[0].text)
    return out


def test_the_activity_window_filters_and_counts(qapp, history):  # noqa: F811
    d = aw.ActivityDialog(theme.palette("dark"), history)
    try:
        d.period.setCurrentIndex(d.period.findData("all"))
        _settle(qapp, d)
        assert d.numbers["down"].value.text() == "10" and d.numbers["problems"].value.text() == "1"
        assert len(_shown(d)) == 3 and d.title_bar is not None
        d.area.setCurrentIndex(d.area.findData("drive"))
        _settle(qapp, d)
        assert _shown(d) == ["Drive: downloaded: Projects/a.xlsx"] and d.numbers["problems"].value.text() == "0"
        d.area.setCurrentIndex(0)
        d.kind.setCurrentIndex(d.kind.findData("problems"))
        _settle(qapp, d)
        assert len(_shown(d)) == 1
        d.kind.setCurrentIndex(d.kind.findData("other"))
        _settle(qapp, d)
        assert _shown(d) == [] and d.stack.currentIndex() == 1
    finally:
        d.close()


def test_the_activity_window_without_a_database(qapp, tmp_path):  # noqa: F811
    d = aw.ActivityDialog(theme.palette("dark"), tmp_path / "missing.sqlite3")
    try:
        _settle(qapp, d)
        assert d.stack.currentIndex() == 1 and not d.retry.isVisible()
        assert d.state.objectName() == "Muted"
    finally:
        d.close()


def test_an_unreadable_history_says_so(qapp, tmp_path):  # noqa: F811
    bad = tmp_path / "state.sqlite3"
    bad.write_bytes(b"not a database at all" * 100)
    d = aw.ActivityDialog(theme.palette("dark"), bad)
    try:
        _settle(qapp, d)
        assert d.stack.currentIndex() == 1 and not d.retry.isHidden()
        assert d.state.objectName() == "ErrorText"  # a failure, never the quiet empty line
    finally:
        d.close()


def test_a_path_with_a_hash_or_percent_is_read(tmp_path):
    folder = tmp_path / "a#b %20c"
    folder.mkdir()
    State(folder / "state.sqlite3").log_activity(_iso(1), "download", "x")
    assert [e.text for e in aw.load(folder / "state.sqlite3")] == ["x"]


def test_clear_only_hides_the_panel_and_clear_history_keeps_newer(tmp_path):
    s = State(tmp_path / "state.sqlite3")
    s.log_activity(_iso(3), "download", "old")
    s.hide_activity_until_now()
    s.log_activity(_iso(2), "download", "new")
    assert [r[2] for r in s.recent_activity()] == ["new"]  # (the panel)
    assert [e.text for e in aw.load(tmp_path / "state.sqlite3")] == ["new", "old"]  # (the history)
    top = aw.load(tmp_path / "state.sqlite3")[0].id
    s.log_activity(_iso(1), "download", "newest")
    s.clear_activity(top)
    assert [e.text for e in aw.load(tmp_path / "state.sqlite3")] == ["newest"]


def test_a_pass_stays_together_when_another_wrote_in_between(qapp):  # noqa: F811
    f = flyout.Flyout(theme.palette("dark"))
    try:
        f.add_activity(_iso(3), "download", "Drive: downloaded: a.txt", "", "drive", "D")
        f.add_activity(_iso(2), "download", "Downloaded 2 new files", "", "photos", "P")
        f.add_activity(_iso(1), "download", "Drive: downloaded: b.txt", "", "drive", "D")
        rows = f._activity_rows()
        assert [r.pass_id for r in rows] == ["P", "D", "D"]
        assert [r.divider for r in rows] == [False, True, False]
    finally:
        f.deleteLater()


def test_the_same_text_from_another_area_is_its_own_row(qapp):  # noqa: F811
    f = flyout.Flyout(theme.palette("dark"))
    try:
        f.add_activity(_iso(2), "error", "Couldn't reach iCloud", "", "photos", "1")
        f.add_activity(_iso(1), "error", "Couldn't reach iCloud", "", "notes", "1")
        assert len(f._activity_rows()) == 2
    finally:
        f.deleteLater()


def _worker_with(tmp_path, apple_id: str):
    from skyfold import worker as worker_mod
    from skyfold.config import Settings

    wk = worker_mod.SyncWorker(Settings(apple_id=apple_id))
    wk.state = State(tmp_path / "state.sqlite3")
    wk.notes_state = None
    return wk


def test_another_apple_id_never_sees_the_history(qapp, tmp_path):  # noqa: F811
    a = _worker_with(tmp_path, "garden@example.test")
    a._check_account()
    a.state.log_activity(_iso(1), "download", "Drive: downloaded: old.xlsx", "C:/demo/old.xlsx", "drive", "1")
    assert a._history_is_this_accounts()
    b = _worker_with(tmp_path, "lake@example.test")
    assert not b._history_is_this_accounts()  # (start-up: nothing replayed before the check)
    forgotten = []
    b.activityForgotten.connect(lambda: forgotten.append(True))
    b._check_account()
    assert b.state.recent_activity() == [] and aw.load(tmp_path / "state.sqlite3") == [] and forgotten


def test_signed_out_nothing_is_replayed(qapp, tmp_path):  # noqa: F811
    wk = _worker_with(tmp_path, "")
    wk.state.log_activity(_iso(1), "download", "x")
    assert not wk._history_is_this_accounts()


def test_sign_out_with_remembered_email_hides_history_even_on_restart(qapp, tmp_path, monkeypatch):
    from skyfold import auth

    w = _worker_with(tmp_path, "garden@example.test")
    w._check_account()
    w.state.log_activity(_iso(0), "download", "My plan.txt")
    monkeypatch.setattr(auth, "_SIGNED_OUT_NOW", True)
    assert not w._history_is_this_accounts()
    monkeypatch.setattr(auth, "_SIGNED_OUT_NOW", False)
    auth.SIGNED_OUT.touch()
    again = _worker_with(tmp_path, w.settings.apple_id)
    assert not again._history_is_this_accounts()
    auth.SIGNED_OUT.unlink()
    assert again._history_is_this_accounts() and again.state.recent_activity()


def test_photo_folder_reset_does_not_erase_the_history_owner_or_panel_clear(qapp, tmp_path):
    a = _worker_with(tmp_path, "garden@example.test")
    a._check_account()
    a.state.log_activity(_iso(1), "download", "First account")
    a.state.hide_activity_until_now()
    a.state.reset()
    assert not a.state.recent_activity() and aw.load(tmp_path / "state.sqlite3")
    b = _worker_with(tmp_path, "lake@example.test")
    assert not b._history_is_this_accounts()
    b._check_account()
    assert not aw.load(tmp_path / "state.sqlite3")


def test_switch_after_settings_reset_does_not_adopt_history(qapp, tmp_path, monkeypatch):
    w = _worker_with(tmp_path, "garden@example.test")
    for name in ("_ensure_watchers", "_apply_timers", "_emit_stats"):
        monkeypatch.setattr(w, name, lambda: None)
    w._check_account()
    w.state.log_activity(_iso(1), "download", "First account")
    # The sign-in window applies the outgoing settings before setting the new Apple ID.
    w.apply_settings(w.settings.copy(), True)
    other = w.settings.copy()
    other.apple_id = "lake@example.test"
    w.apply_settings(other, False)
    w._check_account()
    assert w._history_is_this_accounts() and not w.state.recent_activity()


def test_sign_out_forgets_pending_questions_and_storage(qapp, tmp_path):
    from skyfold.engine import Pending

    w = _worker_with(tmp_path, "garden@example.test")
    w._pending = Pending(to_cloud=["id"])
    w._drive_pending = Pending(to_pc=["private.txt"], service="drive")
    w._storage = {"used": 111, "total": 123}
    w._storage_at = 100
    w._bookmarks_last = 200
    w._drive_retry.add("private.txt")
    w.sign_out()
    assert w._storage is None and not w._storage_at and not w._bookmarks_last
    assert w._pending is None and w._drive_pending is None and not w._drive_retry


@pytest.mark.parametrize("reason", ["signed_out", "different_owner"])
def test_hidden_account_cannot_open_history_or_supply_old_library_data(qapp, tmp_path, monkeypatch, reason):
    from types import SimpleNamespace
    from skyfold import app, auth
    from skyfold.notes_engine import NotesState

    w = _worker_with(tmp_path, "garden@example.test")
    w._check_account()
    w.notes_state = NotesState(tmp_path / "notes.db")
    w.settings.notes_enabled = True
    host = SimpleNamespace(settings=w.settings.copy(), worker=w, _dialogs={}, c=theme.DARK)
    if reason == "different_owner":
        host.settings.apple_id = "lake@example.test"
    else:
        monkeypatch.setattr(auth, "_SIGNED_OUT_NOW", True)
    monkeypatch.setattr(aw, "ActivityDialog", lambda *args: pytest.fail("read private history"))
    app.Controller.open_activity(host)
    assert app.Controller._notes_source(host) is None
    assert app.Controller._photos_source(host) is None


def test_drive_detached_while_reading_cannot_update_new_account(qapp, tmp_path):
    from types import SimpleNamespace
    from skyfold.drive_engine import DriveResult
    from skyfold.worker import _Bridge

    w = _worker_with(tmp_path, "garden@example.test")
    w._check_account()
    bridge = _Bridge(w, "drive")

    def finish_old_read(**kwargs):
        w.drive = object()
        w.settings.apple_id = "lake@example.test"
        w._check_account()
        bridge.activity("download", "Old account file")
        return DriveResult(full=True, downloaded=1, pending_to_cloud=["old.txt"])

    old = w.drive = SimpleNamespace(run=finish_old_read)
    assert not w._run_drive([])
    w._on_drive_pending(["old.txt"], [], old)
    assert w._drive_pending is None and not w._drive_last
    assert not w.state.get("drive_last_sync") and not w.state.recent_activity()


def test_the_history_reads_in_the_language_of_the_day(tmp_path):
    from skyfold import i18n

    s = State(tmp_path / "state.sqlite3")
    try:
        s.log_activity(_iso(2), "download", i18n.t("Drive: downloaded: {name}", name="Re: plan {v2}.pdf"))
        s.log_activity(_iso(1), "trash", "Deleted before 1.5: x.jpg")  # (an old entry: kept as it reads)
        i18n.set_language("de")
        assert [r[2] for r in s.recent_activity()] == ["Deleted before 1.5: x.jpg",
                                                        "Drive: heruntergeladen: Re: plan {v2}.pdf"]
        assert aw.load(tmp_path / "state.sqlite3")[1].text == "Drive: heruntergeladen: Re: plan {v2}.pdf"
        i18n.set_language("en")
        assert s.recent_activity()[1][2] == "Drive: downloaded: Re: plan {v2}.pdf"
    finally:
        i18n.set_language("en")


def test_the_footer_tells_the_newest_check_of_any_service(qapp):  # noqa: F811
    f = flyout.Flyout(theme.palette("dark"))
    try:
        drive = _iso(2)  # (once: a slow machine can pass a second between two calls)
        f.set_stats({"photos": 1, "videos": 0, "bytes": 1, "last_sync": _iso(90), "drive_enabled": True,
                     "drive_last_sync": drive, "notes_enabled": False, "notes_last_sync": _iso(0)})
        assert f._last_sync_ts == drive
    finally:
        f.deleteLater()


def test_a_windows_own_theme_never_changes_the_apps_logo():
    from skyfold.ui import icons

    before = icons.LOGO_MONO
    theme.stylesheet(theme.palette("stealth"))
    theme.stylesheet(theme.palette("light"))
    assert icons.LOGO_MONO == before


def test_entries_from_before_go_together_by_service_and_minute():
    ts = "2026-12-14T21:10:05+00:00"
    entries = [aw.Entry(3, ts, "cloud", "a", "", "photos", "", 1),
               aw.Entry(2, ts.replace(":05", ":40"), "cloud", "b", "", "photos", "", 1),
               aw.Entry(1, ts, "cloud", "c", "", "drive", "", 1)]
    starts = [starts for kind, d in aw.arrange(entries) if kind == "entry" for _e, starts, _f, _end in [d]]
    assert starts == [True, False, True]


def test_the_bell_reads_in_the_language_of_the_day(tmp_path):
    from skyfold import i18n
    from skyfold.ui.notices import Notice, NoticeLog

    try:
        log = NoticeLog(tmp_path / "notifications.json")
        log.add(Notice(i18n.t("Sync problem"), i18n.t("{n} items", n=3)))
        log.add(Notice("Written before 1.5", "plain"))
        i18n.set_language("de")
        again = NoticeLog(tmp_path / "notifications.json")
        assert [(n.title, n.text) for n in again.items] == [("Written before 1.5", "plain"),
                                                             (i18n.t("Sync problem"), "3 Objekte")]
    finally:
        i18n.set_language("en")


def test_photos_sizes_follow_the_language():
    from skyfold import i18n
    from skyfold.ui import photos_window as pw

    try:
        assert pw._size(1_500_000) == "1.4 MB"
        i18n.set_language("de")
        assert pw._size(1_500_000) == "1,4 MB" and pw._size(512) == "512 B"
    finally:
        i18n.set_language("en")
