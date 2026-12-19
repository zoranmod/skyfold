"""A smaller group is still part of the deletion question the user already saw."""

from types import SimpleNamespace

import pytest

from skyfold import drive_engine as de
from skyfold.worker import SyncWorker
from tests.test_drive import env  # noqa: F401


def ask(env, side):
    s, cloud, root, _ = env
    s.delete_threshold = 1
    for name in ("a", "b"):
        cloud.put(name, name.encode())
    s.run()
    removed = {}
    for name in ("a", "b"):
        if side == "cloud":
            (root / name).rename(root.parent / name)
        else:
            removed[name] = cloud.items.pop(name)
    assert set(getattr(s.run(), "pending_to_" + side)) == {"a", "b"}
    if side == "cloud":
        (root.parent / "b").rename(root / "b")
    else:
        cloud.items["b"] = removed["b"]


@pytest.mark.parametrize("side", ["cloud", "pc"])
def test_restart_holds_the_last_item_until_a_new_answer(env, tmp_path, side):
    s, cloud, root, recycled = env
    ask(env, side)
    s.approve(["a", "b"], side)  # never persist an approval, only a need to ask
    again = de.DriveSyncer(de.DriveState(tmp_path / "d.db"), cloud, root, 1)
    res = again.run()
    assert not recycled and not cloud.trashed
    assert getattr(res, "pending_to_" + side) == ["a"]
    assert again.approve(["a"], side) == ["a"]
    again.run()
    assert (cloud.trashed if side == "cloud" else recycled) == ["a"]
    assert "b" in cloud.items and (root / "b").is_file()
    assert not again.state.get_meta(de.PENDING_QUESTIONS)


@pytest.mark.parametrize("side", ["cloud", "pc"])
def test_a_temporary_disk_error_does_not_answer_a_question(env, monkeypatch, side):
    s, cloud, root, recycled = env
    ask(env, side)
    scan = s.scan_local

    def partial():
        files = scan()
        s.unreadable.add("a")
        files.pop("a", None)
        return files

    with monkeypatch.context() as m:
        m.setattr(s, "scan_local", partial)
        s.run()
    assert getattr(s.run(), "pending_to_" + side) == ["a"]
    assert not recycled and not cloud.trashed


def test_an_open_dialog_cannot_answer_another_session_question(env):
    s, cloud, root, _ = env
    ask(env, "cloud")
    shown = s.side_gen["cloud"]
    (root / "b").unlink()
    again = de.DriveSyncer(s.state, cloud, root, 1)
    assert set(again.run().pending_to_cloud) == {"a", "b"}
    assert not again.approve(["a", "b"], "cloud", shown)
    again.run()
    assert not cloud.trashed


@pytest.mark.parametrize("decision", ["reject:to_pc", "reject:to_cloud"])
def test_stale_keep_answer_cannot_forget_an_unrelated_synced_file(env, decision):
    s, cloud, root, _ = env
    ask(env, "cloud")
    pending = SimpleNamespace(to_pc=[], to_cloud=["a"])
    worker = SimpleNamespace(_pending=None, _drive_pending=pending, drive=s, drive_state=s.state,
                             pendingChanged=SimpleNamespace(emit=lambda *_: None), _kick_drive=lambda **_kw: None)
    SyncWorker.resolve_pending(worker, decision, ["b"])
    assert "b" in s.state.all() and worker._drive_pending is pending


def test_temporary_ownership_never_crosses_a_switch_to_another_root(env, tmp_path):
    s, cloud, root, _ = env
    s.run()
    other = tmp_path / "Other"
    other.mkdir()
    private = de.TMP_PREFIX + "sample"
    s.state.set_meta("tmp:" + private, "1")
    (other / private).write_bytes(b"the other folder's file")
    again = de.DriveSyncer(s.state, cloud, other, 3)
    again.run()
    assert (other / private).read_bytes() == b"the other folder's file"
    assert not s.state.get_meta("tmp:" + private)
