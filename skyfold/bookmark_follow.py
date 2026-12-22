"""Carry Safari renames, address edits and removals to the browser copies Skyfold itself delivered.

Optional part of Smart Sync from Safari, off unless chosen. plan() reads two complete lists and proposes
browser changes; step() keeps the state with the Smart Sync rule and queues them like any other change
(checked again before delivery, with Undo). Nothing here writes to Safari. Rules:

 1. Only a complete, identified Safari read counts. An empty one never removes anything.
 2. A pair is one Safari identity and the one browser bookmark an acknowledged delivery made for it.
    Title and address never make or find a pair.
 3. The browser copy must still be exactly what Skyfold wrote. Edited, moved or deleted there: the pair is
    released for good and the browser's state stays.
 4. An edit is carried after it was read the same way SETTLE_READS times, and never onto an address the
    browser already holds.
 5. A removal is carried only after the identity stayed away for QUARANTINE and MISSING_READS reads, and
    only while no Safari bookmark at all has that address (a bookmark replaced under a new identity, or
    merged with its twin by a device, is not a removal).
 6. At most MAX_REMOVALS, and at most a quarter of the live pairs, in any QUARANTINE-long window. More: none
    is removed. They stay in the browser and the window says how many.
 7. Undo releases the pair, so the undone change is not made again.
 8. A new Safari identity that equals a present or earlier version of a paired bookmark is an old copy
    coming back. It is counted for the user, never copied to the browser and never touched in Safari.
 9. One change per pair at a time. An unacknowledged change is neither repeated nor followed by another.

Moves are left out on purpose: the cache has no folder identities, and deliveries go to one folder.
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256

from . import bookmark_store as store

QUARANTINE = 24 * 3600
MISSING_READS = 3
SETTLE_READS = 2
MAX_REMOVALS = 5
MAX_PAST = 20
SOURCE = "follow"  # in the actions table: made from a Safari edit or removal


def _hash(text):
    return sha256(text.encode("utf-8")).hexdigest()


def version(title, url):
    """One title and address, kept only as a fingerprint (no address of a removed bookmark is stored)."""
    return _hash(store._title(title) + "\0" + store.url_key(url))


def _address(url):
    return _hash(store.url_key(url))


def start():
    return dict(pairs={}, removed=[])


def pair(state, link, row):
    """After the browser acknowledged the copy of this Safari link (rule 2)."""
    state["pairs"][link["id"]] = dict(
        browser=[row["id"], row["stamp"]], title=row["title"], url=row["url"], folder=row["folder"],
        status="live", applied=version(link["title"], link["url"]), safari=version(link["title"], link["url"]),
        address=_address(link["url"]), reads=SETTLE_READS, past=[], missing=None, pending=None)


def _old_copies(state, links):
    """Safari identities without a pair that say what a paired bookmark says or said before (rule 8)."""
    known = {old for p in state["pairs"].values() for old in (*p["past"], p["safari"], p["applied"])}
    return sorted(k for k, r in links.items() if k not in state["pairs"] and version(r["title"], r["url"]) in known)


def plan(state, safari, browser, now):
    """Browser changes to make now, what is held back and why, and Safari identities that are old copies."""
    out = dict(actions=[], held=[], old_copies=[])
    links = {r["id"]: r for r in safari.get("items", ())}
    if not safari.get("identified") or len(links) != len(safari["items"]):
        return out  # rule 1
    pairs = state["pairs"]
    addresses = Counter(_address(r["url"]) for r in links.values())
    rows = {(r["id"], r["stamp"]): r for r in browser["items"]}
    taken = Counter(store.url_key(r["url"]) for r in browser["items"])
    for key, p in pairs.items():  # first what Safari says now, for every pair, followed or not
        link = links.get(key)
        if link is None:
            continue
        seen = version(link["title"], link["url"])
        if seen != p["safari"]:
            p["past"] = (p["past"] + [p["safari"]])[-MAX_PAST:]
            p["safari"], p["address"], p["reads"] = seen, _address(link["url"]), 1
        else:
            p["reads"] += 1
    out["old_copies"] = _old_copies(state, links)
    live = [k for k, p in pairs.items() if p["status"] == "live"]
    removals = []
    for key in live:
        p = pairs[key]
        if p["pending"]:
            out["held"].append((key, "pending"))  # rule 9
            continue
        row = rows.get(tuple(p["browser"]))
        if (row is None or row["title"] != p["title"] or row["folder"] != p["folder"]
                or not store.same_address(row["url"], p["url"])):
            p["status"] = "released"  # rule 3
            out["held"].append((key, "changed-in-browser"))
            continue
        link = links.get(key)
        if link is None:
            if p["missing"] is None:
                p["missing"] = [now, 0]
            p["missing"][1] += 1
            if not links:
                reason = "safari-empty"  # rule 1
            elif addresses[p["address"]] or addresses[_address(row["url"])]:
                reason = "address-still-in-safari"  # rule 5
            elif now - p["missing"][0] < QUARANTINE or p["missing"][1] < MISSING_READS:
                reason = "waiting"
            else:
                removals.append((key, row))
                continue
            out["held"].append((key, reason))
            continue
        p["missing"] = None
        if p["safari"] == p["applied"]:
            continue
        if p["reads"] < SETTLE_READS:
            out["held"].append((key, "settling"))  # rule 4
            continue
        after = dict(row, title=store._title(link["title"]))
        if not store.same_address(link["url"], row["url"]):
            after["url"] = store.url_key(link["url"])
            if taken[after["url"]]:
                out["held"].append((key, "address-in-browser"))
                continue
            taken[after["url"]] += 1
        p["pending"] = dict(kind="update", version=p["safari"])
        out["actions"].append(dict(kind="update", pair=key, before=row, after=after))
    recent = [when for when in state["removed"] if now - when < QUARANTINE]
    recent += [key for key in live if (pairs[key]["pending"] or {}).get("kind") == "delete"]
    limit = min(MAX_REMOVALS, max(1, len(live) // 4))
    if removals and len(removals) + len(recent) > limit:
        out["held"] += [(key, "many-removed") for key, _ in removals]  # rule 6
    else:
        for key, row in removals:
            pairs[key]["pending"] = dict(kind="delete")
            out["actions"].append(dict(kind="delete", pair=key, before=row, after=None))
    return out


def acknowledge(state, key, row, now):
    """The browser made the change: row is what it holds now (None after a removal)."""
    p = state["pairs"][key]
    pending, p["pending"] = p["pending"], None
    if pending["kind"] == "delete":
        p["status"] = "removed"
        state["removed"] = [when for when in state["removed"] if now - when < QUARANTINE] + [now]
    else:
        p.update(title=row["title"], url=row["url"], applied=pending["version"])


def failed(state, key):
    """Not made, or unknown: release, never repeat blindly (the browser may hold either state)."""
    state["pairs"][key].update(pending=None, status="released")


def _settle(db, owner, target, state, revision, links, now):
    """Take over what the browser confirmed since the last read. False: its new list isn't here yet."""
    latest, delivered = {}, []
    for row in db.execute("SELECT status,source,inverse,data FROM actions WHERE owner=? AND profile=? "
                          "AND source IN ('safari',?) ORDER BY rowid", (owner, target, SOURCE)):
        command = store.unpack(row["data"], owner)
        if row["status"] == "done" and command.get("confirmed_on") == revision:
            return False
        if row["source"] == SOURCE:
            latest[command["source_id"]] = row["status"], command
        elif row["status"] == "done" and command["kind"] == "add" and not row["inverse"]:
            delivered.append(command)
    for key, p in state["pairs"].items():
        if not p["pending"]:
            continue
        status, command = latest.get(key, ("", None))
        if status in ("queued", "sent"):
            continue
        if status in ("done", "undone"):
            acknowledge(state, key, command["after"], now)
        elif status:
            failed(state, key)  # not made, unknown, or cancelled by the user
        else:
            p["pending"] = None  # withdrawn before delivery: Safari had changed again
    for command in delivered:
        key, after = command.get("safari_key"), command["after"]
        if key and key not in state["pairs"]:
            pair(state, dict(id=key, title=after["title"], url=after["url"]), after)
            if not state.get("seeded") and key not in links:
                state["pairs"][key]["status"] = "released"  # gone before this was switched on
    state["seeded"] = True
    return True


