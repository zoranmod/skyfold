"""Offline gallery checks with generated images in a pytest folder only."""

import os
import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import engine, photo_library
from skyfold.state import FileRow
from tests.test_photos_window import _answer_delete, made_up, pump, qapp, window  # noqa: F401


@pytest.mark.parametrize("part", ["picture", "movie"])
def test_gallery_does_not_recycle_an_edit_saved_since_opening(qapp, made_up, monkeypatch, part):
    st, _ = made_up
    w = window(qapp, made_up)
    gone = []
    monkeypatch.setattr(engine, "recycle", lambda p: gone.append(p))
    _answer_delete(monkeypatch)["delete"] = True
    try:
        item = w.by_id["A2"]
        path = item.path if part == "picture" else item.live_video
        stat = path.stat()
        key = "original" if part == "picture" else "original_video"
        st.set("fid:A2#" + key, f"{stat.st_dev}:{stat.st_ino}")
        # An in-place edit can keep both the file id and length.
        path.write_bytes(b"x" * stat.st_size)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        w.delete_items([item])
        assert pump(qapp, lambda: not w._deleting)
        assert not gone and "A2" in w.by_id
    finally:
        w.close()


def test_the_delete_prompt_is_about_the_files_shown_not_a_new_folder(qapp, made_up, monkeypatch, tmp_path):
    from skyfold.ui import dialogs

    st, root = made_up
    other = tmp_path / "Other"
    w = window(qapp, made_up)
    gone = []
    monkeypatch.setattr(engine, "recycle", lambda p: gone.append(p))
    try:
        item = w.by_id["A3"]
        target = other / item.path.relative_to(root)
        target.parent.mkdir(parents=True)
        target.write_bytes(b"only copy")

        def switch(*a, **kw):
            w.source = lambda: (st, other)
            return "delete"

        monkeypatch.setattr(dialogs, "choose", switch)
        w.delete_items([item])
        assert pump(qapp, lambda: not w._deleting)
        assert not gone
    finally:
        w.close()


def test_gallery_does_not_display_unrelated_files_or_missing_live_video(made_up, tmp_path):
    st, root = made_up
    live = next(it for it in photo_library.load(st, root) if it.live)
    live.live_video.unlink()
    (tmp_path / "other.jpg").write_bytes(b"other")
    st.add_file(FileRow("bad", "original", "../other.jpg", 5, False, None), "x")
    items = {it.asset_id: it for it in photo_library.load(st, root)}
    assert "bad" not in items
    assert not items["A2"].live and items["A2"].size == 1000


def test_escape_stops_image_work_and_drops_the_full_size_picture(qapp, made_up):
    from PySide6.QtGui import QPixmap

    w = window(qapp, made_up)
    w.open_viewer(2)
    w.picture.set_picture(QPixmap(10, 10), True)
    w.set_favorite([w.by_id["A3"]], True)
    w.reject()
    assert w.loader._stopped and w.picture.pm is None and not w.viewer_items
    assert not w._pending_fav and not w._fav_confirmed


def test_losing_the_library_also_hides_the_viewer(qapp, made_up):
    w = window(qapp, made_up)
    w.open_viewer(2)
    w.source = lambda: None
    w.reload()
    assert w.closed and not w.viewer_items and w.picture.pm is None


def _owned_window(qapp, made_up):
    from skyfold import app
    from skyfold.config import Settings
    from skyfold.state import account_key
    from skyfold.ui import theme

    state, root = made_up
    settings = Settings(apple_id="gallery@example.invalid", photos_dir=str(root), photos_dir_confirmed=True)
    owner = account_key(settings.apple_id)
    state.set("account", owner)
    state.set("library", "one")
    marker = root / engine.OWNER_FILE
    marker.write_text(f"{owner} one", encoding="utf-8")
    worker = SimpleNamespace(settings=settings.copy(), state=state)
    host = SimpleNamespace(settings=settings, worker=worker, _dialogs={}, c=theme.DARK,
                           _ask_favorites=lambda *args: None)
    host._photos_source = lambda: app.Controller._photos_source(host)

    def show(name, win):
        host._dialogs[name] = win
        win.show()

    host._show_dialog = show
    app.Controller.open_photos(host)
    w = host._dialogs["photos"]
    w._poll.stop()
    assert pump(qapp, lambda: len(w.by_id) == 30)
    return w, marker


