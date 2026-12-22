"""Safari -> browser follow planner against a Safari that reports old copies again. Synthetic data only."""
import random

import pytest

from skyfold import bookmark_follow as follow
from tests.safari_replay import StaleClient, Zone

HOUR, DAY = 3600, 86400
store = follow.store


class Browser:
    def __init__(self):
        self.items, self.n = {}, 0

    def add(self, title, url, folder="root"):
        self.n += 1
        row = dict(id=str(self.n), stamp=f"s{self.n}", title=title, url=store.url_key(url), folder=folder, index=0)
        self.items[row["id"]] = row
        return dict(row)

    def snapshot(self):
        return dict(items=[dict(r) for r in self.items.values()])

    def apply(self, action):
        if action["kind"] == "delete":
            del self.items[action["before"]["id"]]
            return None
        self.items[action["after"]["id"]] = dict(action["after"])
        return dict(action["after"])

    def urls(self):
        return sorted(r["url"] for r in self.items.values())


def sync(zone, browser, state, *, own=(), log=None, **options):
    """One pass: carry changes, then copy new links the way Smart Sync does (unseen address only)."""
    safari = dict(identified=True, items=zone.links())
    result = follow.plan(state, safari, browser.snapshot(), zone.now, **options)
    for action in result["actions"]:
        if log is not None:
            log.append((zone.now, action, {store.url_key(r["url"]) for r in safari["items"]}))
        follow.acknowledge(state, action["pair"], browser.apply(action), zone.now)
    there = {r["url"] for r in browser.items.values()}
    for link in safari["items"]:
        key = store.url_key(link["url"])
        if link["id"] in state["pairs"] or link["id"] in result["old_copies"] or link["id"] in own or key in there:
            continue
        follow.pair(state, link, browser.add(link["title"], link["url"]))
        there.add(key)
    return result


def library(n=1, **stale):
    zone, browser, state = Zone(), Browser(), follow.start()
    names = [zone.create("iphone", f"Title {i}", f"https://example.com/{i}", "menu") for i in range(n)]
    client = StaleClient(zone, **stale) if stale else None
    sync(zone, browser, state)
    assert len(browser.items) == n
    return zone, browser, state, names, client


def reasons(result):
    return {reason for _, reason in result["held"]}


def test_a_rename_is_carried_once_it_settled_and_its_late_old_copy_is_not_copied():
    zone, browser, state, (name,), _ = library(delay=600)
    zone.update("iphone", name, title="Renamed")
    zone.advance(60)
    assert reasons(sync(zone, browser, state)) == {"settling"}
    assert [r["title"] for r in browser.items.values()] == ["Title 0"]
    zone.advance(60)
    assert [a["kind"] for a in sync(zone, browser, state)["actions"]] == ["update"]
    zone.advance(HOUR)  # the old title is back in Safari under a second identity
    assert sorted(r["title"] for r in zone.links()) == ["Renamed", "Title 0"]
    result = sync(zone, browser, state)
    assert len(result["old_copies"]) == 1 and not result["actions"]
    assert [r["title"] for r in browser.items.values()] == ["Renamed"]


def test_an_address_edit_is_carried_and_the_old_address_does_not_come_back_as_a_new_link():
    for delay in (0, 16, 111 * 60):
        zone, browser, state, (name,), _ = library(delay=delay)
        zone.update("iphone", name, url="https://example.com/moved")
        for _ in range(6):
            zone.advance(30 * 60)
            sync(zone, browser, state)
        assert len(zone.links()) == 2  # Safari has both; that is not Skyfold's to repair
        assert browser.urls() == ["https://example.com/moved"]
        assert len(sync(zone, browser, state)["old_copies"]) == 1


def test_an_old_copy_seen_before_the_edit_settled_is_still_not_a_new_link():
    zone, browser, state, (name,), _ = library(delay=0)
    zone.update("iphone", name, title="New", url="https://example.com/new")
    zone.advance(1)  # edit and old copy arrive in the same read
    result = sync(zone, browser, state)
    assert len(result["old_copies"]) == 1 and reasons(result) == {"settling"}
    assert browser.urls() == ["https://example.com/0"]
    zone.advance(1)
    sync(zone, browser, state)
    assert browser.urls() == ["https://example.com/new"]


def test_a_copy_the_user_changed_in_the_browser_is_released_and_left_alone():
    zone, browser, state, (name,), _ = library()
    browser.items["1"]["title"] = "Mine"
    zone.update("iphone", name, title="Renamed")
    for _ in range(3):
        zone.advance(HOUR)
        result = sync(zone, browser, state)
        assert not result["actions"]
    assert browser.items["1"]["title"] == "Mine" and state["pairs"][name]["status"] == "released"
    zone.delete("iphone", name)
    for _ in range(5):
        zone.advance(DAY)
        assert not sync(zone, browser, state)["actions"]
    assert len(browser.items) == 1


