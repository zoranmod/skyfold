"""Bookmarks: findings of the pre-release review. Synthetic data only."""
import sqlite3

import pytest

from skyfold import bookmark_bridge, bookmarks, organizer
from skyfold import bookmark_store as store
from tests.test_bookmark_organizer import Browser, link, org  # noqa: F401


def safari(*items):
    bookmarks.save_cache([bookmarks.Item(k, False, *(title or [u]), u) for k, u, *title in items],
                         apple_id="one@example.invalid")
    organizer.safari_changed()


def test_an_international_host_never_becomes_another_site():
    assert store.url_key("https://stra\u00dfe.de/") == "https://xn--strae-oqa.de/"
    assert store.url_key("https://b\u00fccher.example/") == "https://xn--bcher-kva.example/"
    assert store.url_key("https://i\u2764.example/") == "https://xn--i-7iq.example/"


@pytest.mark.parametrize("raw,kept", [
    ("https://a.invalid/x/../y", "https://a.invalid/y"), ("https://a.invalid/./y/.", "https://a.invalid/y/"),
    ("https://a.invalid/a.b/..c", "https://a.invalid/a.b/..c"), ("https://a.invalid/x/%2E%2e/y", "https://a.invalid/y")])
def test_dots_in_an_address_are_resolved_as_in_a_browser(raw, kept):
    assert store.url_key(raw) == kept


def test_a_rule_switched_on_later_knows_what_was_edited_before(org):  # noqa: F811
    b = Browser()
    b.sync([])
    safari(("1", "https://old.invalid/"))
    safari(("1", "https://new.invalid/"))
    org.smart("safari", b.id, True)
    safari(("1", "https://new.invalid/"), ("late", "https://old.invalid/"))
    assert b.sync([]) == []
    org.smart("safari", b.id, False)
    org.smart("safari", b.id, True)
    safari(("1", "https://new.invalid/"))
    safari(("1", "https://new.invalid/"), ("late2", "https://old.invalid/"), ("n", "https://fresh.invalid/"))
    op, = b.sync([])
    assert op["after"]["url"] == "https://fresh.invalid/"


def test_an_old_copy_of_an_edit_never_seen_is_left_for_the_user(org):  # noqa: F811
    b = Browser()
    b.sync([])
    safari(("1", "https://base.invalid/", "Base"))
    org.smart("safari", b.id, True)
    # made and edited between two reads; Safari then brings the first address back under the same name
    safari(("1", "https://base.invalid/", "Base"), ("2", "https://new.invalid/", "Shop"))
    assert [a["after"]["url"] for a in b.sync([])] == ["https://new.invalid/"]
    have = [link("9", url="https://new.invalid/", title="Shop")]
    safari(("1", "https://base.invalid/", "Base"), ("2", "https://new.invalid/", "Shop"),
           ("late", "https://old.invalid/", "Shop"), ("3", "https://fresh.invalid/", "Fresh"))
    assert [a["after"]["url"] for a in b.sync(have)] == ["https://fresh.invalid/"]
    assert org.snapshot()["waiting"] == [["safari", b.id, 1]]


def test_a_link_that_comes_back_in_one_browser_is_not_copied_to_another(org):  # noqa: F811
    a, b = Browser(), Browser("Chrome")
    a.sync([link("1"), link("2")])
    b.sync([link("1"), link("2")])
    org.smart(a.id, b.id, True)
    a.sync([link("1")])
    b.sync([link("1")])
    a.sync([link("1"), link("9", url=link("2")["url"])])
    assert b.sync([link("1")]) == []


def test_links_not_copied_by_smart_sync_are_counted(org):  # noqa: F811
    a, b = Browser(), Browser("Chrome")
    a.sync([])
    b.sync([])
    org.smart(a.id, b.id, True)
    many = [link(str(n)) for n in range(30)]
    a.sync(many)
    assert b.sync([]) == [] and org.snapshot()["waiting"] == [[a.id, b.id, 30]]
    b.sync(many[:10])
    a.sync(many + [link("x")])
    assert org.snapshot()["waiting"] == [[a.id, b.id, 20]]
    a.sync(many[:10])
    assert org.snapshot()["waiting"] == [] and org.snapshot()["smart"] == [[a.id, b.id]]


