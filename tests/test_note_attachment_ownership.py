"""Only attachments of this particular export may be removed on a Notes lock."""

import json
import os

import pytest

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