def test_a_removal_waits_for_the_quarantine_and_undo_keeps_the_restored_copy():
    zone, browser, state, names, _ = library(4)
    zone.delete("iphone", names[0])
    held = []
    for _ in range(3):
        zone.advance(4 * HOUR)
        held.append(sync(zone, browser, state))
    assert all(not r["actions"] and reasons(r) == {"waiting"} for r in held) and len(browser.items) == 4
    zone.advance(17 * HOUR)
    result = sync(zone, browser, state)
    assert [a["kind"] for a in result["actions"]] == ["delete"] and len(browser.items) == 3
    browser.items["1"] = dict(result["actions"][0]["before"])  # the store's Undo puts it back
    for _ in range(3):
        zone.advance(DAY)
        assert not sync(zone, browser, state)["actions"]
    assert len(browser.items) == 4


def test_a_bookmark_replaced_under_a_new_identity_is_not_a_removal():
    zone, browser, state, (name,), _ = library()
    zone.delete("mac", name)
    zone.create("mac", "Title 0", "https://example.com/0", "menu")
    for _ in range(5):
        zone.advance(DAY)
        result = sync(zone, browser, state)
        assert not result["actions"] and reasons(result) == {"address-still-in-safari"}
    assert browser.urls() == ["https://example.com/0"]


def test_a_removed_bookmark_that_a_client_reports_again_stays_in_the_browser_once():
    zone, browser, state, (name,), _ = library(delay=600, on_delete=True)
    zone.delete("iphone", name)
    for _ in range(8):
        zone.advance(8 * HOUR)
        result = sync(zone, browser, state)
        assert not result["actions"]
    assert len(zone.links()) == 1 and len(browser.items) == 1 and len(result["old_copies"]) == 1


def test_many_removals_at_once_remove_nothing():
    zone, browser, state, names, _ = library(8)
    for name in names[:4]:
        zone.delete("iphone", name)
    for _ in range(4):
        zone.advance(9 * HOUR)
        result = sync(zone, browser, state)
    assert not result["actions"] and reasons(result) == {"many-removed"} and len(browser.items) == 8


def test_removals_spread_over_a_day_count_together():
    zone, browser, state, names, _ = library(8)  # limit: two in 24 hours
    zone.delete("iphone", names[0])
    zone.delete("iphone", names[1])
    zone.advance(9 * HOUR)
    sync(zone, browser, state)
    zone.delete("iphone", names[2])
    for _ in range(3):
        zone.advance(9 * HOUR)
        sync(zone, browser, state)
    assert len(browser.items) == 6
    zone.advance(9 * HOUR)  # the third one's quarantine is over, nine hours after two removals
    assert reasons(sync(zone, browser, state)) == {"many-removed"} and len(browser.items) == 6
    zone.advance(16 * HOUR)
    sync(zone, browser, state)
    assert len(browser.items) == 5


def test_an_empty_or_unidentified_safari_read_removes_nothing():
    zone, browser, state, names, _ = library(3)
    for name in names:
        zone.delete("iphone", name)  # e.g. Safari switched off in iCloud
    for _ in range(6):
        zone.advance(DAY)
        result = sync(zone, browser, state)
        assert not result["actions"] and reasons(result) == {"safari-empty"}
    assert len(browser.items) == 3
    result = follow.plan(state, dict(identified=False, items=[]), browser.snapshot(), zone.now)
    assert result == dict(actions=[], held=[], old_copies=[])


def test_an_edit_onto_an_address_the_browser_already_holds_is_held():
    zone, browser, state, names, _ = library(2)
    browser.add("Own", "https://example.com/own")
    zone.update("iphone", names[0], url="https://example.com/own")
    for _ in range(3):
        zone.advance(HOUR)
        result = sync(zone, browser, state)
    assert not result["actions"] and reasons(result) == {"address-in-browser"}
    assert browser.urls().count("https://example.com/own") == 1


def test_an_unacknowledged_change_is_not_repeated_and_a_failed_one_releases_the_pair():
    zone, browser, state, (name,), _ = library()
    zone.update("iphone", name, title="Renamed")
    safari = dict(identified=True, items=zone.links())
    assert not follow.plan(state, safari, browser.snapshot(), 1)["actions"]
    assert len(follow.plan(state, safari, browser.snapshot(), 2)["actions"]) == 1
    for now in (3, 4):
        result = follow.plan(state, safari, browser.snapshot(), now)
        assert not result["actions"] and reasons(result) == {"pending"}
    follow.failed(state, name)
    assert follow.plan(state, safari, browser.snapshot(), 5) == dict(actions=[], held=[], old_copies=[])