@pytest.mark.parametrize("problem", ["marker", "account", "library", "sleeping"])
def test_gallery_poll_keeps_a_verified_view_on_transient_errors(qapp, made_up, monkeypatch, problem):
    state, _ = made_up
    w, marker = _owned_window(qapp, made_up)
    try:
        w.open_viewer(1)
        previous = w.viewer_items
        w._deleting = True
        original, get = Path.open, state.get

        def locked(path, *args, **kwargs):
            if path == marker and problem in ("marker", "sleeping"):
                if problem == "sleeping":
                    raise OSError("device not ready")
                raise PermissionError("marker locked")
            return original(path, *args, **kwargs)

        def busy(key, *args):
            if problem == key:
                raise sqlite3.OperationalError("database busy")
            return get(key, *args)

        with monkeypatch.context() as m:
            m.setattr(Path, "open", locked)
            m.setattr(state, "get", busy)
            w.reload()
            assert pump(qapp, lambda: not w._loading)
            assert not w.closed and w.viewer_items is previous and not w._cancel_deletes.is_set()
            assert w.source() is None  # no permission for a new deletion
        w._deleting = False
        state.add_album_link("Albums/After/IMG_103.JPG", "A3")
        w.reload(now=True)
        assert pump(qapp, lambda: "After" in w.by_id["A3"].albums)
        marker.write_text("someone-else another-library", encoding="utf-8")
        w.reload()
        assert pump(qapp, lambda: w.closed)
        assert not w.viewer_items and w._cancel_deletes.is_set()
    finally:
        if not w.closed:
            w.close()


def test_ownership_and_revision_checks_do_not_block_the_ui_thread(qapp, made_up, monkeypatch):
    state, _ = made_up
    w, marker = _owned_window(qapp, made_up)
    reads = []
    original, get, revision = Path.open, state.get, state.library_fingerprint

    def record(fn, *args, **kwargs):
        reads.append(threading.get_ident())
        return fn(*args, **kwargs)

    def opened(path, *args, **kwargs):
        if path == marker:
            return record(original, path, *args, **kwargs)
        return original(path, *args, **kwargs)

    try:
        monkeypatch.setattr(Path, "open", opened)
        monkeypatch.setattr(state, "get", lambda *a: record(get, *a))
        monkeypatch.setattr(state, "library_fingerprint", lambda: record(revision))
        w.reload(now=True)
        assert pump(qapp, lambda: not w._loading)
        assert len(reads) >= 4 and threading.get_ident() not in reads
    finally:
        w.close()


def test_missing_volume_waits_but_a_confirmed_missing_owner_closes(qapp, made_up, monkeypatch):
    w, marker = _owned_window(qapp, made_up)
    marker.unlink()
    stat = Path.stat

    def offline(path, *args, **kw):
        if path == marker.parent:
            raise FileNotFoundError("volume disconnected")
        return stat(path, *args, **kw)

    try:
        with monkeypatch.context() as m:
            m.setattr(Path, "stat", offline)
            w.reload()
            assert pump(qapp, lambda: not w._loading)
            assert not w.closed and w.source() is None
        w.reload()
        assert pump(qapp, lambda: w.closed)
        assert not w.items and w._cancel_deletes.is_set()
    finally:
        if not w.closed:
            w.close()


def test_sign_out_while_reading_cannot_redisplay_the_library(qapp, made_up, monkeypatch):
    from skyfold.ui import photos_window as pw

    state, _ = made_up
    w, _ = _owned_window(qapp, made_up)
    entered, release = threading.Event(), threading.Event()
    readers = []
    load = photo_library.load

    def slow(*args):
        readers.append(threading.current_thread())
        items = load(*args)
        entered.set()
        release.wait(5)
        return items

    monkeypatch.setattr(photo_library, "load", slow)
    try:
        state.add_album_link("Albums/After/IMG_103.JPG", "A3")
        w.reload(now=True)
        assert pump(qapp, entered.is_set)
        w.reload(now=True)  # coalesced, never a second simultaneous read
        w.clear()
        qapp.processEvents()
    finally:
        release.set()
        for reader in readers:
            reader.join(5)
        if not w.closed:
            w.close()
    qapp.processEvents()
    assert len(readers) == 1 and not readers[0].is_alive()
    assert not w.items and not w.by_id and not pw._WARM


@pytest.mark.skipif(os.name != "nt", reason="Windows exclusive file handle")
def test_windows_sharing_violation_does_not_cancel_a_gallery_delete(qapp, made_up, monkeypatch):
    from tests.test_startup_settings import locked

    w, marker = _owned_window(qapp, made_up)
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    cancelled = []

    def deleting(state, root, ids, **kwargs):
        started.set()
        release.wait(5)
        cancelled.append(kwargs["cancelled"]())
        finished.set()
        return ids, []

    monkeypatch.setattr(engine, "delete_on_pc", deleting)
    _answer_delete(monkeypatch)["delete"] = True
    try:
        w.delete_items([w.by_id["A3"]])
        assert pump(qapp, started.is_set)
        with locked(marker):
            w.reload(now=True)
            assert pump(qapp, lambda: not w._loading)
            assert not w.closed and w._deleting and w.source() is None
        release.set()
        assert pump(qapp, lambda: finished.is_set() and not w._deleting)
        assert cancelled == [False] and "A3" not in w.by_id
    finally:
        release.set()
        if not w.closed:
            w.close()


def test_sign_out_stops_a_large_delete_between_photos(made_up, monkeypatch):
    st, root = made_up
    items = {it.asset_id: it for it in photo_library.load(st, root)}
    removed = []
    monkeypatch.setattr(engine, "recycle", lambda p: removed.append(p))
    ids = ["A2", "A3"]
    done, failed = engine.delete_on_pc(st, root, ids, expected={i: items[i].shown_files() for i in ids},
                                       cancelled=lambda: bool(removed))
    assert done == ["A2"] and not failed and removed == [items["A2"].live_video, items["A2"].path]


