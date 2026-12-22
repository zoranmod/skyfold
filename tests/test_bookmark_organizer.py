"""Offline browser messages with synthetic bookmarks. No browser registration or Apple API."""
import io
from uuid import uuid4

import pytest

from skyfold import auth, bookmarks, native_host
from skyfold import bookmark_store as store
from skyfold.config import Settings
from skyfold.organizer import Organizer


def ask(**data):
    buf = io.BytesIO()
    native_host.write_message(buf, dict(cmd="organizer", **data))
    out = io.BytesIO()
    native_host.serve(io.BytesIO(buf.getvalue()), out)
    out.seek(0)
    return native_host.read_message(out)


def link(key="1", **changes):
    row = dict(id=key, url=f"https://example.invalid/{key}", stamp="now", index=0,
               title="Private prototype", folder="root")
    return {**row, **changes}


class Browser:
    def __init__(self, browser="Edge"):
        self.browser = browser
        self.id = uuid4().hex
        self.base = dict(profile=self.id, root="root", owner="")
        self.base["owner"] = ask(op="check", **self.base)["owner"]

    def send(self, rows, **options):
        msg = dict(self.base, op="snapshot", browser=self.browser, label="Work", scope="Collection",
                   batch=uuid4().hex, part=0, total=1, items=rows)
        return ask(**{**msg, **options})

    def sync(self, rows):
        reply = self.send(rows)
        assert reply["ok"], reply
        return reply["actions"]

    def ack(self, op, item=None, result="ok"):
        return ask(**self.base, op="ack", token=op["token"], result=result, item=item)


@pytest.fixture
def org(monkeypatch):
    Settings(apple_id="one@example.invalid", bookmarks_enabled=True).save()
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    return Organizer(expected_account="one@example.invalid")


def test_staging_large_snapshot_reads_previous_tree_only_at_publication(org, monkeypatch):
    from skyfold import bookmark_store

    b = Browser()
    b.sync([link()])
    reads = []
    original = bookmark_store.profile

    def count(*args):
        reads.append(args[-1])
        return original(*args)

    monkeypatch.setattr(bookmark_store, "profile", count)
    batch = uuid4().hex
    for part in range(3):
        assert b.send([link(str(part))], part=part, total=4, batch=batch)["ok"]
    assert not reads
    assert b.send([link("3")], part=3, total=4, batch=batch)["ok"]
    assert reads == [b.id]
    assert len(org.snapshot()["profiles"][0]["items"]) == 4
    # Changing the folder in every frame still fails before publication.
    batch = uuid4().hex
    for part in range(2):
        reply = b.send([], root="different", part=part, total=2, batch=batch)
    assert reply["error"] == "stale"
    assert len(org.snapshot()["profiles"][0]["items"]) == 4


def test_partial_snapshot_never_replaces_tree_or_claims_work(org):
    b = Browser()
    assert b.sync([link()]) == []
    org.queue([dict(profile=b.id, kind="delete", before=link())])
    batch = uuid4().hex
    assert not b.send([link("2")], total=2, part=1)["ok"]
    assert b.send([link("2")], total=2, batch=batch)["actions"] == []
    assert not b.send([link()], total=2, part=1, scope="Changed", batch=batch)["ok"]
    assert org.snapshot()["profiles"][0]["items"][0]["id"] == "1"
    assert org.snapshot()["history"][0]["status"] == "queued"
    assert b.send([link()], total=2, part=1, batch=batch)["actions"][0]["kind"] == "delete"
    assert len(org.snapshot()["profiles"][0]["items"]) == 2
    assert not b.send([], total=2, part=1, batch=batch)["ok"]
    assert b.sync([link()]) == []  # no ack -> never replay