def test_random_native_edits_with_a_replaying_client_never_duplicate_or_wrongly_remove():
    for seed in range(40):
        rng = random.Random(seed)
        zone, browser, state, names, client = library(12, delay=rng.choice((0, 16, 600, 7000, 90000)),
                                                      on_delete=rng.random() < 0.5)
        native, log, serial = set(names), [], 100
        for step in range(120):
            mine = [n for n in native if n in zone.live]
            roll = rng.random()
            if roll < 0.25 and mine:
                serial += 1
                zone.update("iphone", rng.choice(mine), title=f"Title {serial}")
            elif roll < 0.45 and mine:
                serial += 1
                zone.update("iphone", rng.choice(mine), url=f"https://example.com/{serial}")
            elif roll < 0.5 and mine:
                zone.delete("iphone", rng.choice(mine))
            elif roll < 0.6:
                serial += 1
                native.add(zone.create("iphone", f"Title {serial}", f"https://example.com/{serial}", "menu"))
            if rng.random() < 0.1:
                client.awake = not client.awake
            zone.advance(rng.choice((30, 900, 4 * HOUR, 9 * HOUR)))
            sync(zone, browser, state, log=log)
        # No browser bookmark was ever made for a record the replaying client created.
        assert set(state["pairs"]) <= native, seed
        assert len(browser.urls()) == len(set(browser.urls())), seed
        removed = [when for when, action, _ in log if action["kind"] == "delete"]
        for when, action, safari_urls in log:
            if action["kind"] == "delete":
                assert action["before"]["url"] not in safari_urls, seed
                assert sum(when - follow.QUARANTINE < other <= when for other in removed) <= follow.MAX_REMOVALS
        # Every native bookmark still in Safari and still followed is in the browser as Safari has it now
        # or as it settled last; no followed pair points at a missing browser row.
        for key, p in state["pairs"].items():
            if p["status"] == "live":
                assert tuple(p["browser"]) in {(r["id"], r["stamp"]) for r in browser.items.values()}, seed


# --- the same through the real organizer, its database and the extension's messages ---

from skyfold import bookmarks, organizer  # noqa: E402
from tests.test_bookmark_organizer import Browser as Extension, link, org  # noqa: E402,F401


class Setup:
    """Safari with two old links, one browser, Smart Sync with edits and deletions, and one link delivered."""

    def __init__(self, org, monkeypatch, follow=True):  # noqa: F811
        self.org, self.time, self.b = org, 1_800_000_000, Extension()
        monkeypatch.setattr(organizer.time, "time", lambda: self.time)
        self.rows = []
        self.b.sync([])
        self.safari = {str(n): (f"Old {n}", f"https://old{n}.invalid/") for n in range(2)}
        self.read()
        org.smart("safari", self.b.id, True, follow)
        self.safari["x"] = ("One", "https://one.invalid/")
        self.read()
        assert [a["kind"] for a in self.exchange()] == ["add"]

    def read(self, hours=0):
        self.time += hours * HOUR
        bookmarks.save_cache([bookmarks.Item(k, False, *v) for k, v in self.safari.items()],
                             apple_id="one@example.invalid")

    def exchange(self):
        """The browser checks in, makes what it is asked to, confirms and reports its new list."""
        ops, more = [], self.b.sync(self.rows)
        while more:  # (five at a time)
            ops += more
            self._make(more)
            more = self.b.sync(self.rows)
        return ops

    def _make(self, ops):
        for op in ops:
            assert "source_id" not in op and "safari_key" not in op
            if op["kind"] == "delete":
                self.rows = [r for r in self.rows if r["id"] != op["before"]["id"]]
                assert self.b.ack(op)["ok"]
                continue
            row = {k: v for k, v in op["after"].items() if k in ("id", "title", "url", "folder", "stamp", "index")}
            row["index"] = max(0, row["index"])
            if op["kind"] == "add":
                row.update(id=f"b{len(self.rows)}{self.time}", stamp="now")
            self.rows = [r for r in self.rows if r["id"] != row["id"]] + [row]
            assert self.b.ack(op, row)["ok"]


