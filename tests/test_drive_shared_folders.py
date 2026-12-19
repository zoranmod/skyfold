"""1.5.1: folders another Apple ID shared with you (issue #3).

Their items live in the owner's part of iCloud. They are listed with the share (shareID), downloaded
and sent through the owner, and changed with the share; one folder iCloud refuses no longer stops
the whole Drive. Changes on this PC are only sent there when Settings allow it. No network: the web
session is faked and every request it gets is recorded."""

from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest

from skyfold import drive_engine as de
from skyfold.drive_remote import DriveItem, ICloudDrive, _share_fields, _shared_name
from tests.test_drive import FakeDrive, env, write  # noqa: F401  (fixture)

SHARE = {"shareName": "S", "recordName": "SHARE-REC",
         "zoneID": {"zoneName": "com.apple.CloudDocs", "ownerRecordName": "_owner", "zoneType": "REGULAR_CUSTOM_ZONE"}}


class Resp:
    def __init__(self, data=None, status=200):
        self._data = data
        self.status_code = status

    def json(self):
        return self._data


class Refused(Exception):
    """What pyicloud raises for an HTTP error (it carries the status as .code)."""

    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.code = status


class FakeWeb:
    """pyicloud's DriveService parts drive_remote uses; answers by URL and records every request."""

    service_root = "https://drivews"
    _document_root = "https://docws"
    params = {"dsid": "1"}

    def __init__(self, folders=None, refuse=()):
        self.folders = folders or {}  # drivewsid -> list of child item dicts
        self.refuse = set(refuse)
        self.calls: list[tuple[str, object]] = []
        self.session = NS(post=self.post, get=self.get)

    def _raise_if_error(self, resp):
        if getattr(resp, "status_code", 200) >= 400:
            raise Refused(resp.status_code)

    def get(self, url, params=None, timeout=None, stream=False, **kw):
        self.calls.append(("GET " + url, params))
        if "/download/by_id" in url:
            return Resp({"data_token": {"url": "https://content/file"}})
        return Resp(None)

    def post(self, url, params=None, json=None, data=None, headers=None, timeout=None, **kw):
        self.calls.append((url, json))
        if url.endswith("/retrieveItemDetailsInFolders"):
            asked = [e["drivewsid"] for e in json]
            if self.refuse & set(asked):
                return Resp(None, 400)
            return Resp([{"drivewsid": i, "status": "OK", "items": self.folders.get(i, [])} for i in asked])
        if "/upload/web" in url:
            return Resp([{"document_id": "NEWDOC", "url": "https://content/upload"}])
        if url == "https://content/upload":
            got = 0
            while chunk := data.read(1 << 16):
                got += len(chunk)
            self.file_bytes = got
            return Resp({"singleFile": {"fileChecksum": "c", "wrappingKey": "w", "referenceChecksum": "r"}})
        if "/update/shared/" in url:
            name = json["path"]["path"]
            stem, _, ext = name.rpartition(".")
            return Resp({"results": [{"status": {"status_code": 0}, "document": {
                "document_id": "NEWDOC", "etag": "new1", "name": stem or name, "extension": ext if stem else ""}}]})
        if url.endswith(("/renameItems", "/deleteItems", "/createFolders")):
            key = "folders" if url.endswith("/createFolders") else "items"
            return Resp({key: [{"status": "OK", "etag": "e2"}]})
        raise AssertionError(f"unexpected request {url}")


def adapter(web):
    a = ICloudDrive(NS())
    a._drive = web
    return a


def root_listing():
    return {"FOLDER::com.apple.CloudDocs::root": [
        {"drivewsid": "FOLDER::com.apple.CloudDocs::mine", "docwsid": "mine", "name": "Mine", "type": "FOLDER",
         "etag": "1"},
        {"drivewsid": "SHARED_FOLDER::com.apple.CloudDocs::alias", "docwsid": "alias", "name": "Team",
         "type": "FOLDER", "etag": "2", "share": "TO_ME", "shareID": SHARE},
    ], "SHARED_FOLDER::com.apple.CloudDocs::alias": [
        {"drivewsid": "FOLDER_IN_SHARED_FOLDER::com.apple.CloudDocs::sub", "docwsid": "sub", "name": "Plans",
         "type": "FOLDER", "etag": "3"},
        {"drivewsid": "FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::f1", "docwsid": "f1", "name": "notes",
         "extension": "txt", "type": "FILE", "etag": "4", "size": 5},
    ], "FOLDER_IN_SHARED_FOLDER::com.apple.CloudDocs::sub": [
        {"drivewsid": "FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::f2", "docwsid": "f2", "name": "deep",
         "extension": "pdf", "type": "FILE", "etag": "5", "size": 9},
    ]}


