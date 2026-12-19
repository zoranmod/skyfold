"""Synthetic CloudKit assets and slow favourite requests. No account or network."""

from types import SimpleNamespace as NS

import pytest
from pyicloud.common.cloudkit.client import CloudKitRateLimited

from skyfold.remote import ICloudRemote
from skyfold.worker import SyncWorker
from tests.test_photos_window import made_up, qapp, window  # noqa: F401


def _library(n):
    calls = []

    def asset(i):
        return NS(id=str(i), delete=lambda: calls.append(("delete", str(i))),
                  set_favorite=lambda v: calls.append((v, str(i))))

    library = NS(photos=(asset(i) for i in range(n)))
    r = ICloudRemote(NS(photos=NS(all=library)))
    r._convert = lambda a: a.id
    assert list(r.list_assets()) == [str(i) for i in range(n)]
    return r, asset, calls


def test_raw_cloudkit_records_do_not_grow_with_the_entire_library():
    r, _, _ = _library(30_000)
    assert len(r._assets) <= 512


def test_old_photos_can_still_be_deleted_or_favourited_in_chunks():
    r, asset, calls = _library(5000)
    reads = []

    def lookup(ids):
        reads.append(list(ids))
        for aid in ids:
            r._remember(aid, asset(aid))
        return dict.fromkeys(ids)

    r.lookup = lookup
    requested = ["4999"] + [str(i) for i in range(99)]
    r.prepare_updates(requested)
    for aid in requested:
        r.set_favorite(aid, True)
    assert calls == [(True, aid) for aid in requested] and len(reads) == 1
    r.delete("1024")
    assert calls[-1] == ("delete", "1024") and reads[-1] == ["1024"]
    assert "1024" not in r._assets


def test_a_record_rejected_by_icloud_is_not_used_again_on_the_next_click():
    r, asset, calls = _library(2)
    r._assets["1"].set_favorite = lambda _: (_ for _ in ()).throw(RuntimeError("old version"))
    with pytest.raises(RuntimeError):
        r.set_favorite("1", True)
    r.lookup = lambda ids: r._remember("1", asset("1"))
    r.set_favorite("1", True)
    assert calls == [(True, "1")]


def test_a_late_success_does_not_acknowledge_a_third_heart_click(qapp, made_up):
    w = window(qapp, made_up)
    try:
        photo = w.by_id["A3"]
        for choice in (True, False, True):
            w.set_favorite([photo], choice)
        w.favorite_result(["A3"], True, [], "")
        w.favorite_result(["A3"], False, [], "")
        assert photo.favorite and w._pending_fav == {"A3": True}
        w.favorite_result(["A3"], True, ["A3"], "offline")
        assert not photo.favorite
        assert not w._pending_fav and not w._fav_confirmed
    finally:
        w.close()


def test_cloudkit_throttling_stops_a_whole_favourites_batch():
    sent, said = [], []

    def unavailable(aid, value):
        sent.append(aid)
        raise CloudKitRateLimited("wait", retry_after=300)

    fake = NS(syncer=NS(remote=NS(set_favorite=unavailable)), account_gen=1,
              favoritesSet=NS(emit=lambda *args: said.append(args)))
    SyncWorker.set_favorites(fake, ["A", "B", "C"], True, 1)
    assert sent == ["A"] and said[-1][2] == ["A", "B", "C"]


def test_account_change_while_fetching_the_next_batch_never_sends_it():
    sent, said = [], []
    remote = NS(set_favorite=lambda aid, value: sent.append(aid))
    fake = NS(syncer=NS(remote=remote), account_gen=1,
              favoritesSet=NS(emit=lambda *args: said.append(args)))
    remote.prepare_updates = lambda ids: setattr(fake, "account_gen", 2)
    SyncWorker.set_favorites(fake, ["A", "B"], True, 1)
    assert not sent and said[-1][2] == ["A", "B"]


def test_a_reply_for_a_closed_window_does_not_reach_its_replacement(qapp, made_up):
    from skyfold.app import Controller

    w = window(qapp, made_up)
    controller = NS(_dialogs={"photos": w}, _photos_view=2)
    try:
        w.set_favorite([w.by_id["A3"]], True)
        Controller._favorites_set(controller, ["A3"], True, [], "", 1)
        assert w._pending_fav == {"A3": True}
        Controller._favorites_set(controller, ["A3"], True, ["A3"], "offline", 2)
        assert not w.by_id["A3"].favorite and not w._pending_fav
    finally:
        w.close()


def test_favourite_rechecks_account_after_waiting_for_the_apple_session():
    sent, said = [], []
    session = NS(request=lambda *a, **kw: sent.append("sent"))
    api = NS(session=session)
    SyncWorker._serialize_requests(api)
    remote = ICloudRemote(api)
    fake = NS(syncer=NS(remote=remote), account_gen=1,
              favoritesSet=NS(emit=lambda *args: said.append(args)))

    def set_favorite(value):
        fake.account_gen = 2
        session.request("POST", "synthetic")

    remote._remember("A", NS(set_favorite=set_favorite))
    SyncWorker.set_favorites(fake, ["A"], True, 1, 9)
    assert not sent and said[-1][2] == ["A"] and said[-1][-1] == 9