@pytest.mark.parametrize("bad", [
    [link(url="javascript:alert(1)")], [link(url="https://user:pass@example.invalid/")],
    [link(url="file:///C:/")], [link(folder="absent")], [link("root")], [link(), link()],
    [link(url="", folder="1")], [link(index=-1)], [link(title="A" * 1025)], [link(index=True)],
    [link("1", folder="2", url=""), link("2", folder="1", url="")],
])
def test_invalid_tree_never_published(org, bad):
    b = Browser()
    b.sync([link()])
    assert b.send(bad)["error"] == "invalid"
    assert len(org.snapshot()["profiles"][0]["items"]) == 1


def test_account_binding_disable_and_disconnect(org, monkeypatch):
    b = Browser()
    b.sync([link()])
    with pytest.raises(PermissionError):
        Organizer(expected_account="two@example.invalid")
    assert b.send([], root="changed")["error"] == "stale"
    monkeypatch.setattr(auth, "signed_out", lambda: True)
    assert not b.send([])["ok"]
    monkeypatch.setattr(auth, "signed_out", lambda: False)
    Settings(apple_id="two@example.invalid", bookmarks_enabled=True).save()
    with pytest.raises(PermissionError):
        org.snapshot()
    assert Organizer().snapshot()["profiles"] == []
    assert b.send([])["error"] == "account"
    Settings(apple_id="one@example.invalid", bookmarks_enabled=True).save()
    assert ask(**b.base, op="disconnect")["ok"]
    assert org.snapshot()["profiles"] == []
    bookmarks.remove_cache()
    assert b.send([])["error"] == "account"
    Settings(apple_id="one@example.invalid", bookmarks_enabled=False).save()
    assert ask(**b.base, op="check")["error"] == "account"


def test_stale_review_and_version_change_block_deletion(org):
    b = Browser()
    b.sync([link()])
    with pytest.raises(ValueError):
        org.queue([dict(profile=b.id, kind="delete", before=link(title="wrong"))])
    org.queue([dict(profile=b.id, kind="delete", before=link())])
    assert b.sync([link(stamp="reused")]) == []
    assert org.snapshot()["history"][0]["status"] == "stale"
    assert b.sync([link()]) == []


def test_undo_rechecks_and_can_be_cancelled_offline(org):
    b = Browser()
    b.sync([link()])
    updated = link(title="Updated")
    org.queue([dict(profile=b.id, kind="update", before=link(), after=updated)])
    op, = b.sync([link()])
    assert b.ack(op, updated)["ok"]
    assert not b.ack(op, updated)["ok"]
    b.sync([updated])
    org.undo(op["token"])
    retry = org.snapshot()["history"][0]
    org.cancel(retry["token"])
    assert b.sync([updated]) == []
    org.undo(op["token"])
    assert not b.sync([link(title="Another change")])
    assert org.snapshot()["history"][0]["status"] == "stale"
    assert org.backup(op["token"])["before"] == link()
    assert b"Private prototype" not in store.location().read_bytes()


def test_restore_preserves_intentional_duplicate_and_index(org):
    b = Browser()
    twin = link("2", url=link()["url"], index=1)
    b.sync([link(), twin])
    org.queue([dict(profile=b.id, kind="delete", before=twin)])
    op, = b.sync([link(), twin])
    assert b.ack(op)["ok"]
    b.sync([link()])
    org.undo(op["token"])
    inverse, = b.sync([link()])
    assert inverse["restore"] and inverse["after"]["index"] == 1
    assert b.ack(inverse, dict(twin, id="3", stamp="fresh"))["ok"]
    assert org.backup(inverse["token"])["after"]["id"] == "3"
    assert org.snapshot()["history"][1]["status"] == "undone"


def test_auto_add_only_future_links_and_never_replay_unknown_result(org):
    a, b = Browser("Firefox"), Browser("Brave")
    a.sync([link()])
    b.sync([])
    org.smart(a.id, b.id, True)
    assert b.sync([]) == []
    a.sync([link(url="https://changed.invalid/")])
    assert b.sync([]) == []
    a.sync([link(), link("2")])
    assert not b.send([], pull=False)["actions"]
    op, = b.sync([])
    assert op["after"]["url"] == link("2")["url"]
    assert not b.ack(op, link("wrong"))["ok"]
    assert not b.sync([])
    assert org.snapshot()["history"][0]["status"] == "unknown"
    a.sync([link("3")])
    org.smart(a.id, b.id, False)
    assert b.sync([]) == []


