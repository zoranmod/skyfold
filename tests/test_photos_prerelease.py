"""Photos: findings of the pre-release review (deletions while iCloud is busy, restored folders)."""
import os
import shutil

from pyicloud.exceptions import PyiCloudAPIResponseException as ApiError

from skyfold import engine
from skyfold import remote as rem
from tests.test_engine import env  # noqa: F401
from tests.test_photos_window import _answer_delete, made_up, pump, qapp, window  # noqa: F401


def five():
    return ApiError("Internal", 500)


def fill(s, r, root, n):
    for i in range(n):
        r.add(f"A{i:02}", f"I{i:02}.jpg", b"z%d" % i)
    s.run()
    return {x.asset_id: root / x.rel_path for x in s.state.files()}


def test_one_photo_icloud_fails_on_does_not_hold_up_the_others(env):  # noqa: F811
    s, r, root, _ = env
    for x in fill(s, r, root, 3).values():
        x.unlink()
    real = r.delete

    def delete(a):
        if a == "A00":
            raise five()
        real(a)

    r.delete = delete
    for _ in range(5):
        s.run()
    assert r.deleted == ["A01", "A02"]


def test_an_answered_question_is_not_asked_again_because_icloud_was_busy(env):  # noqa: F811
    s, r, root, _ = env
    for x in fill(s, r, root, 10).values():
        x.unlink()
    q = s.run().pending
    s.approve(q.to_cloud, "cloud")
    real, n = r.delete, [0]

    def delete(a):
        n[0] += 1
        if n[0] == 3:
            raise five()
        real(a)

    r.delete = delete
    s.run(force_full=True)
    assert not s.run().pending and len(r.deleted) == 10


def test_photos_deleted_later_are_not_covered_by_the_earlier_answer(env):  # noqa: F811
    s, r, root, _ = env
    paths = fill(s, r, root, 20)
    for a in list(paths)[:10]:
        paths[a].unlink()
    q = s.run().pending
    s.approve(q.to_cloud, "cloud")
    real = r.delete

    def busy(_a):
        raise five()

    r.delete = busy
    s.run(force_full=True)
    for a in list(paths)[10:]:
        paths[a].unlink()
    r.delete = real
    assert len(s.run().pending.to_cloud) == 20 and r.deleted == []


def test_a_photo_without_an_answer_does_not_stop_other_deletions(env):  # noqa: F811
    s, r, root, trashed = env
    fill(s, r, root, 4)
    look, listing = r.lookup, r.list_assets

    def lookup(ids):
        if "A00" in ids:
            raise rem.LookupIncomplete("x")
        return look(ids)

    r.lookup = lookup
    r.list_assets = lambda on_page=None: (a for a in listing() if a.id != "A00")
    s.run(force_full=True)
    r.remove("A01")
    for _ in range(3):
        s.run()
    assert len(trashed) == 1 and len(s.state.files()) == 3


def test_an_unanswered_lookalike_does_not_stop_the_sync(env):  # noqa: F811
    s, r, root, _ = env
    p = fill(s, r, root, 1)["A00"]
    (root / "x").mkdir()
    (root / "x" / p.name).write_bytes(b"zz")  # same name and size, another picture
    p.unlink()

    def lookup(_ids):
        raise rem.LookupIncomplete("x")

    r.lookup = lookup
    r.add("NEW", "new.jpg", b"new")
    s.run()
    assert list(root.rglob("new.jpg")) and r.deleted == []


def test_the_limit_counts_photos_that_wait_for_an_answer(env):  # noqa: F811
    s, r, root, _ = env
    for x in fill(s, r, root, 5).values():
        x.unlink()
    listing = r.list_assets
    r.list_assets = lambda on_page=None: (a for a in listing() if a.id in ("A00", "A01"))

    def lookup(_ids):
        raise rem.LookupIncomplete("x")

    r.lookup = lookup
    s.run(force_full=True)
    assert r.deleted == []


