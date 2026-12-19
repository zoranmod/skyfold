"""Interruption, failed writes and state boundaries. Only isolated SQLite files."""

import sqlite3

import pytest

from skyfold.drive_engine import DriveState
from skyfold.notes_engine import NotesState
from skyfold.state import FileRow, State


@pytest.mark.parametrize("kind", ["photos", "drive"])
def test_a_failed_commit_does_not_leave_the_sync_database_locked(tmp_path, kind):
    state = (State if kind == "photos" else DriveState)(tmp_path / "state.db")
    transaction = state._transaction if kind == "photos" else state.transaction
    get = state.get if kind == "photos" else state.get_meta
    put = state.set if kind == "photos" else state.set_meta

    def refuse_commit(op, arg, *_):
        if op == sqlite3.SQLITE_TRANSACTION and arg == "COMMIT":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    put("marker", "original")
    state._db.set_authorizer(refuse_commit)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            with transaction():
                put("marker", "uncommitted")
    finally:
        state._db.set_authorizer(None)
    assert not state._db.in_transaction
    assert get("marker") == "original"
    with transaction():
        put("marker", "retry")
    assert get("marker") == "retry"


@pytest.mark.parametrize("kind", ["photos", "notes"])
def test_reset_keeps_rows_and_cursor_together_if_one_statement_fails(tmp_path, kind):
    path = tmp_path / "state.db"
    if kind == "notes":
        state = NotesState(path)
        state.put("id", "sample.html", "Sample", "Notes", "2026-12-01", False)
        table = "notes_meta"
    else:
        state = State(path)
        state.add_file(FileRow("id", "photo", "sample.jpg", 1, False, None), "2026-12-01")
        table = "meta"
    state.set("marker", "previous-cursor")
    state._db.execute(f"""CREATE TEMP TRIGGER interrupt_reset BEFORE DELETE ON {table}
                          BEGIN SELECT RAISE(ABORT, 'synthetic interruption'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic interruption"):
        state.reset()
    check = type(state)(path)
    assert check.get("marker") == "previous-cursor"
    assert ("id" in check.all() if kind == "notes" else "id" in check.asset_ids())
    assert not state._db.in_transaction
    state._db.execute("DROP TRIGGER interrupt_reset")
    state.reset()
    assert check.get("marker") is None
    assert not (check.all() if kind == "notes" else check.asset_ids())
