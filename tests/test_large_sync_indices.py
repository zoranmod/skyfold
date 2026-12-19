"""Exercise the operations that repeat on quiet polls and large deletion answers."""

import sqlite3
from types import SimpleNamespace

import pytest

from skyfold import drive_engine as de
from skyfold.config import Settings
from skyfold.engine import Syncer
from skyfold.notes_engine import NotesState, NotesSyncer
from skyfold.state import FileRow, State, write_transaction


@pytest.mark.parametrize("kind", ["photos", "drive", "notes"])
def test_literal_metadata_prefixes_can_skip_an_unrelated_library(tmp_path, kind):
    state = {"photos": State, "drive": de.DriveState, "notes": NotesState}[kind](tmp_path / "test.db")
    put = state.set_meta if kind == "drive" else state.set
    items = state.meta_items if kind == "drive" else state.items
    with write_transaction(state._db):
        for i in range(2000):
            put(f"other:{i}", str(i))
        for key in ("foo:a", "Foo:b", "foo;upper", "foo:😀", "foo:č", "foo:", "foo9below", "foo:[*%_]"):
            put(key, key)
    assert set(dict(items("foo:"))) == {"foo:a", "foo:😀", "foo:č", "foo:", "foo:[*%_]"}
    assert dict(items("foo:[*%")) == {"foo:[*%_]": "foo:[*%_]"}
    assert len(items("")) == 2008
    # A primary-key range returns the same answer without visiting 2,000 unrelated rows.
    steps = []
    state._db.set_progress_handler(lambda: steps.append(1) or 0, 100)
    try:
        assert not items("unused:")
        assert len(steps) < 5
    finally:
        state._db.set_progress_handler(None, 0)


def test_unused_photo_file_marks_do_not_leave_a_row_per_download(tmp_path):
    state = State(tmp_path / "photos.db")
    state.set("upload_file:1:10", "old")
    state.set("upload_file:1:10", None)
    state.set("upload_file:1:11", None)
    assert state._db.execute("SELECT count(*) FROM meta WHERE value IS NULL").fetchone()[0] == 0


def test_one_answer_groups_photo_rows_once_and_restores_only_asked_live_parts(tmp_path, monkeypatch):
    state = State(tmp_path / "photos.db")
    sync = Syncer(state, None, Settings(photos_dir=str(tmp_path)))
    seen = []
    rows = [SimpleNamespace(asset_id=key) for key in ("A", "AB", "B", "A")]

    def read():
        for r in rows:
            yield r

    monkeypatch.setattr(state, "files", read)
    def capture(group):
        seen.append((group[0].asset_id, len(group)))
        return []

    monkeypatch.setattr(sync, "_kept_marks", capture)
    for key in ("A#video", "AB#video", "A$", "A", "B#video"):
        state.exclude(key, "sample")
    sync.reject_to_cloud(["A", "B"])
    assert seen == [("A", 2), ("B", 1)]
    assert state.excluded() == {"AB#video", "A$", "A"}
    seen.clear()
    sync.reject_to_pc(["B", "A"])
    assert seen == [("B", 1), ("A", 2)]


def test_a_failed_keep_answer_rolls_back_every_photo_and_live_component(tmp_path):
    state = State(tmp_path / "photos.db")
    sync = Syncer(state, None, Settings(photos_dir=str(tmp_path)))
    for key in ("A", "B"):
        state.add_file(FileRow(key, "original", key + ".jpg", 1, False, None), "2026-01-01")
        state.exclude(key + "#video", "sample")
    state._db.execute("""CREATE TEMP TRIGGER stop_keep BEFORE DELETE ON excluded
                         WHEN OLD.asset_id='B#video' BEGIN SELECT RAISE(ABORT, 'disk full'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        sync.reject_to_cloud(["A", "B"])
    assert state.asset_ids() == {"A", "B"}
    assert state.excluded() == {"A#video", "B#video"}
    assert not state._db.in_transaction


def test_deleting_a_cached_drive_file_does_not_scan_the_tree(env_drive_stub):
    class NoScan(dict):
        def __iter__(self):
            pytest.fail("a single cached file needs no descendant scan")

    s = env_drive_stub
    s.cache = NoScan({"file": SimpleNamespace(is_dir=False), "other": SimpleNamespace(is_dir=False)})
    s._forget_cached("file")
    assert list(s.cache.keys()) == ["other"]
    s.cache = {"A": SimpleNamespace(is_dir=True), "A/b": object(), "A/c/d": object(), "ABC": object()}
    s._forget_cached("A")
    assert list(s.cache) == ["ABC"]


@pytest.fixture
def env_drive_stub(tmp_path):
    return de.DriveSyncer(de.DriveState(tmp_path / "d.db"), None, tmp_path, 5)


def test_attachment_cleanup_does_not_materialize_every_unlocked_note(tmp_path, monkeypatch):
    state = NotesState(tmp_path / "n.db")
    sync = NotesSyncer(state, None, tmp_path)
    for key in ("active", "gone", "locked"):
        if key != "gone":
            state.put(key, None, key, "Notes", None, key == "locked")
        state.set("assets:" + key, '{"picture":[2,3]}')
    checked = []
    monkeypatch.setattr(state, "all", lambda: pytest.fail("unnecessary full scan"))
    monkeypatch.setattr(sync, "_retire_assets", lambda key, files, keep, forever: checked.append((key, forever)))
    sync._retry_attachment_cleanup()
    assert sorted(checked) == [("gone", False), ("locked", True)]
