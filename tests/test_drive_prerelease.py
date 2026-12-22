"""Drive: findings of the pre-release review (interrupted replacements, shares, unfinished moves)."""
import os
import shutil

import pytest
import requests

import tests.test_drive_streamed_upload as su
from skyfold import drive_engine as de
from skyfold.drive_remote import DriveItem
from skyfold.engine import Cancelled
from tests.test_drive import env, write  # noqa: F401
from tests.test_drive_shared_folders import PLANS, SHARE, FakeWeb, Resp, _synced_share, adapter, shared_env  # noqa: F401


def pc_files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and not p.name.startswith(".skyfold"))


def test_an_edit_whose_upload_was_cut_off_is_not_recycled_as_synced(env, monkeypatch):  # noqa: F811
    s, d, root, trashed = env
    d.put("Work/report.txt", b"v1")
    d.put("Work/other.txt", b"o")
    s.run()
    s.run()
    write(root, "Work/report.txt", b"v2 only on this PC")
    real = d.trash

    def cut_off(item):
        real(item)
        raise Cancelled()

    monkeypatch.setattr(d, "trash", cut_off)
    with pytest.raises(Cancelled):
        s.run()
    monkeypatch.setattr(d, "trash", real)
    for p in [p for p in d.items if p.startswith("Work")]:  # the folder is deleted on the iPhone
        del d.items[p]
    for _ in range(3):
        s.run()
    assert (root / "Work/report.txt").read_bytes() == b"v2 only on this PC"
    assert "Work" not in trashed and "Work/report.txt" not in trashed
    assert "Work/report.txt" in d.items


def test_stop_after_the_old_version_went_still_names_the_new_one(env):  # noqa: F811
    s, _d, root, _trashed = env
    api = su.FakeApi()
    remote = su.adapter(api)
    log = []

    def trash(ident, _etag):
        log.append("trash")
        s.cancel_flag.set()
        return {"items": [{"status": "OK"}]}

    named = api._update_contentws
    api.move_items_to_trash = trash
    api._update_contentws = lambda *a, **k: (log.append("named"), named(*a, **k))[1]
    f = write(root, "doc.txt", b"v2")
    s.remote = remote
    remote.should_stop = s._stopped
    st = f.stat()
    try:
        s._uploads(["doc.txt"], {"": DriveItem("", "FOLDER::root", "root", "z", None, True),
                                 "doc.txt": DriveItem("doc.txt", "FILE::1", "1", "z", "e1", False, 2)},
                   {}, {"doc.txt": de.Local(False, st.st_size, st.st_mtime)}, de.DriveResult())
    except Cancelled:
        pass  # Stop may still end the pass, but only after the new version has its name
    assert log == ["trash", "named"]


@pytest.mark.parametrize("folder", [False, True])
def test_unfinished_move_out_of_a_deselected_folder_is_no_deletion(env, folder):  # noqa: F811
    s, d, root, trashed = env
    d.put("Old/keep.txt", b"k")
    d.put("New/k.txt", b"k2")
    src = "Old/Sub" if folder else "Old/x.txt"
    if folder:
        d.put("Old/Sub/a.txt", b"aaa")
        d.put("Old/Sub/b.txt", b"bbbb")
    else:
        d.put("Old/x.txt", b"xxx")
    s.run()
    s.run()
    real = d.walk

    def walk(on_progress=None, folders=None, want=None):  # like iCloud: unselected folders aren't read
        out = real(on_progress, folders, want)
        if folders is None and want is not None:
            out = {p: r for p, r in out.items() if "/" not in p
                   or all(want("/".join(p.split("/")[:i])) for i in range(1, p.count("/") + 1))}
        return out

    d.walk = walk
    os.rename(root / src, root / src.replace("Old", "New"))

    def lost(*_a):
        raise requests.exceptions.ConnectionError("dropped")

    d.move = lost
    s.run()
    s.folders = ["New"]
    s.state.drop_many([p for p, b in s.state.all().items() if not de.in_scope(p, b.is_dir, ["New"])])
    for _ in range(3):
        s.run()
    wanted = {"New/Sub/a.txt", "New/Sub/b.txt"} if folder else {"New/x.txt"}
    assert wanted <= set(pc_files(root))
    assert trashed == []


