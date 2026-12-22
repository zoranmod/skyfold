"""CloudKit responses are local models. The exported pages contain only invented text."""

from types import SimpleNamespace as NS

import pytest
from pyicloud.common.cloudkit.models import CKZoneChangesZone
from pyicloud.services.notes.client import NotesAuthError
from pyicloud.services.notes.service import NotesService

from skyfold import notes_engine as ne
from skyfold.remote import AuthRequired
from tests.test_notes import env  # noqa: F401


def _adapter(pages):
    raw = NS(changes=lambda *, zone_req: pages(zone_req))
    svc = NotesService.__new__(NotesService)
    svc._raw = raw
    svc._matches_current_sync_cursor = lambda since: False
    svc._folder_name_cache = {}
    return ne.ICloudNotes(NS(notes=svc))


def _page(records=(), token="next", more=False):
    return CKZoneChangesZone.model_validate(
        {"records": list(records), "zoneID": {"zoneName": "Notes"}, "syncToken": token, "moreComing": more})


@pytest.mark.parametrize("read", ["full", "quick", "folders"])
def test_cloudkit_errors_never_become_an_empty_notes_or_folder_list(read):
    adapter = _adapter(lambda req: [_page([{"recordName": "A", "serverErrorCode": "TRY_AGAIN_LATER"}])])
    with pytest.raises(ne.SyncError):
        if read == "folders":
            adapter.folders()
        else:
            adapter.changes(None if read == "full" else "previous")


@pytest.mark.parametrize("pages", [[], [_page(more=True)], [_page(more=True), _page(more=True)]])
def test_no_zone_or_broken_pagination_cannot_advance_the_notes_token(pages):
    with pytest.raises(ne.SyncError):
        _adapter(lambda req: pages).changes(None)


@pytest.mark.parametrize("since", [None, "previous"])
def test_notes_request_includes_the_private_record_type_recognised_by_pyicloud(since):
    def answer(req):
        rows = [{"recordName": "id", "recordType": "PasswordProtectedNote", "fields": {}}]
        return [_page([r for r in rows if r["recordType"] in req.desiredRecordTypes])]

    adapter = _adapter(answer)
    raw = adapter.svc._raw
    notes = adapter.changes(since)
    assert [(n.id, n.locked) for n in notes] == [("id", True)]
    assert adapter.svc._raw is raw


def test_cloudkit_authentication_uses_the_same_sign_in_recovery_as_photos():
    def fail(req):
        raise NotesAuthError("session ended")

    with pytest.raises(AuthRequired):
        _adapter(fail).changes(None)


def test_full_read_restores_all_missing_pages_even_if_the_cursor_is_current(env):
    s, r, root, _ = env
    for i in range(4):
        r.put(str(i), f"Title {i}")
    s.run()
    s.run()  # one-time housekeeping
    for row in s.state.all().values():
        (root / row[1]).unlink()
    s.MAX_PER_RUN = 2
    assert s.run(full=True).more
    # Restart from the same database, without a change on the phone.
    again = ne.NotesSyncer(s.state, r, root)
    assert again.run().exported == 2
    assert all((root / row[1]).exists() for row in s.state.all().values())
    assert not again.run().full


def test_interrupted_full_repair_continues_even_when_the_cloud_is_quiet(env):
    s, r, root, _ = env
    r.put("A", "Test")
    s.run()
    s.run()
    path = root / s.state.all()["A"][1]
    path.unlink()
    export = r.export
    r.export = lambda *a: (_ for _ in ()).throw(ne.Cancelled())
    with pytest.raises(ne.Cancelled):
        s.run(full=True)
    r.export = export
    assert s.run().exported == 1 and path.exists()


@pytest.mark.parametrize("trigger", ["first", "daily", "rename", "expired"])
def test_held_export_does_not_pin_full_reads_or_lose_the_retry(env, trigger):
    s, r, root, _ = env
    if trigger != "first":
        r.put("A", "Plan")
        s.run()
        s.run()  # one-time quality update
    if trigger == "rename":
        r.dirs["F1"] = ("Work", None)
        r.v += 1  # the note itself has no change in the incremental feed
    else:
        r.put("A", "Plan", body="new page")
    r.put("B", "Other")
    reads, errors = [], []
    changes, export = r.changes, r.export
    expired = s.state.get("cursor") if trigger == "expired" else None

    def read(since):
        reads.append(since)
        if since and since == expired:
            raise RuntimeError("CHANGE_TOKEN_EXPIRED")
        return changes(since)

    def fail_one(nid, *args):
        if nid == "A":
            raise OSError("attachment unavailable")
        export(nid, *args)

    r.changes, r.export = read, fail_one
    s.cb.activity = lambda kind, text, *a, **kw: errors.append(text) if kind == "error" else None
    first = s.run(full=trigger == "daily")
    assert first.full and first.errors == 1 and first.exported == 1
    second = s.run()
    assert not second.errors and second.held and len(errors) == 1
    assert not s.state.get("full_pending")
    again = ne.NotesSyncer(s.state, r, root, s.cb)
    assert again.run(full=True).held and len(errors) == 1
    reads.clear()
    r.put("C", "Later")
    result = again.run()
    assert not result.full and result.held and result.exported == 1
    assert reads and None not in reads and len(errors) == 1
    index = root / "Notes.html"
    mtime = index.stat().st_mtime_ns
    assert not again.run().full and len(errors) == 1
    assert index.stat().st_mtime_ns == mtime
    r.export = export  # same note version, no new change event
    fixed = again.run()
    assert not fixed.full and not fixed.held and fixed.exported == 1
    assert not s.state.get("failed:A") and None not in reads
    assert (root / ("Work" if trigger == "rename" else "Notes") / "Plan.html").exists()


