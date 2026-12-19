"""An OS restart between publishing HTML and saving its row must not orphan the page."""

import json
import os
import sqlite3
from pathlib import Path

import pytest

from skyfold import notes_engine as ne
from tests.test_notes import env  # noqa: F401


def interrupt_after_publication(s, r, monkeypatch, *, body="new body"):
    r.put("A", "Updated", body=body)
    put = s.state.put
    page = s.root / "Notes" / "Updated.html"

    def fail(*args):
        assert page.is_file()
        raise sqlite3.OperationalError("interrupted before row write")

    monkeypatch.setattr(s.state, "put", fail)
    with pytest.raises(sqlite3.OperationalError):
        s.run()
    monkeypatch.setattr(s.state, "put", put)
    return page


@pytest.mark.parametrize("rename", [False, True])
def test_published_page_is_adopted_exactly_once_on_restart(env, monkeypatch, rename):
    s, r, root, _ = env
    if rename:
        r.put("A", "Before")
        s.run()
    page = interrupt_after_publication(s, r, monkeypatch)
    count = r.exports
    again = ne.NotesSyncer(s.state, r, root)
    again.run()
    assert list(page.parent.glob("*.html")) == [page] and "new body" in page.read_text(encoding="utf-8")
    assert r.exports == count
    assert again.state.all()["A"][1] == "Notes/Updated.html"
    assert not again.state.items("publish:")


def test_a_lock_before_restart_withdraws_the_page_and_its_attachment(env, monkeypatch):
    s, r, root, _ = env
    asset = root / "_assets" / "A" / "new.png"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"synthetic")
    page = interrupt_after_publication(s, r, monkeypatch, body='<img src="../_assets/A/new.png">')
    r.put("A", "Updated", locked=True)
    ne.NotesSyncer(s.state, r, root).run()
    assert not page.exists() and not asset.exists() and s.state.all()["A"][5]


def test_edited_page_is_not_claimed_after_an_interruption(env, monkeypatch):
    s, r, root, _ = env
    page = interrupt_after_publication(s, r, monkeypatch)
    page.write_bytes(b"my only copy of an edit")
    ne.NotesSyncer(s.state, r, root).run()
    assert page.read_bytes() == b"my only copy of an edit"
    assert s.state.all()["A"][1] == "Notes/Updated (2).html"


def test_an_identical_copy_put_there_by_hand_is_not_adopted(env, monkeypatch):
    s, r, root, _ = env
    page = interrupt_after_publication(s, r, monkeypatch)
    original = page.with_suffix(".backup")
    page.rename(original)
    page.write_bytes(original.read_bytes())
    if not ne._file_identity(page):
        pytest.skip("this volume has no stable file ids")
    ne.NotesSyncer(s.state, r, root).run()
    assert s.state.all()["A"][1] == "Notes/Updated (2).html"
    assert page.read_bytes() == original.read_bytes()


def test_unreadable_page_keeps_recovery_record_until_next_try(env, monkeypatch):
    s, r, root, _ = env
    page = interrupt_after_publication(s, r, monkeypatch)
    digest = ne._digest

    def denied(p):
        if p == page:
            raise PermissionError("still open by another process")
        return digest(p)

    monkeypatch.setattr(ne, "_digest", denied)
    with pytest.raises(PermissionError):
        ne.NotesSyncer(s.state, r, root).run()
    assert s.state.items("publish:") and not s.state.all()
    monkeypatch.setattr(ne, "_digest", digest)
    ne.NotesSyncer(s.state, r, root).run()
    assert list(page.parent.glob("*.html")) == [page]
    assert s.state.get("page:A") == digest(page) and not s.state.items("publish:")


@pytest.mark.parametrize("bad", ["{", "null", "[]", '{"rel":"../outside.html"}', '{"rel":"Notes/test.html"}'])
def test_bad_publish_entry_does_not_block_a_fresh_export(env, bad):
    s, r, root, _ = env
    s.state.set("publish:broken", bad)
    r.put("B", "Healthy")
    assert s.run().exported == 1
    assert not s.state.items("publish:") and (root / "Notes/Healthy.html").exists()
    assert not s.run().errors


def test_invalid_entry_beside_a_good_publication_does_not_lose_the_good_one(env, monkeypatch):
    s, r, _, _ = env
    page = interrupt_after_publication(s, r, monkeypatch)
    entry = json.loads(s.state.get("publish:A"))
    s.state.set("publish:other", json.dumps(dict(entry, assets=None)))
    assert not s.run().errors
    assert page.is_file() and r.exports == 1 and set(s.state.all()) == {"A"}
    assert not s.state.items("publish:")


def test_publish_folder_replaced_by_a_link_is_left_alone(env, tmp_path, monkeypatch):
    s, r, _, trashed = env
    page = interrupt_after_publication(s, r, monkeypatch)
    outside = tmp_path / "outside"
    page.parent.rename(outside)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(page.parent))
    else:
        page.parent.symlink_to(outside, target_is_directory=True)
    before = (outside / page.name).read_bytes()
    r.delete("A")
    r.put("B", "Healthy", folder="F2")
    assert s.run().exported == 1 and not s.run().errors
    assert set(s.state.all()) == {"B"} and not s.state.items("publish:")
    assert not trashed and (outside / page.name).read_bytes() == before


def test_original_page_returns_after_crash_before_replacement_even_offline(env, monkeypatch):
    s, r, root, _ = env
    r.put("A", "Plan", body="old version")
    s.run()
    page = root / s.state.all()["A"][1]
    old = page.read_bytes()
    r.put("A", "Plan", body="new version")
    rename = os.rename

    class CutPower(BaseException):
        pass

    def after_aside(src, dst):
        rename(src, dst)
        if Path(src) == page and Path(dst).name.startswith(ne.STAGE_PREFIX + "old-"):
            raise CutPower()

    monkeypatch.setattr(os, "rename", after_aside)
    with pytest.raises(CutPower):
        s.run()
    monkeypatch.setattr(os, "rename", rename)
    r.cursor = lambda: (_ for _ in ()).throw(ConnectionError("offline"))
    with pytest.raises(ConnectionError):
        ne.NotesSyncer(s.state, r, root).run()
    assert page.read_bytes() == old and not s.state.items("tmp:")