# --- reading -----------------------------------------------------------------------------
def test_folders_inside_a_share_are_asked_for_with_the_share():
    web = FakeWeb(root_listing())
    tree = adapter(web).walk()
    assert tree["Team/Plans/deep.pdf"].shared and tree["Team/Plans/deep.pdf"].owner == "_owner"
    assert tree["Team"].share_id == SHARE and tree["Team/Plans"].share_id == SHARE  # inherited
    asked = [e for url, body in web.calls if url.endswith("/retrieveItemDetailsInFolders") for e in body]
    by_id = {e["drivewsid"]: e for e in asked}
    assert by_id["FOLDER_IN_SHARED_FOLDER::com.apple.CloudDocs::sub"]["shareID"] == SHARE
    assert "shareID" not in by_id["SHARED_FOLDER::com.apple.CloudDocs::alias"]  # in your own Drive
    assert "shareID" not in by_id["FOLDER::com.apple.CloudDocs::mine"]


def test_one_refused_folder_does_not_stop_the_drive():
    web = FakeWeb(root_listing(), refuse={"FOLDER_IN_SHARED_FOLDER::com.apple.CloudDocs::sub"})
    a = adapter(web)
    tree = a.walk()
    assert "Team/notes.txt" in tree and "Mine" in tree  # the rest is listed
    assert a.unread == {"Team/Plans"} and "Team/Plans" in a.incomplete  # left alone, never "empty"


def test_a_refused_drive_root_still_stops_the_pass():
    web = FakeWeb(root_listing(), refuse={"FOLDER::com.apple.CloudDocs::root"})
    with pytest.raises(Exception):
        adapter(web).walk()


def test_a_shared_file_is_downloaded_through_its_owner(tmp_path):
    web = FakeWeb()
    item = DriveItem("Team/notes.txt", "FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::f1", "f1",
                     "com.apple.CloudDocs", "4", False, 0, share_id=SHARE, owner="_owner")
    a = adapter(web)
    a._download_once(item, tmp_path / "x", lambda n: None)  # (size 0: nothing asked)
    item.size = 5
    web.get = lambda url, params=None, **kw: (web.calls.append(("GET " + url, params)),
                                               Resp({"data_token": {"url": "u"}}) if "by_id" in url
                                               else NS(status_code=200, iter_content=lambda n: [b"hello"]))[1]
    web.session = NS(post=web.post, get=web.get)
    a._download_once(item, tmp_path / "x", lambda n: None)
    assert any(u == "GET https://docws/ws/com.apple.CloudDocs/download/by_id/_owner" for u, _ in web.calls)


def test_share_fields_for_own_items_are_empty():
    assert _share_fields({"drivewsid": "FILE::z::a"}, None) == {}


# --- writing (only with the setting on) ------------------------------------------------------
TEAM = DriveItem("Team", "SHARED_FOLDER::com.apple.CloudDocs::alias", "alias", "com.apple.CloudDocs", "2", True,
                 share_id=SHARE, owner="_owner")
PLANS = DriveItem("Team/Plans", "FOLDER_IN_SHARED_FOLDER::com.apple.CloudDocs::sub", "sub", "com.apple.CloudDocs",
                  "3", True, share_id=SHARE, owner="_owner")


@pytest.mark.parametrize("parent,start", [(TEAM, "SHARE-REC"), (PLANS, "sub")])
def test_a_new_file_goes_to_the_owners_share(tmp_path, parent, start):
    f = tmp_path / "plan.pdf"
    f.write_bytes(b"12345")
    web = FakeWeb()
    size, _digest, etag = adapter(web).upload(parent, f)
    urls = [u for u, _ in web.calls]
    assert "https://docws/ws/com.apple.CloudDocs/upload/web/_owner/SHARE-REC" in urls
    commit = next(b for u, b in web.calls if u == "https://docws/ws/com.apple.CloudDocs/update/shared/_owner")
    assert commit["path"] == {"starting_document_id": start, "path": "plan.pdf"}
    assert (size, etag) == (5, "new1")
    assert not any(u.endswith(("/deleteItems", "/renameItems")) for u in urls)


