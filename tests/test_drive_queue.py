"""A large batch needs only a few live futures. Invalid caches are never authoritative."""

import json
import threading

import pytest

from skyfold import drive_engine as de
from skyfold.state import State
from tests.test_drive import env, write  # noqa: F401


def test_the_upload_queue_never_holds_the_entire_library(env, monkeypatch):
    sync, drive, root, _ = env
    paths = {f"fresh{i}.dat" for i in range(40)}
    for p in paths:
        write(root, p, p.encode())
    observed = []
    real_wait = de.wait
    owner, writers = threading.get_ident(), set()
    put = sync.state.put

    def track_wait(running, **kw):
        observed.append(len(running))
        return real_wait(running, **kw)

    def track_put(row):
        writers.add(threading.get_ident())
        put(row)

    monkeypatch.setattr(sync.state, "put", track_put)
    monkeypatch.setattr(de, "wait", track_wait)
    result = sync.run()
    assert set(result.up_files) == set(drive.uploads) == paths
    assert result.uploaded == len(paths) and writers == {owner}
    assert max(observed) == de.UPLOAD_WORKERS


def test_stop_with_more_files_than_workers_keeps_confirmed_receipts(env, monkeypatch):
    sync, drive, root, _ = env
    paths = [f"fresh{i}.dat" for i in range(22)]
    for p in paths:
        write(root, p, p.encode())
    put = sync.state.put

    def stop_after_first(row):
        put(row)
        sync.cancel_flag.set()

    monkeypatch.setattr(sync.state, "put", stop_after_first)
    with pytest.raises(de.Cancelled):
        sync.run()
    assert 1 <= len(drive.uploads) <= de.UPLOAD_WORKERS
    assert set(drive.uploads) == set(sync.state.all())
    monkeypatch.setattr(sync.state, "put", put)
    sync.run()
    assert sorted(drive.uploads) == sorted(paths)


@pytest.mark.parametrize("bad", [[], "old", None, {"items": None}, {"items": [None]},
                                 {"items": [{"path": "Dir/P", "size": "bad", "is_dir": False}]},
                                 {"items": [{"path": "Dir/P", "size": 1, "is_dir": "maybe"}]}])
def test_an_invalid_cache_neither_breaks_startup_nor_the_picker(env, tmp_path, bad):
    sync, drive, root, _ = env
    cache = tmp_path / "cache.json"
    if isinstance(bad, dict):
        bad["root"] = str(root)
    cache.write_text(json.dumps(bad), encoding="utf-8")
    again = de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache)
    assert again.cache == {} and de.folder_sizes(cache) == {}
    drive.put("Docs/a.txt", b"data")
    again.run(changed={"Docs/a.txt"})
    assert drive.full_walks == 1 and (root / "Docs/a.txt").read_bytes() == b"data"


def test_cache_and_picker_counts_belong_to_the_session_that_read_them(env, tmp_path):
    sync, drive, root, _ = env
    cache = tmp_path / "cache.json"
    sync.cache_file = cache
    sync.account = "first"
    drive.put("Docs/one.txt", b"abc")
    sync.run()
    other = de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="second")
    assert not other.cache and not de.folder_sizes(cache, account="second")
    same = de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="first")
    assert "Docs/one.txt" in same.cache and de.folder_sizes(cache, account="first")["Docs"] == (1, 3)


def _legacy_cache(env, tmp_path, cloud_only=None):
    sync, drive, root, _ = env
    cache = tmp_path / "cache.json"
    sync.cache_file, sync.account = cache, "first"
    for i in range(5):
        drive.put(f"Docs/{i}.txt", b"abc")
    if cloud_only:
        drive.put(f"Docs/{cloud_only}", b"kept only in iCloud")
    sync.run()
    data = json.loads(cache.read_text(encoding="utf-8"))
    del data["account"]  # format written by 1.5.x
    cache.write_text(json.dumps(data), encoding="utf-8")
    return cache


