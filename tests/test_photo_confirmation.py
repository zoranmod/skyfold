"""Never treat a partial iCloud answer as authority to delete a local photo."""

from types import SimpleNamespace as NS

import pytest
from pyicloud.common.cloudkit.client import CloudKitApiError, CloudKitAuthError, CloudKitRateLimited
from pyicloud.common.cloudkit.models import CKLookupResponse
from pyicloud.exceptions import PyiCloudAPIResponseException

from skyfold import engine
from skyfold.remote import AuthRequired, DeleteUnconfirmed, ICloudRemote, LookupIncomplete
from skyfold.worker import SyncWorker
from tests.test_engine import env  # noqa: F401
from tests.test_photo_delete_retry import busy, refused, remote_with
from tests.test_worker import pump, qt  # noqa: F401


def _adapter(records):
    def lookup(**kwargs):
        return CKLookupResponse.model_validate({"records": records})

    client = NS(lookup=lookup)
    photos = NS(libraries={"root": NS(zone_id={"zoneName": "PrimarySync"})}, private_client=client)
    return ICloudRemote(NS(photos=photos))


@pytest.mark.parametrize("records", [
    [],
    [{"recordName": "A", "serverErrorCode": "TRY_AGAIN_LATER"}],
    [{"recordName": "A", "serverErrorCode": "ACCESS_DENIED"}],
    [{"recordName": "someone-else", "serverErrorCode": "NOT_FOUND"}],
    [{"recordName": "A", "recordType": "CPLMaster", "fields": {}}],
])
def test_incomplete_lookup_never_recycles_a_synced_original(env, records):
    s, r, root, recycled = env
    r.add("A", "picture.jpg", b"only copy on PC")
    s.run()
    path = root / s.state.files()[0].rel_path
    complete = r.lookup
    r.list_assets = lambda on_page: iter(())
    r.lookup = _adapter(records).lookup
    result = s.run(force_full=True)
    assert not recycled and path.exists() and s.state.asset_ids() == {"A"}
    assert result.deletions_waiting
    # Even an unchanged change token must allow a targeted retry.
    r.lookup = complete
    reads = r.full_reads
    result = s.run()
    assert r.lookups and r.full_reads == reads and not result.deletions_waiting
    assert path.read_bytes() == b"only copy on PC"


def test_a_partial_batch_holds_the_whole_deletion_decision():
    with pytest.raises(LookupIncomplete):
        _adapter([{"recordName": "A", "serverErrorCode": "NOT_FOUND"}]).lookup(["A", "B"])


def test_unsettled_batch_survives_restart_and_stays_answerable_on_quiet_polls(env):
    s, r, root, recycled = env
    s.settings.delete_threshold = 1
    for i in ("A", "B"):
        r.add(i, f"{i}.jpg", i.encode())
    s.run()
    for i in ("A", "B"):
        r.remove(i)
    lookup = r.lookup
    r.lookup = _adapter([{"recordName": "A", "serverErrorCode": "NOT_FOUND"}]).lookup
    assert s.run(force_full=True).deletions_waiting
    assert not recycled
    r.lookup = lookup
    reads = r.full_reads
    s = engine.Syncer(s.state, r, s.settings)
    for _ in range(2):
        result = s.run()
        assert result.pending and set(result.pending.to_pc) == {"A", "B"}
        assert not recycled and r.full_reads == reads
    s.approve(["A", "B"], "pc")
    assert s.run().deleted_local == 2
    assert not s.run().pending and len(recycled) == 2


