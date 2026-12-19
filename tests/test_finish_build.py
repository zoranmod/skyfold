"""Only the program is replaced by a local build, never a copy's settings or documents."""

import os
from pathlib import Path

import pytest

from tools_finish_build import finish_build


@pytest.fixture()
def copies(tmp_path):
    dist = tmp_path / "a folder [test]" / "dist"
    stage = dist / (".skyfold-build-" + "b" * 32)
    app = dist / "Skyfold"
    fresh = stage / "Skyfold"
    for folder, data in ((app, b"before"), (fresh, b"new")):
        (folder / "_internal").mkdir(parents=True)
        (folder / "_internal" / "test.dll").write_bytes(data)
        (folder / "Skyfold.exe").write_bytes(data)
    (app / "data").mkdir()
    (app / "data" / "settings.json").write_bytes(b"synthetic settings")
    (app / "local.txt").write_bytes(b"only on this PC")
    return dist, stage, app


def check_copy(app, expected):
    assert (app / "data" / "settings.json").read_bytes() == b"synthetic settings"
    assert (app / "local.txt").read_bytes() == b"only on this PC"
    assert (app / "Skyfold.exe").read_bytes() == expected
    assert (app / "_internal" / "test.dll").read_bytes() == expected


def test_build_never_moves_settings_or_imports_a_backup(copies):
    dist, stage, app = copies
    backup = dist / "data-backup"
    backup.mkdir()
    (backup / "other.json").write_bytes(b"another checkout")
    before = (app / "data").stat().st_ino
    finish_build(dist, stage.name)
    check_copy(app, b"new")
    assert (app / "data").stat().st_ino == before
    assert not stage.exists() and (backup / "other.json").read_bytes() == b"another checkout"


@pytest.mark.parametrize("step", range(1, 5))
def test_locked_program_entry_preserves_the_previous_build(copies, step, monkeypatch):
    dist, stage, app = copies
    original = Path.rename
    calls = []

    def rename(path, target):
        assert (app / "data" / "settings.json").read_bytes() == b"synthetic settings"
        calls.append(path)
        if len(calls) == step:
            raise PermissionError("synthetic locked file")
        return original(path, target)

    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(PermissionError):
        finish_build(dist, stage.name)
    check_copy(app, b"before")


def test_partial_package_and_preexisting_backup_are_not_used(copies):
    dist, stage, app = copies
    previous = stage / "previous"
    previous.mkdir()
    with pytest.raises(FileExistsError):
        finish_build(dist, stage.name)
    (stage / "Skyfold" / "Skyfold.exe").unlink()
    with pytest.raises(ValueError):
        finish_build(dist, stage.name)
    check_copy(app, b"before")


@pytest.mark.skipif(os.name != "nt", reason="Windows folder junctions")
def test_local_build_refuses_a_redirected_destination(copies, tmp_path):
    import _winapi

    dist, stage, app = copies
    elsewhere = tmp_path / "other"
    app.rename(elsewhere)
    _winapi.CreateJunction(str(elsewhere), str(app))
    with pytest.raises(ValueError):
        finish_build(dist, stage.name)
    check_copy(elsewhere, b"before")


def test_build_script_targets_a_fresh_stage_instead_of_the_running_copy():
    text = (Path(__file__).resolve().parents[1] / "build.ps1").read_text(encoding="utf-8")
    assert "--distpath $stage" in text and "tools_finish_build.py $stageName" in text
    assert "$parked" not in text and "Move-Item $data" not in text