def test_a_personal_file_with_a_copy_in_a_read_only_share_can_be_deleted(shared_env):  # noqa: F811
    s, d, root, _told = shared_env
    d.put("Team/k.txt", b"k")
    d.put("x.pdf", b"personal")
    s.run()
    s.run()
    shutil.copy2(root / "x.pdf", root / "Team/x.pdf")
    s.run()
    again = de.DriveSyncer(s.state, d, root, delete_threshold=50)  # also after a restart
    os.unlink(root / "x.pdf")
    for _ in range(3):
        again.run()
    assert not (root / "x.pdf").exists() and "x.pdf" not in d.items
    assert (root / "Team/x.pdf").exists()


@pytest.mark.parametrize("why", ["edited", "locked", "nohash", "twins"])
def test_a_shared_original_stays_until_the_moved_file_is_in_icloud(shared_env, monkeypatch, why):  # noqa: F811
    s, d, root, _told = shared_env
    s.shared_changes = True
    d.put("Team/m.txt", b"team data")
    d.put("Team/m2.txt", b"team dat2")
    d.put("Mine/k.txt", b"k")
    s.run()
    s.run()
    os.rename(root / "Team/m.txt", root / "Mine/m.txt")
    if why == "edited":
        write(root, "Mine/m.txt", b"team data, edited")
    elif why == "twins":
        os.rename(root / "Team/m2.txt", root / "Mine/m2.txt")
    elif why == "nohash":
        s.state._db.execute("UPDATE drive_files SET hash=NULL")
    else:
        real = de.file_hash

        def in_use(p):
            if str(p).endswith("m.txt"):
                raise PermissionError("in use")
            return real(p)

        monkeypatch.setattr(de, "file_hash", in_use)
    upload = d.upload

    def refuse(*_a, **_k):
        raise RuntimeError("quota exceeded")

    monkeypatch.setattr(d, "upload", refuse)
    s.run()
    assert d.trashed == []
    monkeypatch.setattr(d, "upload", upload)
    for _ in range(3):
        s.run()
    assert "Mine/m.txt" in d.items and "Team/m.txt" not in d.items  # the move then completes


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("quick", [False, True])
def test_other_letter_case_for_the_top_of_a_share_makes_no_private_copy(shared_env, on, quick):  # noqa: F811
    s, d, root, _told = shared_env
    s.shared_changes = on
    d.put("Team/a.txt", b"a")
    d.put("Team/Plans/b.txt", b"bb")
    s.run()
    s.run()
    os.rename(root / "Team", root / "TEAM")
    if quick:
        s.run(changed={"TEAM"})
    for _ in range(3):
        s.run()
    assert sorted(p for p in d.items if p.lower().startswith("team")) == [
        "Team", "Team/Plans", "Team/Plans/b.txt", "Team/a.txt"]
    assert d.uploads == [] and d.trashed == []


def test_other_letter_case_inside_a_read_only_share_still_gets_updates(shared_env):  # noqa: F811
    s, d, root, _told = shared_env
    d.put("Team/Plans/a.txt", b"a")
    s.run()
    s.run()
    os.rename(root / "Team/Plans", root / "Team/plans")
    s.run()
    d.put("Team/Plans/a.txt", b"owner update")
    d.put("Team/Plans/new.txt", b"n")
    for _ in range(3):
        s.run()
    assert (root / "Team/Plans/a.txt").read_bytes() == b"owner update"
    assert (root / "Team/Plans/new.txt").read_bytes() == b"n"
    assert d.uploads == []


def test_quick_pass_sees_an_edit_in_a_chosen_folder_with_other_letter_case(env):  # noqa: F811
    s, d, root, _trashed = env
    d.put("Docs/a.txt", b"a")
    s.folders = ["Docs"]
    s.run()
    s.run()
    os.rename(root / "Docs", root / "DOCS")
    write(root, "Docs/a.txt", b"edited")
    assert s.run(changed={"DOCS/a.txt"}).up_files == ["Docs/a.txt"]