@pytest.mark.parametrize("side", ["cloud", "pc"])
def test_restart_does_not_authorize_a_smaller_group_of_deletions(env, side):
    s, r, root, recycled = env
    s.settings.delete_threshold = 1
    for i in ("A", "B"):
        r.add(i, f"{i}.jpg", i.encode())
    s.run()
    paths = {row.asset_id: root / row.rel_path for row in s.state.files()}
    for i in paths:
        if side == "pc":
            r.remove(i)
        else:
            paths[i].unlink()
    assert s.run().pending
    if side == "pc":
        r.add("A", "A.jpg", b"A")
    else:
        paths["A"].write_bytes(b"A")
    s = engine.Syncer(s.state, r, s.settings)
    q = s.run(force_full=True).pending
    assert not recycled and not r.deleted
    assert q and getattr(q, f"to_{side}") == ["B"]


def test_unconfirmed_absence_on_both_sides_does_not_forget_the_pc_deletion(env):
    s, r, root, _ = env
    r.add("A", "picture.jpg", b"photo")
    s.run()
    (root / s.state.files()[0].rel_path).unlink()
    listing, lookup = r.list_assets, r.lookup
    r.list_assets = lambda on_page: iter(())
    r.lookup = _adapter([]).lookup
    result = s.run(force_full=True)
    assert result.deletions_waiting and s.state.asset_ids() == {"A"} and not r.deleted
    r.list_assets, r.lookup = listing, lookup
    assert s.run().deleted_cloud == 1 and r.deleted == ["A"]


@pytest.mark.parametrize("raw", ["{", "null", '{"lookup":[{}]}', '{"pc":"A"}'])
def test_bad_deletion_checks_rebuild_both_sides_without_assuming_approval(env, raw):
    s, r, root, recycled = env
    for aid in ("A", "B"):
        r.add(aid, f"{aid}.jpg", aid.encode())
    s.run()
    paths = {row.asset_id: root / row.rel_path for row in s.state.files()}
    paths["A"].unlink()
    r.remove("B")
    s.state.set("photo_deletion_checks", raw)
    s = engine.Syncer(s.state, r, s.settings)
    result = s.run()
    assert result.full_scan and not result.errors
    assert result.pending.to_cloud == ["A"] and result.pending.to_pc == ["B"]
    assert not recycled and not r.deleted and paths["B"].exists()
    assert not s.run().full_scan  # the saved question is readable again
    s.approve(["A"], "cloud")
    s.approve(["B"], "pc")
    assert not s.run().pending
    assert r.deleted == ["A"] and len(recycled) == 1
    assert s.state.get("photo_deletion_checks") is None


@pytest.mark.parametrize("record", [
    {"recordName": "A", "deleted": True},
    {"recordName": "A", "serverErrorCode": "NOT_FOUND"},
    {"recordName": "A", "recordType": "CPLAsset", "fields": {"isDeleted": {"type": "INT64", "value": 1}}},
])
def test_explicitly_gone_is_still_honoured(record):
    assert _adapter([record]).lookup(["A"]) == {}


def test_aborted_change_feed_falls_back_instead_of_skipping_records():
    adapter = _adapter([])
    reply = CKLookupResponse.model_validate({"records": [
        {"recordName": "A", "serverErrorCode": "TRY_AGAIN_LATER"},
    ]})
    adapter.photos.private_client.iter_changes = lambda **kw: [NS(syncToken="next", records=reply.records)]
    assert adapter.changes("before") is None


@pytest.mark.parametrize("pages", [[], [NS(syncToken="before", records=[], moreComing=True)],
                                   [NS(syncToken="next", records=[], moreComing=True)]])
def test_missing_and_nonadvancing_photo_pages_fall_back_to_a_full_read(pages):
    adapter = _adapter([])
    adapter.photos.private_client.iter_changes = lambda **kw: iter(pages)
    assert adapter.changes("before") is None


def test_a_changed_photo_without_its_master_is_not_silently_skipped():
    adapter = _adapter([])
    reply = CKLookupResponse.model_validate({"records": [
        {"recordType": "CPLAsset", "recordName": "A", "fields": {
            "masterRef": {"type": "REFERENCE", "value": {"recordName": "master"}}}},
    ]})
    adapter.photos.private_client.iter_changes = lambda **kw: [NS(syncToken="next", records=reply.records)]
    assert adapter.changes("before") is None


