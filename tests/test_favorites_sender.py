"""PC Favorites publishing using only synthetic, explicitly selected profiles."""
import json
import secrets
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import auth, bookmark_store as store, config, favorites_sender as sender, favorites_wire as wire


def write(path, title="Local favorite"):
    def link(key, host):
        return dict(type="url", id=key, name=title, url=f"https://{host}.example.invalid/")

    tree = dict(type="folder", id="1", name="Bar", children=[
        link("8", "one"), dict(id="4", name="Folder", type="folder", children=[link("6", "two")])])
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(json.dumps(dict(roots=dict(bookmark_bar=tree), version=1)).encode())


@pytest.fixture
def pc(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    local = tmp_path / "BrowserData"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    account = "pc@example.invalid"
    profile = local / "Microsoft/Edge/User Data/Profile 2/Bookmarks"
    write(profile)
    drive = tmp_path / "Drive"
    drive.mkdir()
    settings = config.Settings(apple_id=account, bookmarks_enabled=True, drive_enabled=True, drive_dir=str(drive))
    settings.save()
    owner = store.active_owner(account)
    code = secrets.token_urlsafe(32)
    key = wire.pairing_key(code)
    packet = drive / wire.filename(key)
    return SimpleNamespace(owner=owner, code=code, key=key, profile=profile, drive=drive, packet=packet,
                           account=account, settings=settings, connect=lambda: sender.configure(owner, profile, code),
                           send=lambda: sender.publish(account, lambda: False))


def test_no_pairing_is_a_cheap_noop(monkeypatch):
    monkeypatch.setattr(config.Settings, "load", lambda **kw: pytest.fail("unexpected settings read"))
    sender.publish("pc@example.invalid", lambda: False)
    assert sender.status("unused") == dict(enabled=False, count=0, profile="")
    sender.revoke()


def test_ordered_handoff_encrypted_owner_bound_and_changes_only(pc, monkeypatch):
    assert pc.connect() == 2
    assert sender.status(pc.owner) == dict(enabled=True, count=2, profile="Edge · Profile 2")
    original = pc.packet.read_bytes()
    assert list(pc.drive.iterdir()) == [pc.packet]
    for value in (pc.code, str(pc.profile), pc.account, "Local favorite", "one.example.invalid"):
        assert value.encode() not in original and value.encode() not in sender._raw()
    revision, tree = wire.unseal(pc.key, original)
    assert tree == [{"title": "Local favorite", "url": "https://one.example.invalid/"},
                    {"title": "Folder", "children": [
                        {"title": "Local favorite", "url": "https://two.example.invalid/"}]}]
    pc.send()
    assert pc.packet.read_bytes() == original
    write(pc.profile, "Updated")
    monkeypatch.setattr(sender.time, "time_ns", lambda: 1)
    pc.send()
    newer, modified = wire.unseal(pc.key, pc.packet.read_bytes())
    assert newer > revision and modified[0]["title"] == "Updated"


@pytest.mark.parametrize("condition", ["selective", "disabled", "bookmarks", "account", "epoch",
                                       "drive", "drive_replaced", "profile_replaced", "wrong_account"])
def test_pause_when_context_changes(pc, condition):
    pc.connect()
    original = pc.packet.read_bytes()
    write(pc.profile, "Updated")
    if condition == "selective":
        pc.settings.drive_folders = ["Only this folder"]
    elif condition == "disabled":
        pc.settings.drive_enabled = False
    elif condition == "bookmarks":
        pc.settings.bookmarks_enabled = False
    elif condition == "account":
        pc.settings.apple_id = "changed@example.invalid"
    elif condition == "epoch":
        store._epoch().unlink()
    elif condition == "drive":
        new_drive = pc.drive.with_name("New")
        new_drive.mkdir()
        pc.settings.drive_dir = str(new_drive)
    elif condition == "drive_replaced":
        pc.drive.rename(pc.drive.with_name("Old"))
        pc.drive.mkdir()
        pc.packet.write_bytes(original)
    elif condition == "profile_replaced":
        pc.profile.parent.rename(pc.profile.parent.with_name("Old"))
        write(pc.profile, "Unrelated profile")
    pc.settings.save()
    with pytest.raises((ValueError, PermissionError)):
        sender.publish("wrong" if condition == "wrong_account" else pc.account, lambda: False)
    assert pc.packet.read_bytes() == original


def test_disconnect_and_retire_leave_drive_alone(pc):
    pc.connect()
    original = pc.packet.read_bytes()
    with pytest.raises(ValueError):
        sender.disconnect("wrong")
    assert sender.status(pc.owner)["enabled"]
    sender.disconnect(pc.owner)
    assert not sender.status(pc.owner)["enabled"]
    with pytest.raises(ValueError):
        pc.connect()  # Cannot adopt old packet with the same code.
    sender.configure(pc.owner, pc.profile, secrets.token_urlsafe(32))
    store.retire()
    assert sender._raw() is None and pc.packet.read_bytes() == original
    assert len(list(pc.drive.iterdir())) == 2


@pytest.mark.parametrize("existing", ["unknown", "missing", "changed", "rollback", "reparse"])
def test_never_overwrite_unrecognized_or_missing_packet(pc, existing, monkeypatch):
    if existing != "unknown":
        pc.connect()
    if existing in ("unknown", "changed"):
        pc.packet.write_bytes(b"other file")
    elif existing == "missing":
        pc.packet.unlink()
    elif existing == "rollback":
        old = pc.packet.read_bytes()
        write(pc.profile, "Newer")
        pc.send()
        pc.packet.write_bytes(old)
    elif existing == "reparse":
        lstat = Path.lstat

        def redirected(path):
            if path == pc.packet:
                return SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return lstat(path)

        monkeypatch.setattr(Path, "lstat", redirected)
    write(pc.profile, "Edited")
    before = pc.packet.read_bytes() if pc.packet.exists() else None
    with pytest.raises(ValueError):
        pc.connect() if existing == "unknown" else pc.send()
    assert (pc.packet.read_bytes() if pc.packet.exists() else None) == before


def test_stop_or_disconnect_during_read_cannot_publish(pc, monkeypatch):
    pc.connect()
    before = pc.packet.read_bytes()
    write(pc.profile, "Updated")
    old = sender.source.read_bar

    def read_then_disconnect(*args, **kwargs):
        result = old(*args, **kwargs)
        sender.disconnect(pc.owner)
        return result

    calls = iter([False, False, False, True])
    sender.publish(pc.account, lambda: next(calls))
    assert pc.packet.read_bytes() == before
    monkeypatch.setattr(sender.source, "read_bar", read_then_disconnect)
    with pytest.raises(ValueError):
        pc.send()
    assert pc.packet.read_bytes() == before and sender._raw() is None
    assert list(pc.drive.iterdir()) == [pc.packet]


@pytest.mark.parametrize("initial", [True, False])
def test_failed_replace_rolls_back_and_next_pass_retries(pc, monkeypatch, initial):
    if not initial:
        pc.connect()
        write(pc.profile, "Updated")
    raw = sender._raw()
    original = sender._install

    def fail(temp, path, *, new):
        if path == pc.packet:
            raise PermissionError
        return original(temp, path, new=new)

    with monkeypatch.context() as patch:
        patch.setattr(sender, "_install", fail)
        with pytest.raises(PermissionError):
            pc.connect() if initial else pc.send()
    assert sender._raw() == raw and not list(pc.drive.glob("*.tmp"))
    pc.connect() if initial else pc.send()
    _, tree = wire.unseal(pc.key, pc.packet.read_bytes())
    assert tree[0]["title"] == ("Local favorite" if initial else "Updated")


def test_crash_after_packet_commit_recovers_without_republication(pc, monkeypatch):
    pc.connect()
    write(pc.profile, "Updated")
    original = sender._save

    def fail_final(raw, **kwargs):
        if "pending" not in store.unpack(raw, pc.owner):
            raise OSError("No space")
        return original(raw, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(sender, "_save", fail_final)
        with pytest.raises(OSError):
            pc.send()
    delivered = pc.packet.read_bytes()
    assert wire.unseal(pc.key, delivered)[1][0]["title"] == "Updated"
    pc.send()
    assert pc.packet.read_bytes() == delivered
    assert "pending" not in store.unpack(sender._raw(), pc.owner)


@pytest.mark.parametrize("event", ["account", "replacement", "disconnect"])
def test_recheck_after_staging_packet(pc, monkeypatch, event):
    pc.connect()
    previous = pc.packet.read_bytes()
    write(pc.profile, "Updated")
    save = sender._save

    def switched(raw, **kwargs):
        save(raw, **kwargs)
        if "pending" in store.unpack(raw, pc.owner):
            if event == "account":
                pc.settings.apple_id = "other@example.invalid"
                pc.settings.save()
            elif event == "replacement":
                pc.packet.write_bytes(b"external")
            else:
                sender.disconnect(pc.owner)

    monkeypatch.setattr(sender, "_save", switched)
    with pytest.raises((ValueError, PermissionError)):
        pc.send()
    assert pc.packet.read_bytes() == (b"external" if event == "replacement" else previous)
    assert (sender._raw() is None) == (event == "disconnect")
    assert not list(pc.drive.glob("*.tmp"))