def test_a_replacement_is_named_only_after_the_old_version_goes(tmp_path):
    f = tmp_path / "plan.pdf"
    f.write_bytes(b"12345")
    web = FakeWeb()
    order = []

    def before_register():
        order.append([u for u, _ in web.calls][-1])  # what was done when the old one goes

    adapter(web).upload(PLANS, f, before_register=before_register)
    commit = next(b for u, b in web.calls if "/update/shared/" in u)
    assert commit["path"]["path"].startswith(".skyfold-upload-") and commit["path"]["path"].endswith(".pdf")
    assert order == ["https://docws/ws/com.apple.CloudDocs/update/shared/_owner"]  # new one safely there
    rename = next(b for u, b in web.calls if u.endswith("/renameItems"))["items"][0]
    assert (rename["name"], rename["extension"], rename["shareID"]) == ("plan", "pdf", SHARE)


def test_deleting_a_shared_folder_empties_it_first(tmp_path, monkeypatch):
    import shutil

    sync, web = _synced_share(tmp_path, monkeypatch)
    sync.run()
    shutil.rmtree(sync.root / "Team/Plans")
    assert sync.run().deleted_cloud == 1
    deleted = [b["items"][0]["drivewsid"] for u, b in web.calls if u.endswith("/deleteItems")]
    assert deleted == ["FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::f2",
                       "FOLDER_IN_SHARED_FOLDER::com.apple.CloudDocs::sub"]
    assert all(b["items"][0]["shareID"] == SHARE for u, b in web.calls if u.endswith("/deleteItems"))
    assert not any(u.endswith("/moveItemsToTrash") for u, _ in web.calls)


def test_the_top_of_a_share_is_never_deleted_or_renamed():
    for act in (lambda a: a.trash(TEAM), lambda a: a.rename(TEAM, "Other")):
        with pytest.raises(Exception):
            act(adapter(FakeWeb()))


def test_items_are_not_moved_in_or_out_of_a_share():
    with pytest.raises(Exception):
        adapter(FakeWeb()).move(PLANS, TEAM)


def test_a_new_folder_in_a_share_carries_the_share():
    web = FakeWeb()
    adapter(web).mkdir(PLANS, "New")
    body = next(b for u, b in web.calls if u.endswith("/createFolders"))
    assert body["shareID"] == SHARE and body["destinationDrivewsId"] == PLANS.drivewsid


def test_shared_names_split_like_icloud_wants():
    f = DriveItem("a", "FILE_IN_SHARED_FOLDER::z::1", "1", "z", "e", False)
    assert _shared_name(f, "a.b.txt") == {"name": "a.b", "extension": "txt"}
    assert _shared_name(f, ".hidden") == {"name": ".hidden", "extension": ""}
    assert _shared_name(PLANS, "x.y") == {"name": "x.y"}


def test_share_info_survives_the_saved_cache(tmp_path):
    s = de.DriveSyncer(de.DriveState(tmp_path / "d.db"), FakeDrive(), tmp_path / "Drive", 3,
                       cache_file=tmp_path / "cache.json")
    s.cache = {"Team/Plans": PLANS}
    s._save_cache()
    again = de.DriveSyncer(de.DriveState(tmp_path / "d.db"), FakeDrive(), tmp_path / "Drive", 3,
                           cache_file=tmp_path / "cache.json")
    assert again.cache["Team/Plans"].share_id == SHARE and again.cache["Team/Plans"].shared
    assert json.loads((tmp_path / "cache.json").read_text())["items"][0]["owner"] == "_owner"


# --- the sync itself ---------------------------------------------------------------------------
class SharedFake(FakeDrive):
    """Everything under "Team" is a folder someone else shared."""

    def _item(self, p):
        it = super()._item(p)
        if p == "Team" or p.startswith("Team/"):
            kind = "SHARED_FOLDER" if p == "Team" else ("FOLDER_IN_SHARED_FOLDER" if it.is_dir
                                                        else "FILE_IN_SHARED_FOLDER")
            it.drivewsid = f"{kind}::z::{it.drivewsid}"
            it.share_id, it.owner = SHARE, "_owner"
        return it


