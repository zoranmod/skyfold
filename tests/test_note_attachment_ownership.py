"""Only attachments of this particular export may be removed on a Notes lock."""

import json
import os
from pathlib import Path

import pytest

from skyfold import notes_engine as ne
from tests.test_notes import env  # noqa: F401


def picture(root, name="A/photo.jpg"):
    p = root / "_assets" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"photo")
    return p


@pytest.mark.parametrize("reference", [
    "<p>../_assets/B/photo.jpg</p>",
    '<a href="../_assets/B/photo.jpg">The other note</a>',
    '<img src="../_assets/B/photo.jpg">',
])
def test_one_note_cannot_remove_another_notes_picture_on_lock(env, reference):
    s, r, root, _ = env
    p = picture(root, "B/photo.jpg")
    r.put("B", "Other", body='<img src="../_assets/B/photo.jpg">')
    r.put("A", "Plan", body=reference)
    s.run()
    r.put("A", "Plan", locked=True)
    s.run()
    assert p.read_bytes() == b"photo" and (root / s.state.all()["B"][1]).is_file()


def test_a_path_in_the_note_text_does_not_make_a_file_an_attachment(env):
    s, r, root, _ = env
    p = picture(root)
    r.put("A", "Plan", body="<p>../_assets/A/photo.jpg</p>")
    s.run()
    r.put("A", "Plan", locked=True)
    s.run()
    assert p.read_bytes() == b"photo"


def test_a_locally_annotated_export_cannot_claim_the_users_file(env):
    s, r, root, _ = env
    r.put("A", "Plan")
    s.run()
    page = root / s.state.all()["A"][1]
    with page.open("a", encoding="utf-8") as f:
        f.write('<img src="../_assets/A/photo.jpg">')
    p = picture(root)
    r.put("A", "Plan", locked=True)
    s.run()
    assert p.read_bytes() == b"photo"


def test_equal_size_and_timestamp_are_not_proof_of_unchanged_bytes(env):
    s, r, root, _ = env
    p = picture(root)
    r.put("A", "Plan", body='<img src="../_assets/A/photo.jpg">')
    s.run()
    st = p.stat()
    p.write_bytes(b"other")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert p.stat().st_mtime_ns == st.st_mtime_ns
    r.put("A", "Plan", locked=True)
    s.run()
    assert p.read_bytes() == b"other"


def test_names_with_spaces_are_retired_and_user_files_beside_them_stay(env):
    s, r, root, _ = env
    p = picture(root, "A/my picture.jpg")
    user = picture(root, "A/manual.jpg")
    r.put("A", "Plan", body='<img src="../_assets/A/my picture.jpg">')
    s.run()
    r.put("A", "Plan", locked=True)
    s.run()
    assert not p.exists() and user.read_bytes() == b"photo"


def test_old_attachment_records_are_still_confined_to_their_own_note(env):
    s, r, root, _ = env
    r.put("A", "Plan")
    s.run()
    mine = picture(root)
    other = picture(root, "B/second.jpg")
    outside = root / "other.txt"
    outside.write_bytes(b"mine")
    legacy = {p.relative_to(root).as_posix(): [p.stat().st_size, p.stat().st_mtime_ns]
              for p in (mine, other, outside)}
    s.state.set("assets:A", json.dumps(legacy))
    r.put("A", "Plan", locked=True)
    s.run()
    assert not mine.exists() and other.is_file() and outside.is_file()


@pytest.mark.parametrize("failure", ["listing", "stat"])
def test_failed_inventory_does_not_make_pre_existing_files_look_new(env, monkeypatch, failure):
    s, r, root, _ = env
    r.put("A", "Plan")
    s.run()
    r.put("A", "Plan")
    p = picture(root, "A/manual.jpg")
    iterdir, lstat = Path.iterdir, os.lstat
    failed = False

    def unreliable(path, *args, **kw):
        nonlocal failed
        if not failed and Path(path) == (p.parent if failure == "listing" else p):
            failed = True
            raise PermissionError("not available for the initial inventory")
        return (iterdir if failure == "listing" else lstat)(path, *args, **kw)

    with monkeypatch.context() as m:
        m.setattr(Path if failure == "listing" else os, "iterdir" if failure == "listing" else "lstat", unreliable)
        m.setattr(r, "export", lambda *a: (_ for _ in ()).throw(OSError("failed download")))
        assert s.run().errors == 1
    assert failed
    r.put("A", "Plan", locked=True)
    s.run()
    assert p.read_bytes() == b"photo"


def test_temporarily_unavailable_asset_directory_does_not_lose_cleanup_on_lock(env, monkeypatch):
    s, r, root, _ = env
    p = picture(root)
    r.put("A", "Plan", body='<img src="../_assets/A/photo.jpg">')
    s.run()
    r.put("A", "Plan", locked=True)
    with monkeypatch.context() as m:
        original = ne._is_junction
        m.setattr(ne, "_is_junction", lambda q: q == p.parent or original(q))
        s.run()
        assert p.exists() and s.state.all()["A"][5]
    s.run()
    assert not p.exists()


@pytest.mark.parametrize("ref", ["../_assets/B/scan.pdf", "../../other/_assets/A/scan.pdf"])
def test_pdf_preview_stays_in_this_notes_folder(env, monkeypatch, ref):
    s, r, root, _ = env
    other = (root / "Notes" / ref).resolve()
    other.parent.mkdir(parents=True)
    other.write_bytes(b"not this note")
    rendered = []
    monkeypatch.setattr(ne, "render_pdf_pages", lambda p: rendered.append(p) or [])
    r.put("A", "Plan", body=f'<object data="{ref}"></object>')
    assert s.run().exported == 1
    assert not rendered


def test_conversion_cannot_follow_a_relative_path_with_another_folder_called_assets(tmp_path):
    page = tmp_path / "Notes" / "page.html"
    page.parent.mkdir()
    other = tmp_path / "other" / "_assets" / "pic.heic"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"file")
    page.write_text('<img data-uti="public.heic" src="../other/_assets/pic.heic">', encoding="utf-8")
    converted = []
    ne.upgrade_heic(page, {}, None, convert=lambda p, _: converted.append(p))
    assert not converted