def test_safari_read_only_and_smart_to_browser(org):
    b = Browser()
    b.sync([])
    def save(nodes):
        bookmarks.save_cache(nodes, apple_id="one@example.invalid")

    first = bookmarks.Item("id", False, "One", "https://a.invalid/")
    save([first])
    org.smart("safari", b.id, True)
    assert not b.sync([])
    save([first, bookmarks.Item("other", False, "Other", "https://b.invalid/")])
    op, = b.sync([])
    assert op["after"]["url"] == "https://b.invalid/"
    with pytest.raises(ValueError):
        org.smart(b.id, "safari", True)
    with pytest.raises(ValueError):
        org.queue([dict(profile="safari", kind="add", after=link())])


def test_large_import_duplicates_and_missing_do_not_trigger_smart_sync(org):
    a, b = Browser(), Browser()
    a.sync([])
    b.sync([])
    org.smart(a.id, b.id, True)
    a.sync([link(str(i)) for i in range(26)])
    assert b.sync([]) == []
    a.sync([link("a"), link("b", url=link("a")["url"])])
    assert b.sync([]) == []
    a.sync([link("c")])
    a.sync([])
    assert b.sync([]) == []


def test_partial_batch_rollback_and_no_overwrite_on_export(org, tmp_path):
    b = Browser()
    b.sync([])
    with pytest.raises(ValueError):
        org.queue([dict(profile=b.id, kind="add", after=link()),
                   dict(profile=b.id, kind="add", after=link())])
    assert not org.snapshot()["history"]
    dest = tmp_path / "export.html"
    org.export(dest, [link(title="<img>")])
    assert "&lt;img&gt;" in dest.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        org.export(dest, [link()])


def test_whole_collection_is_opt_in_and_uses_real_folder_ids(org):
    b = Browser("Firefox")
    b.base["root"] = "@all"
    folders = [link(name, url="", folder="@all") for name in ("other", "toolbar")]
    assert not b.send(folders)["ok"]
    assert b.send(folders, defaultFolder="other")["ok"]
    snapshot = org.snapshot()["profiles"][0]
    assert snapshot["root"] == "other"
    assert set(snapshot["folders"]) == {"toolbar", "other"}
    assert not b.send(folders, defaultFolder="toolbar")["ok"]
    assert not b.send(folders[:1], defaultFolder="absent")["ok"]
    with pytest.raises(ValueError):
        org.queue([dict(profile=b.id, kind="add", after=link(folder="@all"))])
    org.queue([dict(profile=b.id, kind="add", after=link(folder="other"))])
    action, = b.send(folders, defaultFolder="other")["actions"]
    assert action["after"]["folder"] == "other"


def test_smart_copy_does_not_forward_personal_additions_into_work(org):
    private, shared, work = Browser(), Browser("Firefox"), Browser("Brave")
    for b in (private, shared, work):
        b.sync([])
    org.smart(private.id, shared.id, True)
    org.smart(shared.id, work.id, True)
    private.sync([link()])
    op, = shared.sync([])
    assert shared.ack(op, link())["ok"]
    shared.sync([link()])
    assert work.sync([]) == []
    shared.sync([link(), link("2")])
    forwarded, = work.sync([])
    assert forwarded["after"]["url"] == link("2")["url"]


def test_deletion_was_already_manually_undone(org):
    b = Browser()
    b.sync([link()])
    org.queue([dict(profile=b.id, kind="delete", before=link())])
    op, = b.sync([link()])
    assert b.ack(op)["ok"]
    b.sync([dict(link(), id="already-restored")])
    with pytest.raises(store.Stale):
        org.undo(op["token"])