class _FailingWeb(FakeWeb):
    fail = None
    times = 99

    def post(self, url, params=None, json=None, **kw):
        if self.fail and url.endswith(self.fail) and self.times > 0:
            self.times -= 1
            self.calls.append((url, json))
            return Resp(None, 412)
        return super().post(url, params=params, json=json, **kw)


def _replace_shared(tmp_path, web):
    remote = adapter(web)
    f = tmp_path / "plan.docx"
    f.write_bytes(b"new")
    parent = DriveItem("Team", "SHARED_FOLDER::com.apple.CloudDocs::alias", "alias", "com.apple.CloudDocs", "2",
                       True, share_id=SHARE, owner="_owner")
    old = DriveItem("Team/plan.docx", "FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::f1", "f1",
                    "com.apple.CloudDocs", "4", False, 3, share_id=SHARE, owner="_owner")
    return remote.upload(parent, f, before_register=lambda: remote.trash(old))


def test_a_refused_shared_replacement_takes_its_temporary_file_back(tmp_path):
    web = _FailingWeb()
    web.fail, web.times = "/deleteItems", 1  # someone changed the file meanwhile
    with pytest.raises(Exception):
        _replace_shared(tmp_path, web)
    gone = [j["items"][0]["drivewsid"] for u, j in web.calls if u.endswith("/deleteItems")]
    assert len(gone) == 2 and gone[0].endswith("::f1") and not gone[1].endswith("::f1")
    assert not any(u.endswith("/renameItems") for u, _j in web.calls)


def test_a_refused_shared_rename_is_tried_again_and_never_deletes_the_new_file(tmp_path):
    web = _FailingWeb()
    web.fail, web.times = "/renameItems", 1
    _replace_shared(tmp_path, web)
    assert sum(u.endswith("/renameItems") for u, _j in web.calls) == 2
    assert sum(u.endswith("/deleteItems") for u, _j in web.calls) == 1


def partial_walk(d, folder, on):
    real = d.walk
    d.incomplete = set()

    def walk(*a, **k):
        out = real(*a, **k)
        if on[0] and folder in out:
            d.incomplete.add(folder)
            out = {p: r for p, r in out.items() if not p.startswith(folder + "/")}
        return out

    d.walk = walk


def two(shared_env, on=False):  # noqa: F811
    s, d, root, told = shared_env
    s.shared_changes = on
    d.put("Team/k.txt", b"k")
    d.put("Team/Sub/s.txt", b"ss")
    d.put("Mine/x.pdf", b"personal")
    d.put("Mine/k2.txt", b"k22")
    s.run()
    s.run()
    return s, d, root


def test_second_review_A_move_into_readonly_share_source_listed_partly(shared_env):  # noqa: F811
    s, d, root = two(shared_env)
    on = [True]
    partial_walk(d, "Mine", on)
    os.rename(root / "Mine/x.pdf", root / "Team/x.pdf")
    s.run()
    on[0] = False
    for _ in range(3):
        s.run()
    assert "Mine/x.pdf" in d.items


def test_second_review_B_replace_kept_copy_by_moving_again(shared_env):  # noqa: F811
    s, d, root = two(shared_env)
    write(root, "Team/x.pdf", b"old draft")   # stays on PC only
    s.run()
    os.replace(root / "Mine/x.pdf", root / "Team/x.pdf")
    for _ in range(3):
        s.run()
    assert "Mine/x.pdf" in d.items


def test_second_review_C_quick_pass_sees_share_side_first(shared_env):  # noqa: F811
    s, d, root = two(shared_env)
    os.rename(root / "Mine/x.pdf", root / "Team/x.pdf")
    s.run(changed={"Team/x.pdf"})
    s.run(changed={"Mine/x.pdf"})
    for _ in range(3):
        s.run()
    assert "Mine/x.pdf" in d.items


def test_second_review_D_moved_out_just_edited(shared_env):  # noqa: F811
    s, d, root = two(shared_env, True)
    os.rename(root / "Team/k.txt", root / "Mine/k.txt")
    write(root, "Mine/k.txt", b"edited just now", age=0)

    def refuse(*a, **k):
        raise RuntimeError("quota exceeded")

    d.upload = refuse
    s.run()
    assert d.trashed == []


