"""The activity history (1.5): each entry knows its part of iCloud, its sync pass and how many files
it stands for; the panel shows one pass together; the Activity window counts by period."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from skyfold import state as state_mod
from skyfold.engine import report_many
from skyfold.state import State
from skyfold.ui import activity_window as aw
from skyfold.ui import flyout, theme
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def _iso(minutes_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def test_an_entry_keeps_its_area_pass_and_count(tmp_path):
    s = State(tmp_path / "state.sqlite3")
    s.log_activity(_iso(1), "download", "Downloaded 12 new files", "C:/a.jpg", "photos", "17", 12)
    s.log_activity(_iso(0), "error", "Download failed (x)")
    assert s.recent_activity() == [
        (_iso(0), "error", "Download failed (x)", "", "", ""),
        (_iso(1), "download", "Downloaded 12 new files", "C:/a.jpg", "photos", "17")]
    assert [e.count for e in aw.load(tmp_path / "state.sqlite3")] == [1, 12]


def test_a_database_from_before_gets_the_new_columns(tmp_path):
    db = tmp_path / "state.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE activity (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, "
                "text TEXT NOT NULL, target TEXT NOT NULL DEFAULT '')")
    con.execute("INSERT INTO activity(ts, kind, text) VALUES(?, 'download', 'old')", (_iso(5),))
    con.commit()
    con.close()
    s = State(db)
    assert s.recent_activity() == [(_iso(5), "download", "old", "", "", "")]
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


def test_numbers_count_files_by_period():
    now = datetime.now().astimezone()
    entries = [aw.Entry(_iso(5), "download", "Downloaded 12 new files", "", "photos", "3", 12),
               aw.Entry(_iso(6), "upload", "Drive: uploaded: a.txt", "", "drive", "2", 1),
               aw.Entry(_iso(3 * 24 * 60), "trash", "x", "", "photos", "1", 2),
               aw.Entry(_iso(3 * 24 * 60), "cloud", "y", "", "drive", "1", 1),
               aw.Entry(_iso(20 * 24 * 60), "error", "z", "", "", "", 1),
               aw.Entry(_iso(1), "local", "kept", "", "photos", "3", 1)]
    week = aw.totals(entries, aw.period_start("week", now))
    assert week == {"down": 12, "up": 1, "deleted": 3, "problems": 0}
    assert aw.totals(entries, aw.period_start("all", now))["problems"] == 1


def test_the_panel_shows_one_sync_pass_together(qapp):  # noqa: F811
    f = flyout.Flyout(theme.palette("dark"))
    try:
        for ts, pass_id in ((_iso(30), "1"), (_iso(10), "2"), (_iso(9), "2"), (_iso(1), "")):
            f.add_activity(ts, "download", f"Drive: downloaded: f{ts}.txt", "", "drive", pass_id)
        rows = f._activity_rows()  # newest first
        assert [(r.group_start, r.divider) for r in rows] == [(True, False), (True, True), (False, False),
                                                               (True, True)]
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


def test_the_activity_window_filters_and_counts(qapp, history):  # noqa: F811
    d = aw.ActivityDialog(theme.palette("dark"), history)
    try:
        d.period.setCurrentIndex(d.period.findData("all"))
        assert d.numbers["down"].value.text() == "10" and d.numbers["problems"].value.text() == "1"

        def shown() -> list[str]:
            return [d.tree.topLevelItem(i).child(j).text(1) for i in range(d.tree.topLevelItemCount())
                    for j in range(d.tree.topLevelItem(i).childCount())]

        assert len(shown()) == 3
        d.area.setCurrentIndex(d.area.findData("drive"))
        assert shown() == ["a.xlsx"]
        d.area.setCurrentIndex(0)
        d.kind.setCurrentIndex(d.kind.findData("problems"))
        assert len(shown()) == 1
        d.period.setCurrentIndex(d.period.findData("today"))
        d.kind.setCurrentIndex(d.kind.findData("down"))
        assert shown() == ["a.xlsx"]  # (yesterday's photos are not today's)
    finally:
        d.close()


def test_the_activity_window_without_a_database(qapp, tmp_path):  # noqa: F811
    d = aw.ActivityDialog(theme.palette("dark"), tmp_path / "missing.sqlite3")
    try:
        assert d.tree.isHidden() and not d.empty.isHidden()
    finally:
        d.close()