@pytest.mark.parametrize("action", ["restore", "stop"])
def test_busy_retry_rechecks_the_local_file_and_stop(env, action):
    s, r, root, _ = env
    r.add("A1", "pic.jpg", b"picture")
    s.run()
    path = root / s.state.files()[0].rel_path
    path.unlink()
    calls = []

    def delete():
        calls.append("request")
        if len(calls) == 1:
            if action == "restore":
                path.write_bytes(b"picture")
            else:
                s.cancel_flag.set()
            raise busy()
        return True

    remote, _ = remote_with([])
    remote._assets["A1"] = NS(delete=delete)
    remote.cursor, remote.lookup = r.cursor, r.lookup
    remote.list_assets, remote.albums = r.list_assets, r.albums
    s.remote = remote
    if action == "stop":
        with pytest.raises(engine.Cancelled):
            s.run()
    else:
        result = s.run()
        assert not result.errors and not result.deleted_cloud
    assert calls == ["request"] and s.state.asset_ids() == {"A1"}


def test_busy_then_permission_failure_is_not_a_lost_reply():
    remote, _ = remote_with([busy(), PyiCloudAPIResponseException("view only", 403)])
    with pytest.raises(PyiCloudAPIResponseException):
        remote.delete("A1")


def _wrapped_cloudkit(message, reason=None):
    # PhotosCloudKitClient.modify wraps the 200+serverErrorCode and HTTP errors
    # without passing a status to PyiCloudAPIResponseException.
    data = {"records": [{"recordName": "A1", "serverErrorCode": reason}]} if reason else None
    exc = PyiCloudAPIResponseException(message)
    exc.__cause__ = CloudKitApiError(message, payload=data)
    return exc


@pytest.mark.parametrize("problem", [
    _wrapped_cloudkit("HTTP 503"), _wrapped_cloudkit("busy", "TRY_AGAIN_LATER"),
    CloudKitRateLimited("busy", retry_after=0),
])
def test_pinned_cloudkit_busy_also_retries_before_reporting_a_conflict(problem):
    remote, calls = remote_with([problem, _wrapped_cloudkit("revision changed", "CONFLICT")])
    with pytest.raises(DeleteUnconfirmed):
        remote.delete("A1")
    assert len(calls) == 2


def test_a_server_wait_longer_than_our_retry_goes_to_the_next_pass():
    remote, calls = remote_with([CloudKitRateLimited("busy", retry_after=300)])
    with pytest.raises(DeleteUnconfirmed):
        remote.delete("A1")
    with pytest.raises(DeleteUnconfirmed):
        remote.delete("A1")
    assert len(calls) == 1


def _pending_delete(env, answers):
    s, r, root, _ = env
    r.add("A1", "pic.jpg", b"picture")
    s.run()
    (root / s.state.files()[0].rel_path).unlink()
    remote, calls = remote_with(answers)
    remote.cursor, remote.lookup = r.cursor, r.lookup
    remote.list_assets, remote.albums = r.list_assets, r.albums
    s.remote = remote
    errors = []
    s.cb.activity = lambda kind, text, *a, **kw: errors.append(text) if kind == "error" else None
    return s, calls, errors


@pytest.mark.parametrize("answers", [[busy(), refused()], [False, False]])
def test_unconfirmed_after_a_busy_pass_never_counts_as_an_error(env, answers):
    s, calls, errors = _pending_delete(env, [busy(), busy(), busy(), *answers])
    assert not s.run().errors and len(calls) == 3
    while len(calls) < 5:
        before = len(calls)
        result = s.run()
        assert len(calls) > before
        assert result.deletions_waiting and not result.errors and not errors
        assert s.state.asset_ids() == {"A1"}
    env[1].remove("A1")
    assert not s.run(force_full=True).deletions_waiting
    assert not s.state.asset_ids() and not errors