def test_backups_bounded_filter_recreated_and_moved_items(org):
    b = Browser()
    folder = link("shelf", url="")
    b.sync([folder, link(folder="shelf"), link("2"), link("3")])
    b.sync([link("2", title="Changed", url="https://new.invalid/"), dict(link("3"), id="moved")])
    versions = org.snapshot()["versions"]
    assert len(versions) == 1 and versions[0]["count"] == 3
    commands = org.missing(versions[0]["token"])
    assert len(commands) == 1 and commands[0]["after"]["url"] == link()["url"]
    assert commands[0]["after"]["folder"] == "root"
    org.queue(commands)
    assert not org.missing(versions[0]["token"])
    for i in range(14):
        b.sync([link(title=str(i))])
    assert len(org.snapshot()["versions"]) == 10
    assert org.missing(versions[0]["token"])  # the first version of the hour stays available
    with pytest.raises(store.Stale):
        org.missing("0" * 32)


def test_unchanged_snapshots_do_not_age_out_backups(org):
    b = Browser()
    b.sync([link()])
    b.sync([])
    assert org.snapshot()["versions"][0]["count"] == 1
    for _ in range(12):
        b.sync([])
    assert len(org.snapshot()["versions"]) == 1


def test_normalize_only_root_slash_and_preserve_query_and_fragment(org):
    a, b = Browser(), Browser()
    a.sync([])
    b.sync([link(url="https://example.invalid/")])
    org.smart(a.id, b.id, True)
    a.sync([link(url="https://example.invalid"), link("2", url="https://example.invalid?a=1#top")])
    op, = b.sync([link(url="https://example.invalid/")])
    assert op["after"]["url"] == "https://example.invalid/?a=1#top"


def test_failed_retirement_cannot_restart_a_stale_outbox(org, monkeypatch):
    b = Browser()
    b.sync([link()])
    org.queue([dict(profile=b.id, kind="delete", before=link())])
    with monkeypatch.context() as mp:
        def busy(*args, **kwargs):
            raise OSError
        mp.setattr(store.sqlite3, "connect", busy)
        with pytest.raises(OSError):
            bookmarks.remove_cache()
    assert b.send([link()])["error"] == "account"
    assert Organizer().snapshot()["history"] == []
    with pytest.raises(PermissionError):
        org.snapshot()


def test_request_id_echoed_even_when_payload_rejected(org):
    key = uuid4().hex
    assert ask(requestId=key, op="bad") == dict(ok=False, error="invalid", requestId=key)


def test_pause_holds_user_edits_until_next_verified_read(org):
    b = Browser()
    b.sync([link()])
    org.queue([dict(profile=b.id, kind="delete", before=link())])
    Settings(apple_id="one@example.invalid", bookmarks_enabled=True, paused=True).save()
    assert b.sync([link()]) == []
    assert org.snapshot()["history"][0]["status"] == "queued"
    Settings(apple_id="one@example.invalid", bookmarks_enabled=True).save()
    assert b.sync([link()])[0]["kind"] == "delete"


def _safari_cache(*paths):
    bookmarks.save_cache([bookmarks.Item(str(i), False, f"Page {p}", f"https://{p}.invalid/")
                          for i, p in enumerate(paths)], apple_id="one@example.invalid")


@pytest.mark.parametrize("initial,steps", [
    (("x", "x"), [("x", "y")]),             # edited one of two identical addresses
    (("x",), [(), ("y",)]),                 # same identity returns with an edited address
    (("x",), [(), ("x",)]),                 # temporarily absent
    (("x",), [("y",), ("y", "x")]),        # delayed old copy after an address edit
])
def test_safari_reappearing_or_edited_link_needs_review(org, initial, steps):
    b = Browser()
    b.sync([])
    _safari_cache(*initial)
    org.smart("safari", b.id, True)
    for step in steps:
        _safari_cache(*step)
        assert not b.sync([])
    _safari_cache(*steps[-1], "fresh")
    op, = b.sync([])
    assert op["after"]["url"] == "https://fresh.invalid/"


