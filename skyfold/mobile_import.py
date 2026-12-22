"""One reviewed link for Safari's native iPhone/iPad import. No CloudKit writes."""
from __future__ import annotations

import hashlib
import html
import os
import re
import secrets
import time
from collections import Counter
from pathlib import Path

from . import config
from . import bookmark_store as store
from . import favorites_sender as sender
from . import favorites_source as source

# A cached export is evidence of an observed link, never a device acknowledgement.
MAX_AGE = 15 * 60
_BROWSERS = {"Edge": "Microsoft/Edge/User Data", "Chrome": "Google/Chrome/User Data"}


def _source(browser, profile):
    store.require(browser in _BROWSERS and re.fullmatch(r"Default|Profile [1-9][0-9]*", profile))
    return Path(os.environ["LOCALAPPDATA"]) / _BROWSERS[browser] / profile / "Bookmarks"


def _links(nodes):
    for node in nodes:
        if "children" in node:
            yield from _links(node["children"])
        else:
            yield node


def _snapshot(owner):
    from .organizer import safari_profile

    safari = safari_profile(owner)
    if not safari or not safari["identified"] or not 0 <= time.time() - safari["updated"] <= MAX_AGE:
        return None
    return safari


def _receipt(owner):
    with store.transaction(owner) as db:
        db.execute("CREATE TABLE IF NOT EXISTS mobile_import(owner TEXT PRIMARY KEY, data BLOB NOT NULL)")
        row = db.execute("SELECT data FROM mobile_import WHERE owner=?", (owner,)).fetchone()
        return store.unpack(row[0], owner) if row else None


def _status(owner, receipt):
    root, drive = sender._drive(owner)
    moved = receipt["drive"] != drive  # another Drive folder since: the file there isn't ours to judge
    filename = receipt["file"]
    store.require(re.fullmatch(r"Skyfold-[a-f0-9]{12}\.html", filename))
    try:
        contents = sender._read(root / filename, 128 * 1024)
        present = contents is not None or moved
        foreign = moved or present and hashlib.sha256(contents).hexdigest() != receipt["digest"]
    except (ValueError, OSError):
        # Never advise importing or removing an unrecognized or inaccessible file.
        present, foreign = True, True
    safari = _snapshot(owner)
    observed = "waiting"
    if safari and safari["updated"] > receipt["created"]:
        matches = [i for i in safari["items"] if store.url_key(i["url"]) == store.url_key(receipt["url"])]
        if len(matches) > 1:
            observed = "duplicate"
        elif matches:
            observed = "match" if matches[0]["title"].strip() == receipt["title"].strip() else "different"
    store.require(store.active_owner() == owner)
    return dict(receipt, present=present, observed="foreign" if foreign else observed, state="pending")


def _review(owner, browser, profile):
    # One transfer channel per account. Do not run the Mac publisher alongside this import.
    store.require(not sender.status(owner)["enabled"])
    root, drive = sender._drive(owner)
    safari = _snapshot(owner)
    if not safari:
        return dict(state="stale")
    path = _source(browser, profile)
    store.require(not config.folders_overlap(root, path.parent))
    identity = source.profile_key(path)
    items = list(_links(source.read_bar(path, expected_profile=identity)))
    existing = {store.url_key(i["url"]) for i in safari["items"]}
    counts = Counter(store.url_key(i["url"]) for i in items)
    candidates = [i for i in items if counts[store.url_key(i["url"])] == 1 and store.url_key(i["url"]) not in existing]
    store.require(store.active_owner() == owner)
    return dict(state="review", profile=identity, drive=drive, items=candidates, updated=safari["updated"])


def _document(item):
    title = html.escape(store.text(item["title"], 1024))
    url = html.escape(store.web(item["url"]), quote=True)
    return ('<!DOCTYPE NETSCAPE-Bookmark-file-1>\n'
            '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">\n'
            '<TITLE>Bookmarks</TITLE>\n<H1>Bookmarks</H1>\n<DL><p>\n'
            f'    <DT><A HREF="{url}">{title}</A>\n</DL><p>\n').encode("utf-8")


def transfer(owner, operation, browser="", profile="", choice=None):
    receipt = _receipt(owner)
    if receipt:
        status = _status(owner, receipt)
        if operation not in ("finish", "forget"):
            return status
        store.require(choice == receipt["file"] and
                      (not status["present"] or status["observed"] == "foreign"))
        store.require(operation == "forget" or status["observed"] == "match")
        with store.transaction(owner) as db:
            row = db.execute("SELECT data FROM mobile_import WHERE owner=?", (owner,)).fetchone()
            store.require(row and store.unpack(row[0], owner) == receipt)
            db.execute("DELETE FROM mobile_import WHERE owner=?", (owner,))
        return dict(state="finished" if operation == "finish" else "off")
    if operation == "status":
        return dict(state="off")
    store.require(operation in ("preview", "send"))
    review = _review(owner, browser, profile)
    if operation == "preview" or review["state"] != "review":
        return review
    # Re-read the selected bar and Safari on Send. Never use a stale row index.
    store.require(choice["profile"] == review["profile"] and choice["drive"] == review["drive"])
    item = choice["item"]
    store.require(item in review["items"])
    data = _document(item)
    root, drive = sender._drive(owner)
    store.require(drive == review["drive"])
    filename = f"Skyfold-{secrets.token_hex(6)}.html"
    receipt = dict(file=filename, drive=drive, title=item["title"], url=item["url"],
                   digest=hashlib.sha256(data).hexdigest(), created=int(time.time()))
    # Reserve before publishing. After a crash never resend automatically, even if the file is gone.
    with store.transaction(owner) as db:
        db.execute("INSERT INTO mobile_import VALUES(?,?)", (owner, store.pack(receipt, owner)))
    with sender._stage(root / filename, data) as temp:
        store.require(sender._drive(owner) == (root, drive) and _receipt(owner) == receipt)
        store.require(not sender.status(owner)["enabled"])
        sender._install(temp, root / filename, new=True)
    return _status(owner, receipt)