def test_second_review_E_moved_out_into_partly_listed_folder(shared_env):  # noqa: F811
    s, d, root = two(shared_env, True)
    on = [True]
    partial_walk(d, "Mine", on)
    os.rename(root / "Team/k.txt", root / "Mine/k.txt")
    s.run()
    assert d.trashed == []


def test_second_review_F_restored_drive_backup(env, tmp_path):  # noqa: F811
    s, d, root, _ = env
    d.put("a.txt", b"v1")
    d.put("b.txt", b"b")
    s.run()
    s.run()
    shutil.copytree(root, tmp_path / "bk")
    d.put("a.txt", b"v2 newer")
    d.put("new.txt", b"after the backup")
    s.run()
    s.run()
    root.rename(tmp_path / "gone")
    (tmp_path / "bk").rename(root)
    s.run()
    assert "new.txt" in d.items and d.items["a.txt"]["data"] == b"v2 newer"


def test_second_review_L_personal_moved_into_partly_listed_readonly_share(shared_env):  # noqa: F811
    s, d, root = two(shared_env)
    on = [True]
    partial_walk(d, "Team/Sub", on)
    os.rename(root / "Mine/x.pdf", root / "Team/Sub/x.pdf")
    for _ in range(3):
        s.run()
    assert "Mine/x.pdf" in d.items


def _live_share(web, delete_reply):
    """A share whose listing follows what was sent; returns it."""
    listing, post, count = web.folders[PLANS.drivewsid], web.session.post, [0]

    def answer(url, **kw):
        if url.endswith("/deleteItems"):
            it, = kw["json"]["items"]
            if it["drivewsid"].endswith("::f2") and (reply := delete_reply()) is not None:
                return reply
            listing[:] = [f for f in listing if f["drivewsid"] != it["drivewsid"]]
            return Resp({"items": [{"status": "OK", "etag": "e2"}]})
        if url.endswith("/renameItems"):
            it, = kw["json"]["items"]
            for f in listing:
                if f["drivewsid"] == it["drivewsid"]:
                    f.update(name=it["name"], extension=it.get("extension", ""), etag=f["etag"] + "r")
            return Resp({"items": [{"status": "OK", "etag": "new1r"}]})
        r = post(url, **kw)
        if "/update/shared/" in url:
            count[0] += 1
            doc = r.json()["results"][0]["document"]
            doc["document_id"] = ident = f"NEW{count[0]}"
            listing.append({"drivewsid": f"FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::{ident}", "docwsid": ident,
                            "type": "FILE", "size": 13, **{k: v for k, v in doc.items() if k != "document_id"}})
        return r

    web.session.post = answer
    return listing


def _temps(listing):
    return [f["name"] for f in listing if f["name"].startswith(".skyfold-upload-")]


@pytest.mark.parametrize("refusal", [lambda: Resp({"items": [{"status": "NOT_ALLOWED"}]}), lambda: Resp(None, 503)])
def test_temporary_files_never_pile_up_in_a_share(tmp_path, monkeypatch, refusal):
    s, web = _synced_share(tmp_path, monkeypatch)
    s.run()
    listing = _live_share(web, refusal)
    write(s.root, "Team/Plans/deep.pdf", b"my local edit")
    for _ in range(4):
        try:
            s.run()
        except Exception:  # noqa: BLE001, S110 - how the pass ends doesn't matter here
            pass
    assert len(_temps(listing)) <= 1  # the last attempt's own, removed at the next full read


def test_a_temporary_file_of_a_killed_replacement_is_removed_later(tmp_path, monkeypatch):
    s, web = _synced_share(tmp_path, monkeypatch)
    s.run()

    class Killed(BaseException):
        pass

    def die():
        raise Killed()

    listing = _live_share(web, die)
    write(s.root, "Team/Plans/deep.pdf", b"my local edit")
    with pytest.raises(Killed):
        s.run()
    assert len(_temps(listing)) == 1
    again = de.DriveSyncer(s.state, s.remote, s.root, 50)
    again.shared_changes = True
    web.session.post = web.post
    _live_share(web, lambda: None)
    for _ in range(3):
        again.run()
    assert _temps(listing) == [] and not s.state.meta_items(de.UPLOAD_TEMP)