def test_the_video_of_a_deleted_live_photo_goes_when_the_reply_was_lost(env):  # noqa: F811
    s, r, root, _ = env
    r.add("L", "l.heic", b"x", live=b"v")
    s.run()
    next(root.rglob("l.heic")).unlink()
    real = r.delete

    def delete(a):
        real(a)
        raise five()

    r.delete = delete
    for _ in range(3):
        s.run()
    assert not list(root.rglob("*.MOV"))


def test_a_restored_backup_asks_before_anything_is_deleted_in_icloud(env, tmp_path):  # noqa: F811
    s, r, root, _ = env
    s.settings.apple_id = "a@example.invalid"
    fill(s, r, root, 2)
    backup = tmp_path / "backup"
    shutil.copytree(root, backup)
    r.add("NEW", "new.jpg", b"after the backup")
    s.run()
    root.rename(tmp_path / "old")
    backup.rename(root)
    for _ in range(3):  # also not by waiting
        pending = s.run().pending
        assert pending.to_cloud == ["NEW"] and r.deleted == []
    s.reject_to_cloud(["NEW"])
    s.run(force_full=True)
    assert list(root.rglob("new.jpg")) and r.deleted == []
    next(root.rglob("new.jpg")).unlink()  # from then on an ordinary deletion again
    s.run()
    assert r.deleted == ["NEW"]


def test_delete_works_after_a_photo_was_edited_in_place(qapp, made_up, monkeypatch):  # noqa: F811
    st, _root = made_up
    w = window(qapp, made_up)
    gone = []
    monkeypatch.setattr(engine, "recycle", lambda p: (gone.append(p), p.unlink()))
    _answer_delete(monkeypatch)["delete"] = True
    try:
        it = w.by_id["A3"]
        before = it.path.stat()
        st.set("fid:A3#original", f"{before.st_dev}:{before.st_ino}")
        with open(it.path, "r+b") as f:
            f.write(b"edited!")
        os.utime(it.path, ns=(before.st_atime_ns, before.st_mtime_ns + 5_000_000_000))
        for _ in range(2):
            if "A3" in w.by_id:
                w.delete_items([w.by_id["A3"]])
            pump(qapp, lambda: not w._deleting and not w._loading)
            pump(qapp, lambda: not w._loading)
        assert gone
    finally:
        w.close()


def _put_backup_back(s, r, root, tmp_path):
    s.settings.apple_id = "a@example.invalid"
    for i in range(2):
        r.add(f"A{i}", f"I{i}.jpg", b"z%d" % i)
    s.run()
    shutil.copytree(root, tmp_path / "backup")
    r.add("NEW", "new.jpg", b"after")
    s.run()
    root.rename(tmp_path / "old")
    (tmp_path / "backup").rename(root)


def test_a_backup_put_back_downloads_what_it_lacks_when_nothing_is_deleted_in_icloud(env, tmp_path):  # noqa: F811
    s, r, root, _ = env
    s.settings.delete_pc_to_cloud = False
    _put_backup_back(s, r, root, tmp_path)
    assert not s.run().pending
    s.run()
    assert "NEW" not in s.state.excluded() and r.deleted == []
    assert list(root.rglob("new.jpg"))


def test_an_unanswered_photo_does_not_read_the_library_at_every_check(env):  # noqa: F811
    from skyfold import remote

    s, r, root, _ = env
    for i in range(4):
        r.add(f"A{i}", f"I{i}.jpg", b"z%d" % i)
    s.run()
    lookup, listing, reads = r.lookup, r.list_assets, []

    def unanswered(ids):
        if "A0" in ids:
            raise remote.LookupIncomplete("x")
        return lookup(ids)

    def all_but_one(on_page=None):
        reads.append(1)
        return (a for a in listing() if a.id != "A0")

    r.lookup, r.list_assets = unanswered, all_but_one
    next(root.rglob("I0.jpg")).unlink()
    for _ in range(5):
        assert s.run().deletions_waiting
    assert len(reads) <= 1
    r.lookup, r.list_assets = lookup, listing
    s.run()
    assert r.deleted == ["A0"]