def step(db, owner, target, state, safari, now):
    """After a new complete Safari read: queue what is due. Returns the Safari identities that are old copies."""
    browser = store.profile(db, owner, target)
    links = {r["id"]: r for r in safari["items"]}
    if not _settle(db, owner, target, state, browser.get("revision", ""), links, now):
        return set(_old_copies(state, links))  # nothing is decided on the browser's list from before the change
    result = plan(state, safari, browser, now)
    for action in result["actions"]:
        try:
            store.enqueue(db, owner, target, [dict(kind=action["kind"], before=action["before"],
                                                   after=action["after"], source_id=action["pair"])], source=SOURCE)
        except (ValueError, store.Stale):  # e.g. an edit of yours is waiting for the same bookmark
            state["pairs"][action["pair"]]["pending"] = None
    state["many"] = sum(reason == "many-removed" for _, reason in result["held"])
    return set(result["old_copies"])


def still_due(command, safari):
    """Checked again right before delivery: does Safari, as last read, still say the same?"""
    key, before, after = command["source_id"], command["before"], command["after"]
    link = next((r for r in safari["items"] if r["id"] == key), None)
    if command["kind"] == "update":
        return (link is not None and store._title(link["title"]) == after["title"]
                and store.same_address(store.url_key(link["url"]), after["url"]))
    return (link is None and bool(safari["items"])
            and not any(store.same_address(store.url_key(r["url"]), before["url"]) for r in safari["items"]))