@pytest.mark.parametrize("scenario", ["gone", "duplicate", "unreadable"])
def test_safari_pending_rechecked_on_browser_reconnect(org, monkeypatch, scenario):
    from skyfold import organizer

    b = Browser()
    b.sync([])
    _safari_cache("base")
    org.smart("safari", b.id, True)
    _safari_cache("base", "waiting")
    assert org.snapshot()["history"][0]["status"] == "queued"
    # The independent cache was saved, but the organizer missed its notification.
    monkeypatch.setattr(organizer, "safari_changed", lambda: None)
    if scenario == "unreadable":
        native_host.cache_file().unlink()
    else:
        _safari_cache("base", *(["waiting", "waiting"] if scenario == "duplicate" else []))
    org.queue([dict(profile=b.id, kind="add", after=link())])
    op, = b.sync([])
    assert op["after"]["url"] == link()["url"]
    if scenario == "unreadable":
        _safari_cache("base", "waiting")
        op, = b.sync([link()])
        assert op["after"]["url"] == "https://waiting.invalid/"
    else:
        assert "cancelled" in [r["status"] for r in org.snapshot()["history"]]


def test_changed_address_and_late_old_copy_in_one_snapshot(org):
    b = Browser()
    b.sync([])
    original = bookmarks.Item("private-original", False, "One", "https://a.invalid/")
    changed = bookmarks.Item("private-original", False, "One", "https://b.invalid/")
    replay = bookmarks.Item("late", False, "One", original.url)
    bookmarks.save_cache([original], apple_id="one@example.invalid")
    org.smart("safari", b.id, True)
    bookmarks.save_cache([replay, changed], apple_id="one@example.invalid")
    assert not b.sync([])
    fresh = bookmarks.Item("new", False, "Three", "https://c.invalid/")
    bookmarks.save_cache([fresh, changed, replay], apple_id="one@example.invalid")
    op, = b.sync([])
    assert op["after"]["url"] == fresh.url
    assert "safari_key" not in op


def test_safari_private_keys_never_reach_browser(org):
    import json

    folder = bookmarks.Item("private-folder", True, "Folder")
    folder.children.append(bookmarks.Item("private-id", False, "One", "https://a.invalid/"))
    bookmarks.save_cache([folder], apple_id="one@example.invalid")
    raw = native_host.cache_file().read_text(encoding="utf-8")
    assert "private-id" not in raw
    key = json.loads(raw)["local_keys"]["root.0.0"]
    reply = native_host.answer(dict(cmd="bookmarks", local_keys=True))
    assert key not in repr(reply) and "local_keys" not in reply
    assert reply["tree"] == [{"t": "Folder", "c": [{"t": "One", "u": "https://a.invalid/"}]}]
    bookmarks.save_cache([folder], apple_id="two@example.invalid")
    assert key not in native_host.cache_file().read_text(encoding="utf-8")


def test_safari_legacy_cache_requires_fresh_baseline(org):
    import json

    b = Browser()
    b.sync([])
    _safari_cache("base")
    path = native_host.cache_file()
    legacy = json.loads(path.read_text(encoding="utf-8"))
    legacy.pop("local_keys")
    path.write_text(json.dumps(legacy), encoding="utf-8")
    org.smart("safari", b.id, True)
    _safari_cache("base", "existing")
    assert not b.sync([])
    _safari_cache("base", "existing", "fresh")
    op, = b.sync([])
    assert op["after"]["url"] == "https://fresh.invalid/"


@pytest.mark.parametrize("missed", [True, False])
def test_safari_queued_link_replaced_by_identical_copy(org, monkeypatch, missed):
    from skyfold import organizer

    b = Browser()
    b.sync([])
    _safari_cache("base")
    org.smart("safari", b.id, True)
    _safari_cache("base", "pending")
    if missed:
        monkeypatch.setattr(organizer, "safari_changed", lambda: None)
    bookmarks.save_cache([bookmarks.Item("0", False, "Page base", "https://base.invalid/"),
                          bookmarks.Item("replacement", False, "Page pending", "https://pending.invalid/")],
                         apple_id="one@example.invalid")
    assert not b.sync([])
    assert org.snapshot()["history"][0]["status"] == "cancelled"