@pytest.fixture()
def shared_env(tmp_path, monkeypatch):
    monkeypatch.setattr(de.DriveSyncer, "_trash_local", lambda self, p: p.unlink() if p.is_file() else None)
    drive = SharedFake()
    root = tmp_path / "Drive"
    s = de.DriveSyncer(de.DriveState(tmp_path / "d.db"), drive, root, delete_threshold=50)
    told = []
    s.cb = NS(activity=lambda kind, text, *a, **k: told.append((kind, str(text))), status=lambda *a: None,
              progress=lambda *a, **k: None)
    return s, drive, root, told


def test_pc_changes_in_a_share_stay_on_the_pc_when_off(shared_env):
    s, d, root, told = shared_env
    d.put("Team/a.txt", b"one")
    d.put("Mine/b.txt", b"two")
    s.run()
    write(root, "Team/new.txt", b"mine")
    write(root, "Mine/new.txt", b"mine")
    (root / "Team/a.txt").unlink()
    s.run()
    assert d.uploads == ["Mine/new.txt"] and d.trashed == []  # nothing sent into the share
    assert any("Team/" in text and kind == "info" for kind, text in told)
    s.run()
    assert (root / "Team/a.txt").read_bytes() == b"one"  # deleted here: back from iCloud, not deleted there


def test_pc_changes_in_a_share_are_sent_when_on(shared_env):
    s, d, root, _ = shared_env
    s.shared_changes = True
    d.put("Team/a.txt", b"one")
    s.run()
    write(root, "Team/new.txt", b"mine")
    (root / "Team/a.txt").unlink()
    s.run()
    assert d.uploads == ["Team/new.txt"] and d.trashed == ["Team/a.txt"]


def test_a_move_out_of_a_share_is_sent_as_add_and_delete(shared_env):
    s, d, root, _ = shared_env
    s.shared_changes = True
    d.put("Team/a.txt", b"one")
    d.put("Mine/keep.txt", b"k")
    s.run()
    (root / "Team/a.txt").rename(root / "Mine/a.txt")
    s.run()
    assert d.renamed == [] and "Mine/a.txt" in d.uploads and "Team/a.txt" in d.trashed


def test_refusing_a_nonempty_share_root_does_not_empty_it_first():
    web = FakeWeb(root_listing())
    with pytest.raises(RuntimeError):
        adapter(web).trash(TEAM)
    assert not any(url.endswith("/deleteItems") for url, _ in web.calls)


@pytest.mark.parametrize("action", ["remove", "rename"])
def test_missing_share_root_restores_the_tree_even_with_writing_on(shared_env, action):
    import shutil

    s, d, root, _ = shared_env
    s.shared_changes = True
    d.put("Team/a.txt", b"one")
    d.put("Team/sub/b.txt", b"two")
    s.run()
    if action == "remove":
        shutil.rmtree(root / "Team")
    else:
        (root / "Team").rename(root / "Old")
    s.run()
    assert not d.trashed and not d.renamed
    assert (root / "Team/sub/b.txt").read_bytes() == b"two"
    assert (root / "Team/a.txt").read_bytes() == b"one"


def _synced_share(tmp_path, monkeypatch):
    web = FakeWeb(root_listing())
    cloud = adapter(web)

    def download(item, path, on_bytes):
        path.write_bytes(b"x" * item.size)
        on_bytes(item.size)

    monkeypatch.setattr(cloud, "download", download)
    sync = de.DriveSyncer(de.DriveState(tmp_path / "state.db"), cloud, tmp_path / "Drive", 50)
    sync.shared_changes = True
    return sync, web


