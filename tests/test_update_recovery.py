"""Only synthetic packages. Nothing is installed or fetched."""

import hashlib
from pathlib import Path
import threading
import zipfile
from types import SimpleNamespace

import pytest

from skyfold import app, provenance, restart, updater as up
from skyfold.ui import dialogs
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401
from tests.test_review37_codex_probes import offline_release, package
from tests.test_update_ui import _wait
from tests.test_updater import build_zip, fake_get, rel, release_json


def unpack(tmp_path, z, **kwargs):
    return up.download(rel(), tmp_path, get=fake_get(z, hashlib.sha256(z).hexdigest()), **kwargs)


def test_cancel_during_the_last_extraction_does_not_leave_a_build(tmp_path, monkeypatch):
    extract = zipfile.ZipFile.extract
    cancelled = threading.Event()

    def stop(self, member, *args, **kw):
        out = extract(self, member, *args, **kw)
        if member.filename.endswith("lib.dll"):
            cancelled.set()
        return out

    monkeypatch.setattr(zipfile.ZipFile, "extract", stop)
    with pytest.raises(up.UpdateError, match="cancelled"):
        unpack(tmp_path, package(), cancelled=cancelled.is_set)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("scenario", ["cancel", "timeout", "failed", "cancel_timeout"])
def test_uninstalled_stages_are_released(qapp, tmp_path, monkeypatch, scenario):
    new = offline_release(tmp_path)
    stage = new.parent.parent
    other = tmp_path / (up.STAGE + "-old")
    other.mkdir()
    (other / "keep.txt").write_bytes(b"unrelated")
    monkeypatch.setattr(app, "UPDATE_WAIT", 0)
    monkeypatch.setattr(app, "warn", lambda *args: None)
    launches, messages = [], []

    def launch(path):
        launches.append(path)
        raise PermissionError("made-up failure")

    monkeypatch.setattr(up, "start_install", launch)
    w = SimpleNamespace(working=lambda: "timeout" in scenario, cancel=lambda: None, _closing=False)
    dialog = SimpleNamespace(_cancel="cancel" in scenario, install_failed=messages.append)
    app.Controller._install_update(SimpleNamespace(worker=w), dialog, new)
    _wait(qapp, lambda: not stage.exists(), 1)
    assert not stage.exists()
    assert (other / "keep.txt").read_bytes() == b"unrelated"
    assert bool(launches) == (scenario == "failed")
    assert bool(messages) == ("cancel" not in scenario)


def test_later_while_the_download_result_waits_in_qt_releases_the_stage(qapp, tmp_path, monkeypatch):
    staged = offline_release(tmp_path)
    done = []
    monkeypatch.setattr(dialogs, "run_async", lambda fn, ready, fail: done.append(ready))
    dlg = dialogs.UpdateDialog(rel(), True)
    received = []
    dlg.ready.connect(received.append)
    dlg.go.click()
    dlg.reject()
    done[0](staged)
    _wait(qapp, lambda: not staged.parent.parent.exists(), 1)
    assert not received and not staged.parent.parent.exists()


def test_a_matching_folder_name_does_not_make_it_ours(qapp, tmp_path, monkeypatch):
    new = tmp_path / (up.STAGE + "-fake") / "unpacked" / "Skyfold"
    new.mkdir(parents=True)
    (new / "my.txt").write_bytes(b"local")
    app.Controller._install_update(SimpleNamespace(), SimpleNamespace(_cancel=True), new)
    assert (new / "my.txt").read_bytes() == b"local"


def test_bad_metadata_is_not_a_positive_latest_version_check(qapp, monkeypatch):
    messages = []
    monkeypatch.setattr(app.store, "packaged", lambda: False)
    monkeypatch.setattr(app, "warn", lambda *args: messages.append("warn"))
    monkeypatch.setattr(app, "inform", lambda *args: messages.append("success"))
    monkeypatch.setattr(dialogs, "run_async", lambda fn, ready, fail: ready(None))
    c = SimpleNamespace(flyout=SimpleNamespace(set_update=lambda _: None), _release=rel())
    app.Controller.check_updates(c, True)
    assert messages == ["warn"] and c._release is not None


def test_release_metadata_always_closes_the_response():
    closed = []
    result = up.latest_release(lambda url: SimpleNamespace(json=release_json, close=lambda: closed.append(url)))
    # (the list of releases since the installed one, read for the notes, is closed too)
    assert result.version and closed[0] == up.API and set(closed) <= {up.API, up.API.rsplit("/", 1)[0] + "?per_page=30"}


@pytest.mark.parametrize("name", ["Skyfold/_internal/./x", "Skyfold/_internal/log. ",
                                  "Skyfold/_internal/data:extra", "Skyfold/_internal/NUL.txt"])
