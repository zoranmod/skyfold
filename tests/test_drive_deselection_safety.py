"""Recycling a deselected folder must never traverse another tree or forget a local edit."""

import os
from types import SimpleNamespace

import pytest

from skyfold import drive_engine as de
from skyfold.worker import SyncWorker
from tests.test_drive import env, write  # noqa: F401
from tests.test_draining_drive import active, qapp  # noqa: F401


def deselect(s, selected=None):
    s.folders = selected or []
    worker = SimpleNamespace(drive=s, settings=SimpleNamespace(drive_folders=s.folders),
                             log=lambda *_a, **_kw: None)
    SyncWorker.trash_drive_paths(worker, ["Garden"])


@pytest.mark.parametrize("edited", [True, False])
def test_deselection_recycles_only_verified_copies(env, edited):
    s, cloud, root, recycled = env
    cloud.put("Garden/a.txt", b"saved")
    cloud.put("Garden/b.txt", b"saved")
    s.run()
    if edited:
        write(root, "Garden/b.txt", b"local edits")
    deselect(s)
    assert not (root / "Garden/a.txt").exists()
    if edited:
        assert recycled == ["Garden/a.txt"] and (root / "Garden/b.txt").read_bytes() == b"local edits"
    else:
        assert recycled == ["Garden"] and not (root / "Garden").exists()
    assert not cloud.trashed


def test_a_previously_unknown_empty_folder_is_personal_too(env):
    s, cloud, root, recycled = env
    cloud.put("Garden/a.txt", b"saved")
    s.run()
    (root / "Garden" / "Project skeleton" / "Documents").mkdir(parents=True)
    deselect(s)
    assert (root / "Garden" / "Project skeleton" / "Documents").is_dir()
    assert recycled == ["Garden/a.txt"]


def test_missing_marker_stops_the_recycle_action(env):
    s, cloud, root, recycled = env
    cloud.put("Garden/a.txt", b"saved")
    s.run()
    (root / de.MARKER).unlink()
    deselect(s)
    assert not recycled and (root / "Garden/a.txt").is_file()
    assert not (root / de.MARKER).exists()


@pytest.mark.parametrize("answer", ["recycle", "keep", "wrong_root"])
def test_worker_uses_the_previous_baseline_only_for_the_current_answer(active, monkeypatch, answer):
    w, fake = active
    fake.put("Garden/a.txt", b"original")
    w.drive.run()
    current = w.settings.copy()
    current.drive_folders = []
    w.apply_settings(current, False)
    assert "Garden/a.txt" not in w.drive.state.all()
    recycled = []
    monkeypatch.setattr(w.drive, "_trash_local", recycled.append)
    if answer == "wrong_root":
        w.drive.state.set_meta("root", "different")
    w.trash_drive_paths([] if answer == "keep" else ["Garden"])
    assert not w._forgotten_drive_rows
    assert recycled == ([w.drive.root / "Garden"] if answer == "recycle" else [])
    assert not fake.trashed


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive paths")
def test_selection_never_offers_the_same_directory_with_other_capitals(env):
    s, cloud, root, _ = env
    cloud.put("Garden/Ideas/plan.txt", b"cloud")
    s.run()
    (root / "Garden").rename(root / "GARDEN")
    assert not de.unsynced_local_dirs(root, None, ["Garden/Ideas"])


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive paths")
def test_local_recasing_does_not_stop_uploads_in_a_chosen_folder(env):
    s, cloud, root, _ = env
    cloud.put("Garden/Ideas/plan.txt", b"cloud")
    s.folders = ["Garden/Ideas"]
    s.run()
    (root / "Garden").rename(root / "GARDEN")
    write(root, "GARDEN/Ideas/details.txt", b"new")
    s.run()
    assert "Garden/Ideas/details.txt" in cloud.items
    assert "Garden/Ideas/plan.txt" in cloud.items and not cloud.trashed


def test_case_change_in_icloud_does_not_delete_a_selected_pc_folder(env):
    s, cloud, root, recycled = env
    cloud.put("Garden/Ideas/plan.txt", b"cloud")
    s.folders = ["Garden/Ideas"]
    s.run()
    cloud._relocate("Garden", "GARDEN")
    assert s.run().errors
    assert not recycled and (root / "Garden/Ideas/plan.txt").is_file()
    assert not cloud.trashed and not cloud.uploads
    s.folders = ["GARDEN/Ideas"]
    assert not s.run().errors
    assert not recycled and not cloud.trashed and not cloud.uploads


def test_one_of_two_cloud_spellings_is_explicitly_selected(env):
    s, cloud, root, recycled = env
    cloud.put("Garden/first.txt", b"one")
    cloud.put("garden/second.txt", b"two")
    s.folders = ["garden"]
    s.run()
    assert (root / "garden/second.txt").is_file()
    assert not (root / "garden/first.txt").exists()
    assert not recycled and not cloud.trashed


def test_a_symbolic_file_is_not_a_new_drive_upload(env, monkeypatch):
    import stat

    s, _, root, _ = env
    regular = write(root, "regular.txt", b"here")
    link = write(root, "link.txt", b"placeholder")
    original = os.lstat

    def lstat(path, *args, **kwargs):
        if path == link:
            return SimpleNamespace(st_mode=stat.S_IFLNK)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)
    assert set(s.scan_local()) == {regular.name}
    assert link.name in s.unreadable


@pytest.mark.skipif(os.name != "nt", reason="Windows folder junctions")
def test_a_junction_is_not_a_deselected_folder(env, tmp_path, monkeypatch):
    import _winapi

    s, cloud, root, _ = env
    cloud.put("Garden", None)
    s.run()
    (root / "Garden").rmdir()
    other = tmp_path / "Other"
    other.mkdir()
    _winapi.CreateJunction(str(other), str(root / "Garden"))
    recycled = []
    monkeypatch.setattr(s, "_trash_local", recycled.append)
    deselect(s)
    assert not recycled
    assert "Garden" not in de.unsynced_local_dirs(root, None, [])


@pytest.mark.skipif(os.name != "nt", reason="Windows folder junctions")
def test_nested_junction_never_recycles_another_synced_file(env, monkeypatch):
    import _winapi

    s, cloud, root, _ = env
    cloud.put("Garden/Year/a.txt", b"same")
    cloud.put("Keep/a.txt", b"same")
    s.run()
    (root / "Garden/Year/a.txt").unlink()
    (root / "Garden/Year").rmdir()
    _winapi.CreateJunction(str(root / "Keep"), str(root / "Garden/Year"))
    write(root, "Garden/draft.txt", b"personal")
    recycled = []
    monkeypatch.setattr(s, "_trash_local", recycled.append)
    deselect(s, ["Keep"])
    assert not recycled and (root / "Keep/a.txt").is_file()


@pytest.mark.skipif(os.name != "nt", reason="Windows folder junctions")
def test_a_quick_scan_below_a_junction_does_not_follow_it(env):
    import _winapi

    s, cloud, root, _ = env
    cloud.put("Keep/Year/a.txt", b"personal")
    s.run()
    _winapi.CreateJunction(str(root / "Keep"), str(root / "Garden"))
    assert not s.scan_dirs(["Garden/Year"])
    assert "Garden/Year" in s.unreadable