@pytest.mark.parametrize("cloud_only", [None, "1:1 notes.txt", "Sub/Q:A.pages"])
def test_old_cache_preserves_a_folder_renamed_while_skyfold_was_off(env, tmp_path, cloud_only):
    sync, drive, root, trashed = env
    cache = _legacy_cache(env, tmp_path, cloud_only)
    drive._relocate("Docs", "Archive")
    again = de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="first")
    assert "Docs/0.txt" in again.cache
    result = again.run()
    assert not result.pending_to_pc and not result.downloaded and not trashed
    assert not (root / "Docs").exists() and (root / "Archive/4.txt").read_bytes() == b"abc"
    if cloud_only:
        assert f"Archive/{cloud_only}" in drive.items and not drive.trashed
        assert f"Archive/{cloud_only}" not in again.state.all()


def test_old_cache_is_stamped_on_the_first_unchanged_save(env, tmp_path):
    sync, drive, root, _ = env
    cache = _legacy_cache(env, tmp_path)
    assert not de.folder_sizes(cache, account="first")  # picker alone has no proof of ownership
    again = de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="first")
    assert "Docs/0.txt" in again.cache
    again._save_cache()
    assert json.loads(cache.read_text(encoding="utf-8"))["account"] == "first"
    assert de.folder_sizes(cache, account="first") == {"Docs": (5, 15)}


def test_old_cache_requires_evidence_of_the_right_account_and_root(env, tmp_path):
    sync, drive, root, _ = env
    cache = _legacy_cache(env, tmp_path)
    assert not de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="second").cache
    assert not de.DriveSyncer(sync.state, drive, root.parent, 3, cache_file=cache, account="first").cache
    db = State(tmp_path / "d.db")
    db.set("account", "second")
    assert not de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="first").cache
    (root / de.MARKER).unlink()  # hidden markers cannot be truncated on Windows
    (root / de.MARKER).write_text("marker without account\n", encoding="utf-8")
    db.set("account", "first")
    assert de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="first").cache
    sync.state.reset()  # keeping a root alone is not evidence that this account synced this folder
    assert not de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="first").cache


def test_cloud_only_colons_do_not_invalidate_the_cache(env, tmp_path):
    sync, drive, root, _ = env
    cache = tmp_path / "cache.json"
    sync.cache_file, sync.account = cache, "first"
    drive.put("Docs/one.txt", b"abc")
    drive.put("Docs/1:1 notes.txt", b"x")
    drive.put("Q:A.pages", b"y")
    sync.run()
    again = de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache, account="first")
    assert {"Docs/one.txt", "Docs/1:1 notes.txt", "Q:A.pages"} <= again.cache.keys()
    assert set(again.state.all()) == {"Docs", "Docs/one.txt"}
    assert not again.run(changed={"Docs/one.txt"}).full


def test_a_missing_size_can_never_reduce_the_folder_total(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"items": [
        {"path": "Docs/a", "size": 42, "is_dir": False},
        {"path": "Docs/b", "size": -1, "is_dir": False},
    ]}))
    assert de.folder_sizes(cache)["Docs"] == (2, 42)


@pytest.mark.parametrize("bad", ["../Docs", "C:/Docs", "D:", "Docs/./sub", "Docs//sub", "Docs/..", "Docs\\sub"])
def test_a_bad_relative_path_invalidates_the_whole_cache(env, tmp_path, bad):
    sync, drive, root, _ = env
    cache = tmp_path / "cache.json"
    sync.cache_file = cache
    drive.put("Docs/one.txt", b"abc")
    sync.run()
    data = json.loads(cache.read_text(encoding="utf-8"))
    data["items"].append(dict(data["items"][0], path=bad))
    cache.write_text(json.dumps(data), encoding="utf-8")
    assert not de.DriveSyncer(sync.state, drive, root, 3, cache_file=cache).cache
    assert not de.folder_sizes(cache)


def test_many_own_paths_expire_even_between_cleanup_passes(env, monkeypatch):
    from types import SimpleNamespace

    sync, _, root, _ = env
    now = 100.0
    monkeypatch.setattr(de, "time", SimpleNamespace(monotonic=lambda: now))
    for i in range(3000):
        sync._touch_own(root / str(i))
    assert sync.is_own_path(str(root / "0"))
    previous = sync.own_paths
    now += 0.05
    sync._touch_own(root / "other")
    assert sync.own_paths is previous
    now += 10
    assert not sync.is_own_path(str(root / "0"))
    sync._touch_own(root / "new")
    assert len(sync.own_paths) == 1 and sync.is_own_path(str(root / "new"))