def test_small_changes_do_not_push_out_the_version_before_a_big_deletion(org, monkeypatch):  # noqa: F811
    clock = [1_800_000_000]
    monkeypatch.setattr(store.time, "time", lambda: clock[0])
    b = Browser()
    rows = [link(str(n)) for n in range(40)]
    b.sync(rows)
    b.sync(rows[:5])
    for n in range(30):
        clock[0] += 60
        b.sync([dict(r, title=f"t{n}") for r in rows[:5]])
    versions = org.snapshot()["versions"]
    assert len(versions) <= bookmark_bridge.KEEP_VERSIONS and max(v["count"] for v in versions) == 40


def test_deleting_both_copies_can_be_undone(org):  # noqa: F811
    b = Browser()
    first, twin = link("1"), link("2", url=link("1")["url"], index=1)
    b.sync([first, twin])
    org.queue([dict(profile=b.id, kind="delete", before=r) for r in (first, twin)])
    for op in b.sync([first, twin]):
        b.ack(op)
    b.sync([])
    for row in org.snapshot()["history"]:
        org.undo(row["token"])
    ops = b.sync([])
    assert len(ops) == 2 and all(op["restore"] for op in ops)


def test_undo_never_adds_more_copies_than_there_were(org):  # noqa: F811
    b = Browser()
    b.sync([link("1")])
    org.queue([dict(profile=b.id, kind="delete", before=link("1"))])
    op, = b.sync([link("1")])
    b.ack(op)
    b.sync([link("mine", url=link("1")["url"])])
    with pytest.raises(ValueError):
        org.undo(op["token"])


@pytest.mark.parametrize("harm", ["header", "page"])
def test_a_damaged_database_is_replaced(org, harm):  # noqa: F811
    b = Browser()
    b.sync([link(str(n)) for n in range(300)])
    raw = bytearray(store.location().read_bytes())
    raw[:4096] = b"x" * 4096 if harm == "header" else raw[:100] + b"\xff" * 3996
    store.location().write_bytes(raw)
    for _ in range(2):
        try:
            org.snapshot()
        except sqlite3.DatabaseError:
            pass
    assert org.snapshot()["profiles"] == []
    fresh = Browser()
    fresh.sync([link()])
    assert len(org.snapshot()["profiles"]) == 1
    store.retire()
    assert not list(store.location().parent.glob("*.damaged"))


def test_sign_out_works_with_a_damaged_database(org):  # noqa: F811
    Browser().sync([link()])
    store.location().write_bytes(b"x" * 8192)
    store.retire()
    assert not store.location().exists()


def test_a_locked_database_is_not_taken_for_a_damaged_one(org):  # noqa: F811
    assert not store._damaged(sqlite3.OperationalError("database is locked"))


def test_one_overlong_address_does_not_stop_the_safari_rule(org):  # noqa: F811
    b = Browser()
    b.sync([])
    safari()
    org.smart("safari", b.id, True)
    safari(("long", "https://a.invalid/" + "\u00fc" * 3000), ("ok", "https://ok.invalid/"))
    op, = b.sync([])
    assert op["after"]["url"] == "https://ok.invalid/"


@pytest.mark.parametrize("stored,ok", [
    ("https://a.invalid/a%5Eb", True), ("https://a.invalid/other", False), ("https://evil.invalid/a^b", False)])
def test_the_browser_may_write_the_address_its_own_way(org, stored, ok):  # noqa: F811
    b = Browser()
    b.sync([])
    org.queue([dict(profile=b.id, kind="add", after=dict(title="T", url="https://a.invalid/a^b", folder="root"))])
    op, = b.sync([])
    assert b.ack(op, link("7", title="T", url=stored))["ok"] is ok


def smart_pair(org):
    a, b = Browser(), Browser("Chrome")
    a.sync([])
    b.sync([])
    org.smart(a.id, b.id, True)
    return a, b


def test_a_bookmark_named_after_it_was_made_is_still_copied(org):  # noqa: F811
    a, b = smart_pair(org)
    a.sync([link("9", title="Page title")])
    a.sync([link("9", title="My name")])
    op, = b.sync([])
    assert op["after"]["title"] == "My name"


