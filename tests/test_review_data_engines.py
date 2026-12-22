"""Findings of the independent data-engine review. Synthetic data only, no network."""
import os

from tests.test_drive import FakeDrive, env, write  # noqa: F401


def _files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and not p.name.startswith(".skyfold")}


def _uploaded_then_folder_renamed_and_edited_elsewhere(env):
    """A file sent from this PC whose iCloud version tag isn't taken yet; then, on another device, its
    folder is renamed and the file is edited without changing its size."""
    s, d, root, _ = env
    d.put("Work/other.txt", b"other")
    s.run()
    s.run()
    write(root, "Work/plan.txt", b"old-synced")
    s.run()  # uploaded; the next pass would take iCloud's tag
    assert d.items["Work/plan.txt"]["data"] == b"old-synced"
    d._relocate("Work", "Projects")
    d.put("Projects/plan.txt", b"NEW-ON-MAC")  # the same size
    binned = []
    real = d.trash

    def trash(item):
        binned.extend(it["data"] for p, it in d.items.items() if p == item.path and it["data"])
        real(item)

    d.trash = trash
    return s, d, root, binned


def test_an_edit_elsewhere_comes_down_after_its_folder_was_renamed_in_icloud(env):  # noqa: F811
    s, d, root, binned = _uploaded_then_folder_renamed_and_edited_elsewhere(env)
    for _ in range(3):
        s.run()
    assert d.items["Projects/plan.txt"]["data"] == b"NEW-ON-MAC" and binned == []
    assert b"NEW-ON-MAC" in _files(root).values()  # (not: the PC keeps the old text for good)


def test_an_edit_elsewhere_is_not_deleted_with_a_file_moved_on_this_pc(env):  # noqa: F811
    s, d, root, binned = _uploaded_then_folder_renamed_and_edited_elsewhere(env)
    os.rename(root / "Work/plan.txt", root / "plan.txt")  # moved out of the folder on this PC meanwhile
    for _ in range(4):
        s.run()
    assert binned == []
    assert b"NEW-ON-MAC" in {it["data"] for it in d.items.values()} | set(_files(root).values())


import pytest  # noqa: E402


def _folder(env, count):  # noqa: F811
    s, d, root, recycled = env
    s.delete_threshold = 5
    for n in range(count):
        d.put(f"docs/f{n}.txt", b"data" + b"x" * n)  # (every file its own size, as real ones mostly have)
    d.put("top.txt", b"t")
    s.run()
    s.run()
    return s, d, root, recycled


@pytest.mark.parametrize("count", [2, 12])
@pytest.mark.parametrize("change", ["new file", "edit", "delete"])
def test_a_folder_renamed_in_icloud_in_letter_case_only_is_not_deleted(env, count, change):  # noqa: F811
    """Renamed docs -> Docs on a Mac, with one more change in it before this PC synced: the folder went to
    the Recycle Bin whole (no question, however many files) and its files were then deleted in iCloud."""
    s, d, root, recycled = _folder(env, count)
    d._relocate("docs", "Docs")
    if change == "new file":
        d.put("Docs/new.txt", b"new")
    elif change == "edit":
        d.put("Docs/f0.txt", b"edited on the Mac")
    else:
        del d.items["Docs/f1.txt"]
    want = {p: it["data"] for p, it in d.items.items() if not it["dir"]}
    for _ in range(4):
        r = s.run()
        assert not r.pending_to_cloud and not r.pending_to_pc
    assert {p: it["data"] for p, it in d.items.items() if not it["dir"]} == want and d.trashed == []
    assert _files(root) == want and sorted(os.listdir(root / "Docs")) == sorted(p[5:] for p in want if "/" in p)
    assert "Docs" in os.listdir(root)
    assert [p for p in recycled if "previous version" not in p] == (["Docs/f1.txt"] if change == "delete" else [])


def test_a_folder_renamed_in_letter_case_while_a_file_in_it_is_open(env, monkeypatch):  # noqa: F811
    s, d, root, recycled = _folder(env, 3)
    d._relocate("docs", "Docs")
    d.put("Docs/new.txt", b"new")
    real = os.rename

    def busy(src, dst, *a, **k):
        if str(src).lower().endswith("docs"):
            raise PermissionError(13, "in use")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(os, "rename", busy)
    for _ in range(3):
        s.run()
    assert recycled == [] and d.trashed == [] and len(_files(root)) == 4  # nothing decided; tried again
    monkeypatch.setattr(os, "rename", real)
    for _ in range(3):
        s.run()
    assert recycled == [] and d.trashed == [] and "Docs" in os.listdir(root)
    assert _files(root) == {p: it["data"] for p, it in d.items.items() if not it["dir"]}


@pytest.mark.parametrize("change", ["new file", "edit", "delete", "new in iCloud", "edit in iCloud"])
def test_a_folder_renamed_on_this_pc_in_letter_case_only_stays_one_folder(env, change):  # noqa: F811
    """Renamed docs -> Docs on this PC, with one more change before the next pass: iCloud got a second
    folder "Docs" next to "docs", and the old one was then left alone for good."""
    s, d, root, _ = _folder(env, 3)
    os.rename(root / "docs", root / "Docs")
    if change == "new file":
        write(root, "Docs/new.txt", b"new")
    elif change == "edit":
        write(root, "Docs/f0.txt", b"edited here", age=30)
    elif change == "delete":
        (root / "Docs/f1.txt").unlink()
    elif change == "new in iCloud":
        d.put("docs/c.txt", b"new on the Mac")
    else:
        d.put("docs/f0.txt", b"edited on the Mac")
    for _ in range(5):
        s.run()
    cloud = {p: it["data"] for p, it in d.items.items() if not it["dir"]}
    assert "docs" not in d.items and "Docs" in d.items and cloud == _files(root)
    assert len(cloud) == {"new file": 5, "delete": 3, "new in iCloud": 5}.get(change, 4)
    assert (b"edited here" in cloud.values()) == (change == "edit")
    assert (b"edited on the Mac" in cloud.values()) == (change == "edit in iCloud")


@pytest.mark.parametrize("where", ["on this PC", "in iCloud"])
def test_an_edit_still_to_be_sent_survives_a_letter_case_rename_of_its_folder(env, where):  # noqa: F811
    s, d, root, recycled = _folder(env, 3)
    write(root, "docs/f0.txt", b"edited here, not sent yet", age=30)
    sending = d.upload

    def cut_off(*args, **kwargs):
        raise ConnectionError("dropped")

    d.upload = cut_off  # the version it replaces is already in iCloud's Recently Deleted
    s.run()
    d.upload = sending
    assert "docs/f0.txt" not in d.items and s.state.all()["docs/f0.txt"].pending
    if where == "on this PC":
        os.rename(root / "docs", root / "Docs")
    else:
        d._relocate("docs", "Docs")
    for _ in range(4):
        s.run()
    assert recycled == [] and (root / "Docs/f0.txt").read_bytes() == b"edited here, not sent yet"
    assert d.items["Docs/f0.txt"]["data"] == b"edited here, not sent yet" and "docs" not in d.items
