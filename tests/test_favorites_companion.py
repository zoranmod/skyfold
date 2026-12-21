"""No real user profile, device, browser or network."""
from __future__ import annotations

import os

import pytest
from cryptography.exceptions import InvalidTag

from experiments.bookmarks import favorites_companion as client, mac_receiver as receiver
from skyfold import favorites_wire as wire


def link(i):
    return {"title": "Repeated", "url": f"https://example.invalid/{i}?a=1&b=2"}


def bar():
    rows = [link(i) for i in range(41)]
    for i, count in enumerate((9, 4, 2)):
        rows.insert(i * 4 + 6, dict(title=f"Group {i}", children=[link(50 + 10*i + j) for j in range(count)]))
    return rows


@pytest.fixture
def pair(tmp_path, monkeypatch):
    folder = tmp_path / "receiver"
    folder.mkdir()
    key = os.urandom(32)
    (folder / "key").write_bytes(key)
    packet = tmp_path / wire.filename(key)
    actual, attempts = bar(), []

    def publish(revision, tree):
        packet.write_bytes(wire.seal(key, revision, tree))

    def receive(apply=False, *, assist=False):
        return client.sync_once(folder, tmp_path, receiver, apply=apply, assist=assist)

    def drag(change, prior):
        assert (folder / "pending").exists()
        assert wire.unseal(key, (folder / "before.sff").read_bytes())[1] == prior
        attempts.append(change)
        actual.insert(change.position - 1, dict(title=change.title, url=change.address))
        return True

    monkeypatch.setattr(receiver, "read_favorites", lambda: actual.copy())
    monkeypatch.setattr(receiver, "_offer_drag", drag)
    return folder, actual, attempts, packet, publish, receive


def test_full_ordered_handoff_does_not_collapse_equal_titles(pair):
    folder, actual, attempts, packet, publish, receive = pair
    assert receive() == "waiting"
    publish(1, bar())
    assert b"example.invalid" not in packet.read_bytes()
    assert wire.validate(actual) == 56
    assert receive() == "matched"
    new = bar()
    new.insert(3, link(99))
    publish(2, new)
    assert receive() == "ready"
    assert not attempts
    assert receive(True) == "applied"
    assert receive(True) == "matched"
    assert len(attempts) == 1 and actual == new
    assert not (folder / "pending").exists()


def test_missing_initial_fourth_not_silently_adopted(pair):
    folder, actual, attempts, _, publish, receive = pair
    actual.pop(3)
    publish(1, bar())
    assert receive(True) == "review"
    assert not attempts and not (folder / "confirmed.sff").exists()


def test_stale_fork_and_tamper(pair):
    _, _, attempts, packet, publish, receive = pair
    publish(9, bar())
    assert receive() == "matched"
    publish(8, bar())
    assert receive(True) == "stale"
    publish(9, bar() + [link(99)])
    assert receive(True) == "stale"
    damaged = bytearray(packet.read_bytes())
    damaged[-1] ^= 1
    packet.write_bytes(damaged)
    with pytest.raises(InvalidTag):
        receive(True)
    assert not attempts


def test_persist_before_attempt_never_replay_lost_reply(pair, monkeypatch):
    folder, actual, attempts, _, publish, receive = pair
    publish(1, bar())
    assert receive() == "matched"
    publish(2, bar() + [link(99)])
    def interrupted(*args):
        assert (folder / "pending").exists()
        attempts.append(1)
        raise OSError
    monkeypatch.setattr(receiver, "_offer_drag", interrupted)
    assert receive(True) == receive(True) == "uncertain"
    assert attempts == [1]
    actual.append(link(99))
    assert receive() == "matched"
    assert not (folder / "pending").exists()


def test_no_edit_overwrite_or_delete(pair):
    _, actual, attempts, _, publish, receive = pair
    publish(1, bar())
    assert receive() == "matched"
    publish(2, bar()[1:])
    assert receive(True) == "review"
    publish(3, bar() + [link(99)])
    actual[0]["title"] = "Local change"
    assert receive(True) == "changed"
    assert not attempts


def test_automatic_assistant_offers_a_revision_once(pair, monkeypatch):
    folder, actual, attempts, _, publish, receive = pair
    publish(1, bar())
    assert receive(assist=True) == "matched"
    publish(2, bar() + [link(99)])
    def decline(change, previous):
        attempts.append(change)
        return False
    monkeypatch.setattr(receiver, "_offer_drag", decline)
    assert receive(assist=True) == "cancelled"
    assert not (folder / "pending").exists()
    assert receive(assist=True) == "declined"
    assert len(attempts) == 1 and actual == bar()
    assert receive(apply=True) == "cancelled"
    assert len(attempts) == 2


@pytest.mark.parametrize("bad", [[], [{"title": "abc", "url": "file:///fake"}],
                                 [{"title": "abc", "url": "javascript:void(0)"}],
                                 [{"title": "X", "url": "https://user:pw@example.invalid/"}],
                                 [{"title": "X", "url": "https://example.invalid/", "children": []}]])
def test_wire_rejects_invalid_snapshots(bad):
    with pytest.raises(ValueError):
        wire.seal(os.urandom(32), 1, bad)
