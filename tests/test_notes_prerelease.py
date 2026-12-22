"""Notes: findings of the pre-release review (failing exports, file attachments, private leftovers)."""
import base64
import gzip
import os
import re
import sqlite3
import uuid
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from pyicloud.common.cloudkit import CKRecord
from pyicloud.services.notes.protobuf import notes_pb2 as pb

from skyfold import notes_engine as ne
from tests.test_notes import env  # noqa: F401
from tests.test_notes_quality_codex import OfflineCloudKit, field, png, qt_app, rec  # noqa: F401

DOCX = "org.openxmlformats.wordprocessingml.document"


def note(shown, listed=None):
    msg = pb.NoteStoreProto()
    msg.document.note.note_text = "\ufffc" * len(shown)
    for ident, uti in shown:
        run = msg.document.note.attribute_run.add()
        run.length = 1
        run.attachment_info.attachment_identifier = ident
        run.attachment_info.type_uti = uti
    return CKRecord(recordName="n1", recordType="Note", fields={
        "TextDataEncrypted": field("ENCRYPTED_BYTES", base64.b64encode(gzip.compress(msg.SerializeToString())).decode()),
        "Attachments": field("REFERENCE_LIST", [{"recordName": a} for a in (listed or [i for i, _ in shown])])})


def url(name):
    return f"https://cvws.icloud-content.com/B/{name}?a=1&b=2"


def attachment(name, uti, title=None):
    media = CKRecord(recordName="m-" + name, recordType="Media",
                     fields={"Asset": field("ASSETID", {"downloadURL": url(name), "size": 9})})
    extra = {"TitleEncrypted": field("ENCRYPTED_BYTES", base64.b64encode(title.encode()).decode())} if title else {}
    return [rec(uti, name=name, Media=field("REFERENCE", {"recordName": "m-" + name}), **extra), media]


class Cloud(OfflineCloudKit):
    def download_asset_to(self, address, directory):
        self.downloads.append(address)
        if address not in self.blobs:
            raise OSError("not available")
        Path(directory).mkdir(parents=True, exist_ok=True)
        p = Path(directory) / f"icloud-asset-{uuid.uuid4().hex}"
        p.write_bytes(self.blobs[address])
        return str(p)


def wire(fake, cloud, box):
    fake.export = ne.ICloudNotes(NS(notes=NS(_raw=cloud, _lookup_note_record=lambda _nid: box[0]))).export


def assets(root):
    return sorted(p.name for p in (root / "_assets").rglob("*") if p.is_file())


@pytest.fixture()
def picture(tmp_path, qt_app):  # noqa: F811
    return png(tmp_path / "s.jpg", 64, 64, "JPEG").read_bytes()


@pytest.mark.parametrize("known", [False, True])
def test_a_failing_attachment_leaves_no_pile_of_pictures(env, picture, known):  # noqa: F811
    s, fake, root, trashed = env
    cloud = Cloud(attachment("p", "public.jpeg") + attachment("d", DOCX), {url("p"): picture})
    box = [note([("p", "public.jpeg")])]
    wire(fake, cloud, box)
    if known:
        fake.put("n1", "Trip")
        s.run()
    before = assets(root)
    box[0] = note([("p", "public.jpeg"), ("d", DOCX)])
    fake.put("n1", "Trip")
    for _ in range(14):
        r = s.run()
    assert assets(root) == before and trashed == [] and r.held
    assert len(cloud.downloads) <= 14  # it also stops asking on every single check


def test_a_word_file_in_a_note_is_downloaded_with_it(env, picture):  # noqa: F811
    s, fake, root, _trashed = env
    cloud = Cloud(attachment("p", "public.jpeg") + attachment("d", DOCX),
                  {url("p"): picture, url("d"): b"PK docx"})
    wire(fake, cloud, [note([("p", "public.jpeg"), ("d", DOCX)])])
    fake.put("n1", "Trip")
    r = s.run()
    assert r.exported == 1 and not r.errors
    files = [p for p in (root / "_assets/n1").iterdir()]
    word = [p for p in files if p.suffix == ".docx"]
    assert len(files) == 2 and len(word) == 1 and word[0].read_bytes() == b"PK docx"
    page = next(root.rglob("Trip.html")).read_text(encoding="utf-8")
    assert "icloud-content" not in page and word[0].name in page
    fake.put("n1", "Trip", locked=True)
    s.run()
    assert assets(root) == []


@pytest.mark.parametrize("uti,title,suffix", [
    ("public.zip-archive", "photos.zip", ".zip"), ("com.microsoft.windows-executable", "setup.exe", ".bin"),
    ("public.data", "x.html", ".bin"), ("public.data", "../../evil.docx", ".docx"), ("public.plain-text", None, ".txt")])
def test_file_names_from_a_note_never_choose_a_path_or_a_program(tmp_path, uti, title, suffix):
    media = tmp_path / "_assets" / "n1"
    media.mkdir(parents=True)
    page = tmp_path / "Notes" / "a.html"
    page.parent.mkdir()
    page.write_text(f'<a class="attachment link" data-uti="{uti}" data-id="d" href="{url("d").replace("&", "&amp;")}">'
                    f'{title or uti}</a>', encoding="utf-8")
    asked = []

    def fetch(address, folder):
        asked.append(address)
        p = Path(folder) / f"icloud-asset-{uuid.uuid4().hex}"
        p.write_bytes(b"x")
        return str(p)

    assert ne.fetch_files(page, fetch, media) == 1
    assert asked == [url("d")]
    assert [p.suffix for p in media.iterdir()] == [suffix]
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == sorted(["a.html", next(media.iterdir()).name])


