"""Offline Safari export, the tray worker and the local extension pipe."""

import io
import json
import time

import pytest

from skyfold import bookmarks as bm, native_host as host
from skyfold.config import Settings
from tests.test_audit_sync_fixes import _worker
from tests.test_bookmarks import FakeApi, ROOT, folder, leaf
from tests.test_extension import unframe


def link(name="site", parent=ROOT):
    return leaf(name, "Site", "https://example.test", parent, 1)


@pytest.mark.parametrize("last", [{"recordName": "site", "deleted": True},
                                   {"recordName": "site", "recordType": "BookmarkLeaf", "deleted": True},
                                   link() | {"fields": {"Deleted": {"value": 1}}}])
def test_later_deletions_win_over_an_earlier_page(last):
    api = FakeApi([{"records": [link()], "moreComing": True, "syncToken": "next"},
                   {"records": [last]}])
    assert bm.build(bm.fetch(api)) == []


def test_deleted_folder_does_not_promote_children_to_top_level():
    records = [folder("work", "Work", ROOT, 1), link(parent="work"), {"recordName": "work", "deleted": True}]
    assert bm.count(bm.build(records)) == 0


def test_a_personal_folder_is_not_the_reading_list():
    records = [folder("summer", "My reading list 2026", ROOT, 1), link(parent="summer")]
    assert bm.count(bm.build(records)) == 1


@pytest.mark.parametrize("blank", ["", " \t "])
def test_an_empty_leaf_does_not_block_the_rest_of_the_export(tmp_path, _bookmarks_cache_in_tmp, blank):
    records = [leaf("empty", "Placeholder", blank, ROOT, 1), link()]
    path, count, changed = bm.export(FakeApi([{"records": records}]), tmp_path)
    assert count == 1 and changed
    for text in (path.read_text(encoding="utf-8"), _bookmarks_cache_in_tmp.read_text(encoding="utf-8")):
        assert "https://example.test" in text and "Placeholder" not in text


@pytest.mark.parametrize("incomplete", [
    {"records": [{"recordName": "site", "serverErrorCode": "INTERNAL_ERROR"}]},
    {"records": [{"recordName": "site", "recordType": "BookmarkLeaf"}]},
    {"records": [link() | {"fields": {}}]},
    {"records": [link() | {"fields": {"URL": {"type": "BYTES", "value": "!"}}}]},
    {"records": [link() | {"recordName": ""}]},
    {"records": [link()], "moreComing": 0.0},
    {"records": [None]},
])
def test_bad_record_keeps_both_local_copies(incomplete, _bookmarks_cache_in_tmp, tmp_path):
    api = FakeApi([{"records": [link()]}, incomplete])
    path, _, _ = bm.export(api, tmp_path)
    original = (path.read_bytes(), _bookmarks_cache_in_tmp.read_bytes())
    with pytest.raises(bm.BookmarksUnavailable):
        bm.export(api, tmp_path)
    assert (path.read_bytes(), _bookmarks_cache_in_tmp.read_bytes()) == original


def test_worker_stop_between_pages_abandons_safari_export(tmp_path, _bookmarks_cache_in_tmp):
    worker, _ = _worker(bookmarks_enabled=True, bookmarks_dir=str(tmp_path))
    api = FakeApi([{"records": [link()], "moreComing": True, "syncToken": "T"}, {"records": []}])
    worker.api = api

    def first(*args, **kw):
        worker.cancel()
        return api.post(*args, **kw)

    api.session.post = first
    worker._cycle(False, True)
    assert len(api.sent) == 1
    assert not (tmp_path / bm.FILE_NAME).exists() and not _bookmarks_cache_in_tmp.exists()


def test_bookmark_error_does_not_turn_into_success_while_waiting(tmp_path):
    w, states = _worker(bookmarks_enabled=True, bookmarks_dir=str(tmp_path))
    w.api = FakeApi([{"serverErrorCode": "NOT_AUTHORIZED"}, {"records": [link()]}])
    w._cycle(False, True)
    assert states[-1][0] == "error"
    w._cycle(False, False)
    assert states[-1][0] == "error" and len(w.api.sent) == 1
    w._cycle(False, True)
    assert states[-1][0] == "idle" and (tmp_path / bm.FILE_NAME).is_file()
    w._cycle(False, False)
    assert states[-1][0] == "idle"


def test_a_new_bookmarks_destination_does_not_wait_six_hours(tmp_path):
    w, _ = _worker(bookmarks_enabled=True, bookmarks_dir=str(tmp_path / "original"))
    w._apply_timers = w._make_drive = w._make_notes = lambda: None
    w._bookmarks_last = time.monotonic()
    new = w.settings.copy()
    new.bookmarks_dir = str(tmp_path / "new")
    w._configure(new, False, False)
    assert not w._bookmarks_last


def test_switching_accounts_does_not_publish_into_the_previous_safari_export():
    s = Settings(bookmarks_enabled=True)
    old = s.bookmarks_dir
    s.disconnect_folders()
    assert not s.bookmarks_enabled and s.bookmarks_dir == old


def test_export_never_uses_a_relative_or_internal_directory():
    from skyfold import config

    for path in ("", "relative", str(config.APP_DIR / "_internal"), str(config.PRIVATE_DIR)):
        assert config.bookmarks_folder_error(path)
    assert not config.bookmarks_folder_error(str(config.APP_DIR.parent))


@pytest.mark.parametrize("broken", [None, {}, [{"t": "bad"}], [{"t": "f", "c": [1]}],
                                     [{"t": "bad", "u": "about:blank"}]])
def test_broken_tree_is_not_published_as_an_empty_collection(broken):
    name = "garden@example.test"
    Settings(apple_id=name, bookmarks_enabled=True).save()
    host.cache_file().write_text(json.dumps({"owner": host.cache_owner(name), "tree": broken}), encoding="utf-8")
    assert host.answer({"cmd": "bookmarks"}) == {"ok": False, "error": "unreadable"}


def test_short_pipe_writes_complete_the_entire_response():
    class Pipe(io.BytesIO):
        def write(self, data):
            return super().write(data[:7])

    pipe = Pipe()
    answer = {"ok": True, "tree": [{"t": "Test", "u": "https://example.test"}]}
    host.write_message(pipe, answer)
    assert unframe(pipe.getvalue()) == [answer]