@pytest.mark.parametrize("interrupt", ["stop", "quit", "retire", "cleanup-refused"])
def test_cancelled_replacement_removes_only_its_own_shared_temp(tmp_path, monkeypatch, interrupt):
    sync, web = _synced_share(tmp_path, monkeypatch)
    sync.run()
    parent = sync.state
    sync.state = parent.for_sync()
    path = write(sync.root, "Team/Plans/deep.pdf", b"my local edit")
    listing = web.folders[PLANS.drivewsid]
    original = list(listing)
    post = web.session.post
    removed = []

    def interrupt_after_register(url, **kw):
        reply = post(url, **kw)
        if "/update/shared/" in url:
            doc = reply.json()["results"][0]["document"]
            listing.append({"drivewsid": "FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::NEWDOC",
                            "docwsid": "NEWDOC", "type": "FILE", "size": 13, **doc})
            if interrupt == "retire":
                parent.retire_views()
            elif interrupt == "quit":
                sync.closing.set()
            else:
                sync.cancel_flag.set()
        elif url.endswith("/deleteItems"):
            item, = kw["json"]["items"]
            removed.append(item)
            if interrupt == "cleanup-refused":
                return Resp({"items": [{"status": "NOT_ALLOWED"}]})
            listing[:] = [f for f in listing if f["drivewsid"] != item["drivewsid"]]
        return reply

    web.session.post = interrupt_after_register
    with pytest.raises(de.Cancelled):
        sync.run()
    item, = removed
    assert item["drivewsid"] == "FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::NEWDOC"
    assert item["etag"] == "new1" and item["shareID"] == SHARE
    assert not any(url.endswith("/renameItems") for url, _ in web.calls)
    if interrupt == "cleanup-refused":
        assert listing[:-1] == original and listing[-1]["name"].startswith(".skyfold-upload-")
    else:
        assert listing == original
    # The edited original stays local. A failed cleanup must never create a second PC file.
    again = de.DriveSyncer(parent.for_sync(), sync.remote, sync.root, 50)
    assert not again.run().downloaded
    assert list(path.parent.iterdir()) == [path] and path.read_bytes() == b"my local edit"


def test_upload_temps_are_ignored_in_both_directions(env):
    sync, cloud, root, trashed = env
    local = write(root, ".skyfold-upload-012345678abc.pdf", b"local")
    cloud.put(".skyfold-upload-123456789abc.pdf", b"remote")
    for changed in (None, {local.name}):
        result = sync.run(changed=changed)
        assert not result.uploaded and not result.downloaded
    assert not sync.state.all() and not trashed and not cloud.trashed
    assert local.read_bytes() == b"local"
    assert not (root / ".skyfold-upload-123456789abc.pdf").exists()


def test_shared_folder_deletion_never_expands_to_new_cloud_files(tmp_path, monkeypatch):
    import shutil

    sync, web = _synced_share(tmp_path, monkeypatch)
    sync.run()
    shutil.rmtree(sync.root / "Team/Plans")
    original = sync.scan_local

    def after_listing():
        web.folders[PLANS.drivewsid].append({
            "drivewsid": "FILE_IN_SHARED_FOLDER::com.apple.CloudDocs::later",
            "docwsid": "later", "name": "collaborator", "type": "FILE", "size": 4, "etag": "6",
        })
        return original()

    monkeypatch.setattr(sync, "scan_local", after_listing)
    sync.run()
    assert all(not body["items"][0]["drivewsid"].endswith("::later")
               for url, body in web.calls if url.endswith("/deleteItems"))


def test_delete_shared_tree_from_the_leaves_and_stop_between_requests(tmp_path, monkeypatch):
    import shutil

    sync, web = _synced_share(tmp_path, monkeypatch)
    child = web.folders[PLANS.drivewsid].pop()
    sub = "FOLDER_IN_SHARED_FOLDER::com.apple.CloudDocs::nested"
    web.folders[PLANS.drivewsid].append({"drivewsid": sub, "name": "Nested", "type": "FOLDER", "etag": "6"})
    web.folders[sub] = [child]
    sync.run()
    shutil.rmtree(sync.root / "Team/Plans")
    post = web.session.post

    def stop_after_first(url, **kwargs):
        reply = post(url, **kwargs)
        if url.endswith("/deleteItems"):
            sync.cancel_flag.set()
        return reply

    web.session.post = stop_after_first
    with pytest.raises(de.Cancelled):
        sync.run()
    deleted = [b["items"][0]["drivewsid"] for u, b in web.calls if u.endswith("/deleteItems")]
    assert deleted == [child["drivewsid"]]
    assert "Team/Plans" in sync.state.all()


def test_turning_shared_changes_off_stops_an_interrupted_rename(shared_env, monkeypatch):
    s, d, root, _ = shared_env
    s.shared_changes = True
    d.put("Team/a.txt", b"one")
    s.run()
    (root / "Team/a.txt").rename(root / "Team/b.txt")
    with monkeypatch.context() as m:
        m.setattr(d, "rename", lambda *a: (_ for _ in ()).throw(de.RemoteUnavailable("offline")))
        with pytest.raises(de.RemoteUnavailable):
            s.run()
    assert s.state.get_meta(de.PENDING_MOVE)
    s.shared_changes = False
    s.run()
    s.run()
    assert "Team/a.txt" in d.items and not d.renamed and not d.trashed and not d.uploads
    assert (root / "Team/b.txt").read_bytes() == b"one"