def test_pictures_the_page_does_not_show_are_not_kept(env, picture):  # noqa: F811
    s, fake, root, _trashed = env
    cloud = Cloud(attachment("p", "public.jpeg") + attachment("q", "public.jpeg"), {url("p"): picture, url("q"): picture})
    wire(fake, cloud, [note([("p", "public.jpeg")], ["p", "q"])])
    fake.put("n1", "Private")
    s.run()
    assert len(assets(root)) == 1
    fake.put("n1", "Private", locked=True)
    s.run()
    assert assets(root) == []


def test_pictures_of_a_crashed_export_do_not_outlive_a_lock(env):  # noqa: F811
    s, fake, root, _trashed = env

    def crash(nid, _out, _name, folder):
        d = folder / nid
        d.mkdir(parents=True, exist_ok=True)
        (d / f"icloud-asset-{uuid.uuid4().hex}.jpg").write_bytes(b"secret")
        raise KeyboardInterrupt

    fake.export = crash
    fake.put("n1", "P")
    with pytest.raises(KeyboardInterrupt):
        s.run()
    own = root / "_assets/n1/mine.jpg"
    own.write_bytes(b"put here by the user")
    fake.put("n1", "P", locked=True)
    s.run()
    assert assets(root) == ["mine.jpg"]


def test_the_old_page_of_a_renamed_note_goes_when_the_note_is_locked(env, monkeypatch):  # noqa: F811
    s, fake, root, trashed = env
    fake.put("n1", "Old")
    s.run()
    real = ne.NotesSyncer._trash

    def busy(self, p):
        raise PermissionError("busy")

    monkeypatch.setattr(ne.NotesSyncer, "_trash", busy)
    fake.put("n1", "New")
    s.run()
    monkeypatch.setattr(ne.NotesSyncer, "_trash", real)
    assert (root / "Notes/Old.html").exists()
    fake.put("n1", "New", locked=True)
    s.run()
    assert not (root / "Notes/Old.html").exists() and not (root / "Notes/New.html").exists()
    assert trashed == []  # deleted outright, not readable in the Recycle Bin


def test_the_index_follows_the_theme_while_one_note_keeps_failing(env):  # noqa: F811
    s, fake, _root, _trashed = env
    fake.put("ok", "Ok")
    fake.put("bad", "Bad")
    real = fake.export

    def export(nid, *a):
        if nid == "bad":
            raise ne.SyncError("x")
        return real(nid, *a)

    fake.export = export
    for _ in range(3):
        s.run()
    s.theme = "dark"
    s.run()
    assert s.state.get("index_theme") == "dark"


def _pictures(fake, blob=b"pic"):
    def export(nid, out, name, folder):
        (folder / nid).mkdir(parents=True, exist_ok=True)
        f = folder / nid / f"icloud-asset-{uuid.uuid4().hex}.jpg"
        f.write_bytes(blob)
        rel = os.path.relpath(f, out).replace("\\", "/")
        (out / name).write_text(f'<html><img src="{rel}">{fake.body[nid]}</html>', encoding="utf-8")
        fake.exports += 1

    fake.export = export


def _missing(page):
    return [r for r in re.findall(r'src="([^"]+)"', page.read_text(encoding="utf-8")) if not (page.parent / r).exists()]


@pytest.mark.parametrize("how", ["busy", "locked database"])
def test_a_published_page_keeps_its_pictures_when_something_after_it_fails(env, monkeypatch, how):  # noqa: F811
    s, r, root, _ = env
    _pictures(r)
    r.put("n1", "Trip")
    s.run()
    page = root / "Notes/Trip.html"
    r.put("n1", "Trip", body="edited")
    with monkeypatch.context() as m:
        if how == "busy":
            def busy(_p):
                raise PermissionError(13, "in use")

            m.setattr(ne, "_unlink_even_read_only", busy)
        else:
            real = s._disown

            def locked(p):
                if "tmp-note-old" in p.name:
                    raise sqlite3.OperationalError("database is locked")
                return real(p)

            m.setattr(s, "_disown", locked)
        try:
            s.run()
        except sqlite3.Error:
            pass
    assert not _missing(page)
    for _ in range(3):
        s.run()
    s.run(full=True)
    assert "edited" in page.read_text(encoding="utf-8") and not _missing(page)
    assert not list(root.rglob("*tmp-note-old*")) and not s.state.items("exporting:")


def test_a_file_saved_beside_the_pictures_is_never_taken_for_an_export(env):  # noqa: F811
    s, r, root, _ = env
    _pictures(r)
    r.put("n1", "Trip")
    s.run()
    mine, good = root / "_assets/n1/mine.pdf", r.export

    def fails(*_a):
        mine.write_bytes(b"only copy")
        raise ne.SyncError("x")

    r.export = fails
    r.put("n1", "Trip", body="2")
    s.run()
    r.export = good
    r.put("n1", "Trip", locked=True)
    s.run()
    assert mine.exists() and not list(root.rglob("icloud-asset-*"))


def test_locking_also_removes_downloads_an_earlier_version_left(env):  # noqa: F811
    s, r, root, _ = env
    _pictures(r)
    r.put("n1", "Trip")
    s.run()
    left = root / "_assets/n1" / f"icloud-asset-{uuid.uuid4().hex}.jpg"
    left.write_bytes(b"secret")
    r.put("n1", "Trip", locked=True)
    s.run()
    assert not left.exists()