def test_safari_edit_and_deletion_reach_the_delivered_link_and_can_be_undone(org, monkeypatch):  # noqa: F811
    s = Setup(org, monkeypatch)
    assert org.snapshot()["follow"] == [[s.b.id, 0]]
    s.safari["x"] = ("Renamed", "https://two.invalid/")
    s.read(6)
    assert s.exchange() == []  # seen once
    s.read(6)
    assert [a["kind"] for a in s.exchange()] == ["update"]
    assert [(r["title"], r["url"]) for r in s.rows] == [("Renamed", "https://two.invalid/")]
    del s.safari["x"]
    for _ in range(4):
        s.read(6)
        assert s.exchange() == []
    s.read(6)
    assert [a["kind"] for a in s.exchange()] == ["delete"] and s.rows == []
    done = org.snapshot()["history"][0]
    assert done["kind"] == "delete" and done["undoable"]
    org.undo(done["token"])
    assert [a["kind"] for a in s.exchange()] == ["add"] and len(s.rows) == 1
    for _ in range(8):
        s.read(12)
        assert s.exchange() == [] and len(s.rows) == 1  # the user's Undo stands


def test_without_the_choice_nothing_but_new_links_is_carried(org, monkeypatch):  # noqa: F811
    s = Setup(org, monkeypatch, follow=False)
    assert org.snapshot()["follow"] == []
    s.safari["x"] = ("Renamed", "https://one.invalid/")
    for _ in range(4):
        s.read(12)
        assert s.exchange() == []
    del s.safari["x"]
    for _ in range(6):
        s.read(12)
        assert s.exchange() == []
    assert len(s.rows) == 1


def test_a_waiting_deletion_is_withdrawn_when_safari_has_the_link_again(org, monkeypatch):  # noqa: F811
    s = Setup(org, monkeypatch)
    kept = s.safari.pop("x")
    for _ in range(6):
        s.read(6)  # the browser is closed all the time
    assert any(h["kind"] == "delete" and h["status"] == "queued" for h in org.snapshot()["history"])
    s.safari["x"] = kept
    s.read(6)
    assert s.exchange() == [] and len(s.rows) == 1
    s.read(6)
    s.safari["x"] = ("Later", kept[1])
    s.read(6)
    s.read(6)
    assert [a["kind"] for a in s.exchange()] == ["update"]  # still followed


def test_an_edit_of_yours_in_the_browser_ends_it_for_that_link(org, monkeypatch):  # noqa: F811
    s = Setup(org, monkeypatch)
    s.rows = [dict(s.rows[0], title="Mine")]
    s.exchange()
    s.safari["x"] = ("Renamed", "https://one.invalid/")
    for _ in range(3):
        s.read(6)
        assert s.exchange() == []
    del s.safari["x"]
    for _ in range(6):
        s.read(12)
        assert s.exchange() == []
    assert [r["title"] for r in s.rows] == ["Mine"]


def test_many_deletions_stay_in_the_browser_and_are_counted(org, monkeypatch):  # noqa: F811
    s = Setup(org, monkeypatch)
    s.safari.update({f"n{i}": (f"N {i}", f"https://n{i}.invalid/") for i in range(8)})
    s.read(1)
    assert len(s.exchange()) == 8 and len(s.rows) == 9
    s.read(1)
    for i in range(7):
        del s.safari[f"n{i}"]
    for _ in range(6):
        s.read(12)
        assert s.exchange() == []
    assert len(s.rows) == 9 and org.snapshot()["follow"] == [[s.b.id, 7]]


def test_links_delivered_and_gone_before_the_choice_are_left_alone(org, monkeypatch):  # noqa: F811
    s = Setup(org, monkeypatch, follow=False)
    del s.safari["x"]
    s.read(1)
    org.smart("safari", s.b.id, True, True)
    for _ in range(6):
        s.read(12)
        assert s.exchange() == []
    assert len(s.rows) == 1


@pytest.mark.parametrize("enabled", [True, False])  # back to new links only, or all of Smart Sync off
def test_switching_it_off_withdraws_what_waits(org, monkeypatch, enabled):  # noqa: F811
    s = Setup(org, monkeypatch)
    s.safari["x"] = ("Renamed", "https://one.invalid/")
    s.read(6)
    s.read(6)
    assert any(h["status"] == "queued" for h in org.snapshot()["history"])
    org.smart("safari", s.b.id, enabled)
    assert s.exchange() == [] and s.rows[0]["title"] == "One" and org.snapshot()["follow"] == []


def test_only_safari_can_be_followed(org):  # noqa: F811
    a, b = Extension(), Extension()
    a.sync([link()])
    b.sync([])
    with pytest.raises(ValueError):
        org.smart(a.id, b.id, True, True)