@pytest.mark.parametrize("reply", [
    {"items": [{"status": "NOT_ALLOWED"}]}, {"items": [{"status": "REJECTED"}]}, {"items": []},
])
def test_a_refused_shared_deletion_is_not_counted_as_done(reply):
    web = FakeWeb()
    web.session.post = lambda *a, **k: Resp(reply)
    with pytest.raises(RuntimeError):
        adapter(web).trash(PLANS)


@pytest.mark.parametrize("document", [
    {}, {"document_id": "foreign-name", "name": "different", "etag": "1"},
    {"document_id": "unversioned"},
])
def test_unusable_temporary_document_never_costs_the_shared_original(tmp_path, document):
    f = tmp_path / "notes.txt"
    f.write_bytes(b"edited")
    web = FakeWeb()
    post = web.session.post

    def incomplete_upload(url, **kw):
        if "/update/shared/" in url:
            return Resp({"results": [{"document": document}]})
        return post(url, **kw)

    web.session.post = incomplete_upload
    deleted = []
    with pytest.raises(RuntimeError):
        adapter(web).upload(PLANS, f, before_register=lambda: deleted.append(f.name))
    assert not deleted


@pytest.mark.parametrize("source,dest", [("Team", "Mine"), ("Mine", "Team")])
@pytest.mark.parametrize("folder", [False, True])
def test_failed_copy_never_deletes_the_source_of_a_move(shared_env, monkeypatch, source, dest, folder):
    s, d, root, _ = shared_env
    s.shared_changes = True
    part = "Plans/a.txt" if folder else "a.txt"
    old, new = f"{source}/{part}", f"{dest}/{part}"
    d.put(old, b"one")
    d.put(f"{dest}/keep.txt", b"k")
    s.run()
    moved = "Plans" if folder else part
    (root / source / moved).rename(root / dest / moved)

    def denied(*args):
        raise PermissionError("view only")

    with monkeypatch.context() as m:
        m.setattr(d, "upload", denied)
        assert s.run().errors == 1
        assert not d.trashed and d.items[old]["data"] == b"one"
        assert (root / new).read_bytes() == b"one"
    s.run()
    assert d.items[new]["data"] == b"one" and old not in d.items


def test_move_to_read_only_share_keeps_the_personal_cloud_file(shared_env):
    s, d, root, _ = shared_env
    d.put("Mine/a.txt", b"one")
    d.put("Team/keep.txt", b"k")
    s.run()
    (root / "Mine/a.txt").rename(root / "Team/a.txt")
    s.run()
    s.run()
    assert not d.trashed and not d.uploads and not d.renamed
    assert d.items["Mine/a.txt"]["data"] == b"one"
    assert (root / "Team/a.txt").read_bytes() == b"one"


def test_stop_during_a_move_leaves_the_shared_source_for_a_retry(shared_env, monkeypatch):
    s, d, root, _ = shared_env
    s.shared_changes = True
    d.put("Team/a.txt", b"one")
    d.put("Mine/keep.txt", b"k")
    s.run()
    (root / "Team/a.txt").rename(root / "Mine/a.txt")

    def cancel(*args):
        raise de.Cancelled()

    with monkeypatch.context() as m, pytest.raises(de.Cancelled):
        m.setattr(d, "upload", cancel)
        s.run()
    assert not d.trashed and "Team/a.txt" in d.items
    s.run()
    assert d.trashed == ["Team/a.txt"] and d.items["Mine/a.txt"]["data"] == b"one"


def test_refused_move_does_not_dodge_confirmation_for_the_remaining_deletion(shared_env, monkeypatch):
    s, d, root, _ = shared_env
    s.delete_threshold = 1
    s.shared_changes = True
    d.put("Team/a.txt", b"one")
    d.put("Team/b.txt", b"two2")
    d.put("Mine/keep.txt", b"k")
    s.run()
    (root / "Team/a.txt").rename(root / "Mine/a.txt")
    (root / "Team/b.txt").unlink()
    monkeypatch.setattr(d, "upload", lambda *a: (_ for _ in ()).throw(PermissionError("view only")))
    result = s.run()
    assert not d.trashed and result.pending_to_cloud == ["Team/b.txt"]