def test_retry_after_only_counts_actual_busy_requests(env, monkeypatch):
    now = 1000
    monkeypatch.setattr("skyfold.remote.time", NS(monotonic=lambda: now))
    answers = [CloudKitRateLimited("slow down", retry_after=300) for _ in range(2)]
    s, calls, errors = _pending_delete(env, answers)
    for now in (1000, 1120, 1240):
        result = s.run()
        assert result.deletions_waiting and not result.errors and not errors
        assert len(calls) == 1
    now = 1360
    assert s.run().errors == 1 and len(calls) == 2 and len(errors) == 1
    assert "Couldn't delete in iCloud" in errors[0]


def test_a_busy_service_does_not_retry_every_photo_in_a_batch(env):
    s, r, root, _ = env
    for i in range(3):
        r.add(str(i), f"{i}.jpg", b"picture")
    s.run()
    for row in s.state.files():
        (root / row.rel_path).unlink()
    calls = []
    delete = r.delete

    def unavailable(aid):
        calls.append(aid)
        raise busy()

    r.delete = unavailable
    assert s.run().deletions_waiting and len(calls) == 1
    assert s.state.asset_ids() == {"0", "1", "2"}
    r.delete = delete
    assert s.run().deleted_cloud == 3


def test_cloudkit_authentication_failure_reaches_the_sign_in_path():
    remote, calls = remote_with([CloudKitAuthError("HTTP 401: unauthorized")])
    with pytest.raises(AuthRequired):
        remote.delete("A1")
    assert len(calls) == 1


def test_worker_clears_the_waiting_message_only_after_confirmation(qt):
    _, worker, thread, driver, remote, root, states, *_ = qt
    thread.start()
    assert pump(lambda: states and states[-1][0] == "idle"), states
    remote.remove("A1")
    remote.oldest_token = remote.version  # force a full read on the next quick sync
    lookup = remote.lookup
    remote.lookup = _adapter([]).lookup
    states.clear()
    driver.syncNow.emit(True)
    assert pump(lambda: states and states[-1][0] == "idle"), states
    assert "confirmation from iCloud" in states[-1][1]
    assert (root / "2025/11/IMG_0001.HEIC").exists()
    remote.lookup = lookup
    states.clear()
    driver.syncNow.emit(False)
    assert pump(lambda: states and states[-1][0] == "idle"), states
    assert "Everything is in sync" in states[-1][1]
    assert not (root / "2025/11/IMG_0001.HEIC").exists()


def test_continued_failure_does_not_keep_returning_to_success(env):
    s, r, root, _ = env
    r.add("A", "pic.jpg", b"picture")
    s.run()
    path = root / s.state.files()[0].rel_path
    path.unlink()
    r.delete = lambda *_: (_ for _ in ()).throw(busy())
    first, second, third = s.run(), s.run(), s.run()
    assert [first.errors, second.errors, third.errors] == [0, 1, 1]
    assert first.deletions_waiting
    path.write_bytes(b"picture")
    assert not s.run().deletions_waiting and not s._busy_deletes


def test_stop_while_waiting_for_session_skips_the_first_delete(env):
    s, r, root, _ = env
    r.add("A1", "pic.jpg", b"picture")
    s.run()
    (root / s.state.files()[0].rel_path).unlink()
    sent = []
    session = NS(request=lambda *a, **kw: sent.append("sent"))
    api = NS(session=session)
    SyncWorker._serialize_requests(api)
    remote = ICloudRemote(api)

    def delete():
        s.cancel_flag.set()
        session.request("POST", "synthetic")
        return True

    remote._assets["A1"] = NS(delete=delete)
    remote.cursor, remote.lookup = r.cursor, r.lookup
    remote.list_assets, remote.albums = r.list_assets, r.albums
    s.remote = remote
    with pytest.raises(engine.Cancelled):
        s.run()
    assert not sent and s.state.asset_ids() == {"A1"}