def test_a_restore_probe_does_not_stat_every_deleted_path_on_the_ui_thread(qapp, made_up, monkeypatch):
    w = window(qapp, made_up)
    try:
        deleted = {str(i): [made_up[1] / f"missing-{i}.jpg"] for i in range(200)}
        w._gone_paths.update(deleted)
        w._gone.update(deleted)
        original = Path.exists
        main_thread = threading.get_ident()
        reads = []

        def recording(p):
            if p.name.startswith("missing-") and threading.get_ident() == main_thread:
                reads.append(p)
            return original(p)

        monkeypatch.setattr(Path, "exists", recording)
        w._loaded_at = 0.0
        w.reload()
        assert not reads
        assert pump(qapp, lambda: not w._loading)
        assert not w._gone_paths and not w._gone
    finally:
        w.close()


def test_refresh_to_an_empty_list_clears_selection_before_new_photos_arrive(qapp, made_up):
    w = window(qapp, made_up)
    try:
        one = w.model.items[:1]
        w.select_all()
        assert w.selbar.isVisible() and len(w.chosen_items()) == 30
        w._library_loaded((str(made_up[1]), 2), [])
        assert not w.selbar.isVisible() and not w.selecting
        w._library_loaded((str(made_up[1]), 3), one)
        assert not w.chosen_items() and not w.selbar.isVisible() and w.select_btn.isVisible()
    finally:
        w.close()


def test_selection_uses_ranges_in_grid_order_and_preserves_ids(qapp, made_up, monkeypatch):
    from PySide6.QtCore import QItemSelectionModel

    w = window(qapp, made_up)
    try:
        sm = w.grid.selectionModel()
        original, expanded, signals = sm.selectedIndexes, [], []

        def all_indexes():
            expanded.append(True)
            return original()

        sm.selectionChanged.connect(lambda *_: signals.append(True))
        monkeypatch.setattr(sm, "selectedIndexes", all_indexes)
        items = w.model.items.copy()
        w.select_all()
        assert signals and w.chosen_items() == items
        assert w.grid.visualRegionForSelection(sm.selection()).contains(w.grid.viewport().rect())
        sm.clearSelection()
        w._select_rows([20, 21, 22, 27])
        sm.select(w.model.index(3), QItemSelectionModel.Select)
        sm.select(w.model.index(21), QItemSelectionModel.Deselect)
        assert w.chosen_items() == [items[i] for i in (3, 20, 22, 27)]
        assert w.sel_count.text() == "4 selected"
        w._library_loaded((str(made_up[1]), 2), list(reversed(items[5:])))
        assert w.chosen_items() == [items[i] for i in (27, 22, 20)]
        assert w.sel_count.text() == "3 selected" and not expanded
    finally:
        w.close()


def test_search_translates_the_same_fields_only_once_per_query(qapp, made_up, monkeypatch):
    from skyfold import i18n

    w = window(qapp, made_up)
    try:
        calls = []
        translate = i18n.t

        def counted(text, **kw):
            calls.append(text)
            return translate(text, **kw)

        monkeypatch.setattr(i18n, "t", counted)
        w.items = w.items * 100
        w.query = "Rome  IMG_1"
        found = w._set_items()
        assert len(found) == 200 and {it.asset_id for it in found} == {"A5", "A6"}
        assert len(calls) < 30
    finally:
        w.close()


def test_search_preserves_fields_languages_and_pending_favorite_changes(tmp_path):
    from datetime import datetime, timezone
    from skyfold import i18n

    language = i18n.language()
    date = datetime(2026, 3, 1, tzinfo=timezone.utc)
    a = photo_library.PhotoItem("a", tmp_path / "snow.JPG", date, albums=["Jahorina", "Spring / Trip"],
                                favorite=True, screenshot=True)
    b = photo_library.PhotoItem("b", tmp_path / "snow.HEIC", date, live_video=tmp_path / "snow.MOV")
    c = photo_library.PhotoItem("c", tmp_path / "clip.mov", date, is_video=True)
    items = [c, b, a]
    try:
        i18n.set_language("de")
        search = photo_library.search
        assert search(items, "  ") == items
        assert search(items, "MÄRZ 2026-03 \t bildschirmfoto TRIP") == [a]
        assert search(items, "favorite März SPRING jahorina") == [a]
        assert search(items, "snow march") == [b, a]
        assert search(items, "live PHOTO") == [b]
        assert search(items, "video") == [c]
        assert search(items, "jahorinaspring") == []  # no match across two album names
        assert search(items, "Favoriten") == [a]
        a.favorite, c.favorite = False, True
        assert search(items, "Favoriten") == [c]
        i18n.set_language("en")
        assert search(items, "Favoriten") == []
        assert search(items, "favourites video") == [c]
    finally:
        i18n.set_language(language)