def test_address_change_in_safari_stays_for_review(org):
    b = Browser()
    b.sync([])
    for index, address in enumerate(("https://one.invalid", "https://two.invalid")):
        bookmarks.save_cache([bookmarks.Item("id", False, "Test", address)], apple_id="one@example.invalid")
        if index == 0:
            org.smart("safari", b.id, True)
    assert not b.sync([])


def test_cancelled_history_bounded_without_browser_acks(org, monkeypatch):
    b = Browser()
    b.sync([])
    monkeypatch.setattr(store, "MAX_HISTORY", 2)
    for _ in range(4):
        org.queue([dict(profile=b.id, kind="add", after=link())])
        org.cancel(org.snapshot()["history"][0]["token"])
    assert len(org.snapshot()["history"]) == 2


@pytest.mark.parametrize("raw, browser", [
    ("https://de.wikipedia.org/wiki/\u00dcber", "https://de.wikipedia.org/wiki/%C3%9Cber"),
    ("HTTPS://Example.INVALID:443/A", "https://example.invalid/A"),
    ("http://example.invalid:80", "http://example.invalid/"),
    ("http://example.invalid:8080/x", "http://example.invalid:8080/x"),
    ("https://b\u00fccher.example/", "https://xn--bcher-kva.example/"),
    ("https://example.invalid/a b?q=\u00e4 x#f\u00fc", "https://example.invalid/a%20b?q=%C3%A4%20x#f%C3%BC"),
    ("https://example.invalid/%C3%9Cber?a=%20", "https://example.invalid/%C3%9Cber?a=%20"),
    ("https://example.invalid/?", "https://example.invalid/?"),
])
def test_addresses_compare_in_the_form_a_browser_stores(raw, browser):
    # The extension compares what it created with what the browser kept (WHATWG URL form).
    assert store.url_key(raw) == browser
    assert store.url_key(browser) == browser


def test_safari_address_with_umlaut_is_not_forwarded_into_work(org):
    personal, work = Browser(), Browser("Firefox")
    personal.sync([])
    work.sync([])
    bookmarks.save_cache([bookmarks.Item("id", False, "One", "https://a.invalid/")],
                         apple_id="one@example.invalid")
    org.smart("safari", personal.id, True)
    org.smart(personal.id, work.id, True)
    assert not personal.sync([])
    bookmarks.save_cache([bookmarks.Item("id", False, "One", "https://a.invalid/"),
                          bookmarks.Item("u", False, "Uber", "https://de.wikipedia.org/wiki/\u00dcber")],
                         apple_id="one@example.invalid")
    op, = personal.sync([])
    # The browser is asked for the address in its own spelling, so its check after creating it passes.
    stored = "https://de.wikipedia.org/wiki/%C3%9Cber"
    assert op["after"]["url"] == stored
    copy = link("9", url=stored, title="Uber")
    assert personal.ack(op, copy)["ok"]
    personal.sync([copy])
    assert work.sync([]) == []  # a copy delivered from Safari is not a new personal bookmark


@pytest.mark.parametrize("damaged", [b"", b"half", b"\xff\xfe"])
def test_damaged_connection_marker_is_replaced_not_fatal(org, damaged):
    from skyfold import config

    marker = config.PRIVATE_DIR / "bookmark-connection"
    marker.unlink(missing_ok=True)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_bytes(damaged)
    owner = store.active_owner()
    assert len(owner) == 64 and store.active_owner() == owner
    assert len(marker.read_text(encoding="ascii")) == 32
    assert not list(marker.parent.glob("bookmark-connection.*.tmp"))