def test_links_that_never_arrived_are_counted_until_they_are_there(org):  # noqa: F811
    a, b = smart_pair(org)
    rows = [link(str(n)) for n in range(5)]
    a.sync(rows)
    ops = b.sync([])
    b.ack(ops[0], result="unknown")
    for op in ops[1:]:
        b.ack(op, result="stale")
    assert org.snapshot()["waiting"] == [[a.id, b.id, 5]]
    a.sync(rows)
    assert b.sync([]) == [] and org.snapshot()["waiting"] == [[a.id, b.id, 5]]
    b.sync(rows)
    assert org.snapshot()["waiting"] == []


def test_a_new_bookmark_with_a_reused_id_is_a_new_one(org):  # noqa: F811
    a, b = Browser(), Browser("Chrome")
    rows = [link(str(n), stamp=f"old{n}") for n in range(8)]
    a.sync(rows)
    b.sync(rows)
    org.smart(a.id, b.id, True)
    a.sync(rows[:4])
    a.sync(rows[:4] + [link("7", stamp="new", url="https://brand-new.invalid/")])
    op, = b.sync(rows)
    assert op["after"]["url"] == "https://brand-new.invalid/"
    version = max(org.snapshot()["versions"], key=lambda v: (v["profile"] == a.id, v["count"]))
    assert len(org.missing(version["token"])) == 4


def test_a_copy_is_not_passed_on_after_its_source_is_disconnected(org):  # noqa: F811
    a, b, c = Browser(), Browser("Chrome"), Browser("Firefox")
    for browser in (a, b, c):
        browser.sync([])
    org.smart(a.id, b.id, True)
    org.smart(b.id, c.id, True)
    a.sync([link("1", url="https://private.invalid/a^b")])
    assert len(b.sync([])) == 1  # its answer is lost, and the browser wrote the address its own way
    assert bookmark_bridge.respond(dict(a.base, op="disconnect"))["ok"]
    b.sync([link("77", url="https://private.invalid/a%5Eb")])
    assert c.sync([]) == []


@pytest.mark.parametrize("table", ["profiles", "rules", "actions", "versions"])
def test_a_damaged_record_is_not_the_end(org, table):  # noqa: F811
    a, b = smart_pair(org)
    a.sync([link("1")])
    a.sync([link("1"), link("2")])
    path = store.location()
    db = sqlite3.connect(path)
    token, blob = db.execute(f"SELECT rowid,data FROM {table} LIMIT 1").fetchone()
    db.execute(f"UPDATE {table} SET data=? WHERE rowid=?", (blob[:60] + b"U" * 40 + blob[100:], token))
    db.commit()
    db.close()
    for _ in range(2):  # the first call may still fail; it makes room for a fresh start
        try:
            org.snapshot()
        except sqlite3.DatabaseError:
            pass
        a.send([link("1")])
    org.snapshot()
    if table == "versions":
        damaged, = [v for v in org.snapshot()["versions"]][-1:]
        with pytest.raises(store.Stale):
            org.missing(damaged["token"])
    else:
        assert path.with_name(path.name + ".damaged").exists()


def test_sign_out_clears_a_database_damaged_deep_inside(org):  # noqa: F811
    b = Browser()
    b.sync([link(str(n), title=str(n) * 100) for n in range(500)])
    path = store.location()
    raw = path.read_bytes()
    path.write_bytes(raw[:4096] + b"\xff" * (len(raw) - 4096))
    store.retire()
    assert not path.exists()


def test_a_line_break_in_a_name_is_sent_as_the_browser_stores_it(org):  # noqa: F811
    a, b = smart_pair(org)
    a.sync([link("1", title="One\nTwo\tThree")])
    a.sync([link("1", title="One\nTwo\tThree")])
    op, = b.sync([])
    assert op["after"]["title"] == "One Two Three"


def test_two_deleted_copies_come_back_in_any_order(org):  # noqa: F811
    b = Browser()
    one, two = link("1"), link("2", url=link("1")["url"], index=1)
    b.sync([one, two])
    for gone, rest in ((one, [two]), (two, [])):
        org.queue([dict(profile=b.id, kind="delete", before=gone)])
        op, = b.sync([gone, *rest])
        b.ack(op)
        b.sync(rest)
    second, first = org.snapshot()["history"]
    org.undo(first["token"])
    op, = b.sync([])
    back = link("9", url=one["url"])
    b.ack(op, back)
    b.sync([back])
    org.undo(second["token"])
    assert len(b.sync([back])) == 1