@pytest.mark.parametrize("change", ["lock", "delete", "edit"])
def test_fresh_changes_win_over_a_held_export_even_after_restart(env, change):
    s, r, root, _ = env
    r.put("A", "Test")
    export = r.export
    r.export = lambda *a: (_ for _ in ()).throw(OSError("offline attachment"))
    assert s.run().errors == 1 and s.run().held
    if change == "delete":
        r.delete("A")
    else:
        r.put("A", "New title", locked=change == "lock")
    r.export = export
    again = ne.NotesSyncer(s.state, r, root)
    again.run()
    again.run()
    assert not s.state.get("failed:A") and not (root / "Notes/Test.html").exists()
    assert (root / "Notes/New title.html").exists() == (change == "edit")
    assert r.exports == (1 if change == "edit" else 0)


def test_a_legacy_failure_is_upgraded_quietly_and_survives_a_short_listing(env):
    s, r, root, _ = env
    r.put("A", "Plan")
    s.state.set("failed:A", r.notes["A"].modified.isoformat())
    export, changes = r.export, r.changes
    r.export = lambda *a: (_ for _ in ()).throw(OSError("still unavailable"))
    result = s.run()
    assert result.held and not result.errors and not s.state.get("full_pending")
    r.changes = lambda since: []
    s.run(full=True)
    r.export, r.changes = export, changes
    assert s.run().exported == 1
    assert (root / "Notes/Plan.html").exists() and not s.state.get("failed:A")


def test_locks_are_applied_before_slow_or_failed_exports_regardless_of_feed_order(env):
    s, r, root, _ = env
    r.put("private", "Plan", body="only the synthetic note")
    s.run()
    p = root / s.state.all()["private"][1]
    r.put("download", "Large file")
    r.put("private", "Plan", locked=True)
    r.export = lambda *a: (_ for _ in ()).throw(ne.Cancelled())
    with pytest.raises(ne.Cancelled):
        s.run()
    assert not p.exists() and s.state.all()["private"][5]
    assert p.name not in (root / "Notes.html").read_text(encoding="utf-8")


def test_lock_with_a_busy_page_still_withdraws_the_images_immediately(env, monkeypatch):
    s, r, root, _ = env
    asset = root / "_assets" / "A" / "photo.jpg"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"picture")
    r.put("A", "Plan", body='<img src="../_assets/A/photo.jpg">')
    s.run()
    page = root / s.state.all()["A"][1]
    drop = s._drop

    def busy(p, forever):
        if p == page:
            raise PermissionError("busy")
        drop(p, forever)

    monkeypatch.setattr(s, "_drop", busy)
    r.put("A", "Plan", locked=True)
    assert s.run().errors
    assert page.exists() and not asset.exists() and s.state.all()["A"][5]
    monkeypatch.setattr(s, "_drop", drop)
    assert not s.run().errors and not page.exists()


def test_locked_note_is_checked_again_at_export_if_its_status_changed(env):
    s, r, root, _ = env
    r.put("A", "Was readable")
    s.run()
    page = root / s.state.all()["A"][1]
    r.put("A", "Was readable", body="in progress")
    record = NS(recordType="PasswordProtectedNote", recordName="A")
    r.export = ne.ICloudNotes(NS(notes=NS(_lookup_note_record=lambda nid: record))).export
    s.run()
    assert s.state.all()["A"][5] and not page.exists()


def test_partial_export_on_lost_login_is_tracked_for_privacy_cleanup(env):
    s, r, root, _ = env
    r.put("A", "Original")
    s.run()
    r.put("A", "Original", body="with picture")
    extra = root / f"_assets/A/icloud-asset-{'a' * 32}"

    def interrupted(*args):
        extra.parent.mkdir(parents=True, exist_ok=True)
        extra.write_bytes(b"partial")
        raise AuthRequired("session ended")

    r.export = interrupted
    with pytest.raises(AuthRequired):
        s.run()
    r.put("A", "Original", locked=True)
    s.run()
    assert not extra.exists()


def test_folder_map_and_cursor_commit_as_one_change(env):
    import sqlite3

    s, r, root, _ = env
    r.put("A", "Plan")
    s.run()
    original = s.state.get("cursor"), s.state.get("folder_paths")
    s.state.set("full_pending", "1")
    s.state._db.execute("""CREATE TEMP TRIGGER stop_read BEFORE DELETE ON notes_meta
                           WHEN OLD.key='full_pending' BEGIN SELECT RAISE(ABORT, 'disk full'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        s.state.finish_read("changed", {"new": "New title"})
    assert (s.state.get("cursor"), s.state.get("folder_paths")) == original
    assert s.state.get("full_pending") and not s.state._db.in_transaction


def test_all_new_locks_disappear_from_the_reader_before_first_removal(env, monkeypatch):
    s, r, root, _ = env
    for i in ("A", "B"):
        r.put(i, f"Title {i}")
    s.run()
    for i in ("A", "B"):
        r.put(i, f"Title {i}", locked=True)
    drop = s._drop
    checked = []

    def withdraw(p, forever):
        checked.append(p.name)
        assert all(row[5] for row in s.state.all().values())
        index = (root / "Notes.html").read_text(encoding="utf-8")
        assert not any(f"Title {i}.html" in index for i in ("A", "B"))
        drop(p, forever)

    monkeypatch.setattr(s, "_drop", withdraw)
    s.run()
    assert len(checked) == 2