def test_ambiguous_windows_names_are_rejected_before_writing(tmp_path, name, monkeypatch):
    monkeypatch.setattr(zipfile.ZipFile, "extract", lambda *a: pytest.fail("extraction began before validation"))
    z = build_zip({"Skyfold/Skyfold.exe": b"app", "Skyfold/_internal/lib.dll": b"test", name: b"example"})
    with pytest.raises(up.UpdateError, match="path"):
        unpack(tmp_path, z)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("truncated", [b"", b"\x81", b"\x01\xf0", b"\x04\x01", b"\x01\x00X\x00"])
def test_bad_attestation_blocks_are_refused_consistently(truncated):
    with pytest.raises(provenance.ProvenanceError):
        provenance.snappy_decompress(truncated)


def test_cancel_does_not_clean_a_replaced_directory(qapp, tmp_path):
    new = offline_release(tmp_path)
    stage = new.parent.parent
    stage.rename(tmp_path / "moved")
    stage.mkdir()
    (stage / "keep.txt").write_bytes(b"mine")
    up.discard(new)
    for thread in threading.enumerate():
        if thread.name == "Skyfold-update-cleanup":
            thread.join(1)
    assert (stage / "keep.txt").read_bytes() == b"mine"


def test_only_the_installer_can_clean_a_handed_over_download(tmp_path):
    new = offline_release(tmp_path)
    calls = []
    up.start_install(new, tmp_path, popen=lambda args, **kw: calls.append(args))
    assert Path(calls[0][7]).parent == new.parent.parent
    assert new not in up._prepared
    up.discard(new)
    assert (new / "Skyfold.exe").is_file()


def test_failure_to_launch_leaves_no_script(qapp, tmp_path):
    new = offline_release(tmp_path)

    def fail(*args, **kw):
        raise OSError("simulated")

    with pytest.raises(OSError, match="simulated"):
        up.start_install(new, tmp_path, popen=fail)
    assert not list(tmp_path.rglob("*.ps1"))
    up.discard(new)
    _wait(qapp, lambda: not new.parent.parent.exists(), 1)
    assert not new.parent.parent.exists()


def test_actual_space_is_checked_again_before_extract(tmp_path, monkeypatch):
    free = iter((1 << 30, 1))
    monkeypatch.setattr(up.shutil, "disk_usage", lambda _: SimpleNamespace(free=next(free)))
    with pytest.raises(up.UpdateError, match="disk space"):
        offline_release(tmp_path)
    assert not list(tmp_path.iterdir())


def test_download_status_recovers_after_failure(qapp, monkeypatch):
    tasks = []
    monkeypatch.setattr(dialogs, "run_async", lambda *args: tasks.append(args))
    dlg = dialogs.UpdateDialog(rel(), True)
    dlg.go.click()
    tasks[0][2]("test failure")
    assert dlg.status.objectName() == "ErrorText"
    dlg.go.click()
    assert dlg.status.objectName() == "Hint"
    dlg._progress.moved.emit(3, 4)
    qapp.processEvents()
    assert "75%" in dlg.status.text()
    dlg.reject()


def test_restart_quotes_a_script_path_with_spaces():
    command = restart.command(42, None, r"C:\Python\python.exe", r"C:\a path\o'neil\run.py")
    assert """'"C:\\a path\\o''neil\\run.py"'""" in command


def test_nested_rate_limit_is_not_lost():
    closed = []
    url = "https://tmaproduction.blob.core.windows.net/example"

    def get(address, **kw):
        if address == url:
            raise up.RateLimited("later")
        return SimpleNamespace(json=lambda: {"attestations": [{"bundle_url": url}]},
                               close=lambda: closed.append(address))

    with pytest.raises(up.RateLimited):
        provenance.verify("f" * 64, "1.0.0", get)
    assert len(closed) == 1


def test_large_bundle_stops_reading_then_tries_next(monkeypatch):
    url = "https://tmaproduction.blob.core.windows.net/example"
    seen, closed = [], []
    monkeypatch.setattr(provenance, "MAX_BUNDLE", 12)
    monkeypatch.setattr(provenance, "check_bundle", lambda value, *a: seen.append(value))

    def chunks(n):
        yield b"0123456789"
        yield b"0123456789"
        pytest.fail("continued reading oversized bundle")

    def get(address, **kw):
        if address == url:
            assert kw["stream"]
            return SimpleNamespace(iter_content=chunks, close=lambda: closed.append(address))
        return SimpleNamespace(json=lambda: {"attestations": [{"bundle_url": url}, {"bundle": {"ok": True}}]},
                               close=lambda: closed.append(address))

    provenance.verify("f" * 64, "1.0.0", get)
    assert seen == [{"ok": True}] and closed[-1] == url and len(closed) == 2


def test_bad_snappy_copies_and_large_lengths_are_rejected(monkeypatch):
    # A valid one-byte literal followed by an overlapping copy of four bytes.
    assert provenance.snappy_decompress(b"\x05\x00x\x01\x01") == b"xxxxx"
    monkeypatch.setattr(provenance, "MAX_BUNDLE", 8)
    for data in (b"\x09", b"\x05\x00x\x0e\x01", b"\x04\x00x\x01\x01"):
        with pytest.raises(provenance.ProvenanceError):
            provenance.snappy_decompress(data)
