"""Desktop bookmarks organizer. Local snapshots and optional encrypted Favorites handoff."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import time

from . import bookmark_follow, bookmark_store as store
from . import native_host


def safari_profile(owner):
    """Use the same complete, account-checked cache as the read-only extension."""
    data = native_host.cached_bookmarks(local_keys=True)
    if not data.get("ok") or store.active_owner() != owner:
        return None
    try:
        updated = int(datetime.fromisoformat(data["updated"]).timestamp())
    except (TypeError, ValueError, OverflowError):
        updated = 0
    folders, links = {"root": "Safari"}, []
    keys = data["local_keys"]
    identified = isinstance(keys, dict)
    used = set()
    stack = [(data["tree"], "root")]
    while stack:
        nodes, parent = stack.pop()
        for n, node in enumerate(nodes):
            key = f"{parent}.{n}"
            if "c" in node:
                folders[key] = folders[parent] + " / " + node["t"]
                stack.append((node["c"], key))
            else:
                try:
                    store.web(node["u"])
                    store.web(store.url_key(node["u"]))  # (longer once it is written as a browser stores it)
                    store.text(node["t"], 1024, empty=True)
                except ValueError:
                    continue
                identity = keys.get(key) if identified else None
                if (not isinstance(identity, str) or len(identity) != 64
                        or any(c not in "0123456789abcdef" for c in identity) or identity in used):
                    identified = False
                    identity = key
                used.add(identity)
                links.append(dict(id=identity, stamp="", title=node["t"], url=node["u"], index=n,
                                  folder=parent, changed=0))
    return dict(id="safari", browser="Safari", label="iCloud", updated=updated, scope="Safari",
                root="root", folders=folders, items=links, identified=identified)


def _baseline(data):
    state = dict(urls=[store.url_key(row["url"]) for row in data["items"]],
                 ids=[[row["id"], row["stamp"]] for row in data["items"]])
    if data["id"] == "safari":
        state["identified"] = data["identified"]
    return state


def _url_history_key(url):
    # Do not retain the full address of a removed Safari bookmark.
    return sha256(url.encode("utf-8")).hexdigest()


def _unique_links(data):
    counts = Counter()
    current = {}
    for row in data["items"]:
        url = store.url_key(row["url"])
        counts[url] += 1
        if counts[url] == 1:
            current[url] = row
        else:
            current.pop(url, None)
    return counts, current


def safari_candidates(owner):
    """Recheck queued automatic copies even if a cache notification was missed."""
    data = safari_profile(owner)
    return _unique_links(data)[1] if data and data["identified"] else None


def source_matches(command, current, *, safari):
    after = command["after"]
    original = current.get(after["url"])
    return (original is not None and store._title(original["title"]) == after["title"]
            and (not safari or original["id"] == command.get("safari_key")))


def _identity(key, stamp, safari):
    """Which bookmark a record is. A browser can give a deleted bookmark's id to a new one, made later."""
    return key if safari else f"{key} {stamp}"


def _advance(baseline, data, counts=None):
    """The next state of a rule: what the source holds now, and what it held before and lost since.
    A delayed client can reintroduce an old address after a rename or deletion."""
    counts = _unique_links(data)[0] if counts is None else counts
    seen = set(baseline["urls"])
    retired = dict.fromkeys(baseline.get("retired", ()))
    missing_ids = dict.fromkeys(baseline.get("missing_ids", ()))
    state = _baseline(data)
    safari = data["id"] == "safari"
    if retired:
        for url in counts.keys() - seen:
            retired.pop(_url_history_key(url), None)
    if not safari or baseline.get("identified"):
        present = {_identity(row["id"], row["stamp"], safari) for row in data["items"]}
        for key in present:
            missing_ids.pop(key, None)
        for key in (_identity(*pair, safari) for pair in baseline["ids"]):
            if key not in present:
                missing_ids[key] = None
        if missing_ids:
            state["missing_ids"] = list(missing_ids)[-store.MAX_LINKS:]
    for url in sorted(seen - counts.keys()):
        retired[_url_history_key(url)] = None
    if retired:
        state["retired"] = list(retired)[-store.MAX_LINKS:]
    return state


def _remember(db, owner, data, counts=None):
    """Follow every source from its first complete read, also while no rule uses it: a rule switched on
    later must already know which addresses were removed or edited before."""
    where = (owner, data["id"], "")
    row = db.execute("SELECT data FROM rules WHERE owner=? AND source=? AND target=?", where).fetchone()
    before = store.unpack(row[0], owner) if row else None
    if before is None or (data["id"] == "safari" and not data["identified"]):
        state = _baseline(data) if before is None else before
    else:
        state = _advance(before, data, counts)
    if state != before:
        db.execute("INSERT INTO rules VALUES(?,?,?,?) ON CONFLICT(owner,source,target) DO UPDATE SET "
                   "data=excluded.data", (*where, store.pack(state, owner)))
    return state


def smart_additions(db, owner, data):
    """Only previously unseen, unambiguous additions. Never chase a removal or edit."""
    src = data["id"]
    if src == "safari" and not data["identified"]:
        return
    counts, current = _unique_links(data)
    _remember(db, owner, data, counts)
    rules = db.execute("SELECT * FROM rules WHERE owner=? AND source=? AND target<>''", (owner, src)).fetchall()
    if not rules:
        return
    # A -> B and B -> C are separate permissions. A copy just delivered to B
    # is not a new user bookmark to forward into C (e.g. a work profile).
    delivered = set()
    if src != "safari":
        for row in db.execute("SELECT data FROM actions WHERE owner=? AND profile=? "
                              "AND status IN ('sent','done','unknown')", (owner, src)):
            change = store.unpack(row["data"], owner)
            if change["kind"] == "add":
                delivered.add(store.same_address_key(change["after"]["url"]))
    for rule in rules:
        target = rule["target"]
        where = (owner, src, target)
        baseline = store.unpack(rule["data"], owner)
        ids, seen = set(map(tuple, baseline["ids"])), set(baseline["urls"])
        retired = dict.fromkeys(baseline.get("retired", ()))
        missing_ids = dict.fromkeys(baseline.get("missing_ids", ()))
        old_copies = ()
        if follow := baseline.get("follow"):
            follow = deepcopy(follow)
            old_copies = bookmark_follow.step(db, owner, target, follow, data, int(time.time()))
        dest = store.profile(db, owner, target)
        unavailable = {store.url_key(r["url"]) for r in dest["items"]}
        # A queued auto-copy may outlive a browser process. Invalidate it if
        # the source changes again before the destination reconnects.
        renamed, undelivered = [], []
        for row in db.execute("SELECT token,status,data FROM actions WHERE owner=? AND source=? AND profile=? "
                              "AND status IN ('queued','stale','unknown')", where).fetchall():
            command = store.unpack(row["data"], owner)
            url = command["after"]["url"]
            if row["status"] != "queued":
                undelivered.append(url)
            elif not source_matches(command, current, safari=src == "safari"):
                db.execute("UPDATE actions SET status='cancelled' WHERE token=?", (row["token"],))
                same = url in current and current[url]["id"] == command.get("source_id")
                # Only named after it was made (a browser reports a new bookmark before you finish
                # typing its name): the same bookmark is sent with the name it has now.
                (renamed if same else undelivered).append(url)
        pending = store.pending(db, owner, target)
        unavailable.update(store.url_key(a["after"]["url"]) for a in pending if a["after"])
        new = [dict(kind="add", source_id=r["id"], after=dict(title=r["title"], url=url, folder=dest["root"]))
               for url, r in current.items()
               if url not in seen and store.same_address_key(url) not in delivered and url not in unavailable
               and (r["id"], r["stamp"]) not in ids and _identity(r["id"], r["stamp"], src == "safari") not in missing_ids
               and (not retired or _url_history_key(url) not in retired)]
        # (an earlier version of a link that was edited in Safari, reported again by one of its devices)
        new = [change for change in new if change["source_id"] not in old_copies]
        waiting = dict.fromkeys(baseline.get("waiting", ()))
        fresh = {change["after"]["url"] for change in new}
        # Held back as a possible old copy, or not delivered: never copied by itself, but counted.
        waiting.update(dict.fromkeys(_url_history_key(url) for url in (*undelivered, *current)
                                     if url in current and url not in fresh and url not in renamed
                                     and store.same_address_key(url) not in delivered
                                     and (url not in seen or url in undelivered)))
        new += [dict(kind="add", source_id=current[url]["id"],
                     after=dict(title=current[url]["title"], url=url, folder=dest["root"]))
                for url in renamed if url not in unavailable]
        if src == "safari" and new:
            # Safari can bring back the old copy of a bookmark whose address was changed, as a new one. When
            # Skyfold never saw the old address, only the shared name and folder tell: left for the user.
            twins = Counter((r["folder"], r["title"].strip()) for r in current.values())
            unsure = [change for change in new if (title := change["after"]["title"].strip())
                      and twins[(current[change["after"]["url"]]["folder"], title)] > 1]
            waiting.update(dict.fromkeys(_url_history_key(change["after"]["url"]) for change in unsure))
            new = [change for change in new if change not in unsure]
        # Large imports are for manual comparison. Never split them into silent small batches.
        # Rebaseline legacy rules once. Even losing one of two copies of the
        # same URL can mean a replacement under a new record identity.
        ambiguous = src == "safari" and (not baseline.get("identified")
                                         or not Counter(baseline["urls"]) <= counts)
        if not ambiguous and 0 < len(new) <= min(25, store.MAX_PENDING - len(pending)):
            store.enqueue(db, owner, target, new, source=src)
        else:  # not copied by itself: said in the window, for Compare
            waiting.update(dict.fromkeys(_url_history_key(r["after"]["url"]) for r in new))
        state = _advance(baseline, data, counts)
        if waiting:
            open_ = {_url_history_key(url) for url in current if url not in unavailable}
            waiting = [key for key in waiting if key in open_]
        if waiting:
            state["waiting"] = waiting[-store.MAX_LINKS:]
        if follow:
            state["follow"] = follow
        if baseline != state:
            db.execute("UPDATE rules SET data=? WHERE owner=? AND source=? AND target=?",
                       (store.pack(state, owner), *where))


def safari_changed():
    """Refresh opt-in copy rules only after a complete export or browser check."""
    if not store.location().exists():
        return
    owner = store.active_owner()
    with store.transaction(owner) as db:
        data = safari_profile(owner)
        if data:
            smart_additions(db, owner, data)


def _history(db, owner, revisions):
    rows = db.execute("SELECT * FROM actions WHERE owner=? ORDER BY rowid DESC", (owner,)).fetchall()
    reversing = {row["inverse"] for row in rows if row["status"] in ("queued", "sent", "unknown")}
    for row in rows:
        change = store.unpack(row["data"], owner)
        # A short-lived preview for the UI only. Do not alter the authoritative
        # browser snapshot used for diff, conflict checks, backups or Undo.
        pending = row["status"] in ("queued", "sent")
        awaiting = (row["status"] == "done" and change.get("confirmed_on")
                    and revisions.get(row["profile"]) == change["confirmed_on"])
        preview = {k: change[k] for k in ("before", "after")} if pending or awaiting else None
        yield dict(token=row["token"], profile=row["profile"], kind=change["kind"], time=row["created"],
                   preview=preview,
                   status=row["status"], title=(change["after"] or change["before"])["title"],
                   undoable=row["status"] == "done" and row["token"] not in reversing and not row["inverse"])


class Organizer:
    """Open a fresh connection per call. Safe to use from a background reader."""

    def __init__(self, *, expected_account=None):
        self.owner = store.active_owner(expected_account)

    def mobile_import(self, operation, browser="", profile="", choice=None):
        from .mobile_import import transfer

        return transfer(self.owner, operation, browser, profile, choice)

    def favorites(self, operation, browser="", profile="", code=""):
        """Only an explicit pairing may enable the separate, read-only Chromium source."""
        import os
        import re

        from . import favorites_sender as sender

        if operation == "connect":
            roots = {"Edge": "Microsoft/Edge/User Data", "Chrome": "Google/Chrome/User Data"}
            store.require(browser in roots and re.fullmatch(r"Default|Profile [1-9][0-9]*", profile))
            path = Path(os.environ["LOCALAPPDATA"]) / roots[browser] / profile / "Bookmarks"
            sender.configure(self.owner, path, code)
        elif operation == "disconnect":
            sender.disconnect(self.owner)
        else:
            store.require(operation == "status")
        return sender.status(self.owner)

    def snapshot(self):
        safari = safari_profile(self.owner)
        with store.transaction(self.owner, write=False) as db:
            profiles = [store.unpack(row[0], self.owner) for row in db.execute(
                "SELECT data FROM profiles WHERE owner=? ORDER BY rowid", (self.owner,))]
            if safari:
                profiles.insert(0, safari)
            revisions = {p["id"]: p.pop("revision", None) for p in profiles}
            return dict(profiles=profiles, history=list(_history(db, self.owner, revisions)),
                        versions=[dict(row) for row in db.execute(
                            "SELECT token,profile,created AS time,size AS count FROM versions "
                            "WHERE owner=? ORDER BY rowid DESC", (self.owner,))],
                        smart=[list(row) for row in db.execute(
                            "SELECT source,target FROM rules WHERE owner=? AND target<>''", (self.owner,))],
                        waiting=self._waiting(db, {p["id"]: p for p in profiles}),
                        follow=self._following(db))

    def _following(self, db):
        """Browsers that also get Safari's edits and deletions, and how many deletions were too many at once."""
        rows = db.execute("SELECT target,data FROM rules WHERE owner=? AND source='safari' AND target<>''",
                          (self.owner,)).fetchall()
        states = ((row["target"], store.unpack(row["data"], self.owner).get("follow")) for row in rows)
        return [[target, state.get("many", 0)] for target, state in states if state]

    def _waiting(self, db, profiles):
        """How many links each rule left for the user, as both sides are now."""
        out = []
        for row in db.execute("SELECT * FROM rules WHERE owner=? AND target<>''", (self.owner,)).fetchall():
            source, target = row["source"], row["target"]
            keys = set(store.unpack(row["data"], self.owner).get("waiting", ()))
            keys.update(_url_history_key(store.unpack(a["data"], self.owner)["after"]["url"]) for a in db.execute(
                "SELECT data FROM actions WHERE owner=? AND source=? AND profile=? AND status IN ('stale','unknown')",
                (self.owner, source, target)))
            if not keys or source not in profiles or target not in profiles:
                continue
            there = {store.url_key(r["url"]) for r in profiles[target]["items"]}
            there.update(store.url_key(a["after"]["url"]) for a in store.pending(db, self.owner, target) if a["after"])
            here = _unique_links(profiles[source])[1]
            count = sum(_url_history_key(url) in keys for url in here if url not in there)
            if count:
                out.append([source, target, count])
        return out

    def queue(self, actions):
        store.require(0 < len(actions) <= store.MAX_PENDING)
        groups = defaultdict(list)
        for action in actions:
            groups[store.identifier(action["profile"])].append(action)
        with store.transaction(self.owner) as db:
            for key, group in groups.items():
                store.enqueue(db, self.owner, key, group)

    def cancel(self, token):
        with store.transaction(self.owner) as db:
            if not db.execute("UPDATE actions SET status='cancelled' WHERE token=? AND owner=? "
                              "AND status='queued'", (token, self.owner)).rowcount:
                raise store.Stale()

    def _action(self, db, token):
        row = db.execute("SELECT * FROM actions WHERE owner=? AND token=?", (self.owner, token)).fetchone()
        if not row:
            raise store.Stale()
        return row, store.unpack(row["data"], self.owner)

    def backup(self, token):
        with store.transaction(self.owner, write=False) as db:
            _, change = self._action(db, token)
            return {k: change[k] for k in ("before", "after")}

    def missing(self, token):
        """Preview missing links only. Never overwrite a renamed or moved bookmark."""
        with store.transaction(self.owner, write=False) as db:
            row = db.execute("SELECT profile,data FROM versions WHERE owner=? AND token=?",
                             (self.owner, token)).fetchone()
            if not row:
                raise store.Stale()
            key = row["profile"]
            try:
                old = store.unpack(row["data"], self.owner)
            except store.DamagedRecord:  # only this backup: nothing else is given up for it
                raise store.Stale() from None
            current = store.profile(db, self.owner, key)
            urls = store.index(current)[1]
            there = {(r["id"], r["stamp"]) for r in current["items"]}
            pending = store.pending(db, self.owner, key)
            urls.update(store.url_key(a["after"]["url"]) for a in pending if a["after"])
            proposals = []
            for item in old["items"]:
                if len(proposals) + len(pending) >= store.MAX_PENDING:
                    break
                url = store.url_key(item["url"])
                if url in urls or (item["id"], item["stamp"]) in there:
                    continue
                folder = item["folder"]
                if folder not in current["folders"] or old["stamps"].get(folder) != current["stamps"].get(folder):
                    folder = current["root"]
                proposals.append(dict(profile=key, kind="add", before=None,
                                      after=dict(title=item["title"], url=item["url"], folder=folder)))
                urls.add(url)
            return proposals

    def undo(self, token):
        with store.transaction(self.owner) as db:
            row, change = self._action(db, token)
            if row["status"] != "done" or row["inverse"] or db.execute(
                    "SELECT 1 FROM actions WHERE owner=? AND inverse=? AND status IN ('queued','sent','unknown')",
                    (self.owner, token)).fetchone():
                raise store.Stale()
            target = row["profile"]
            current = store.profile(db, self.owner, target)
            if any(k not in current["folders"] or current["stamps"].get(k) != stamp
                   for k, stamp in change["parents"].items()):
                raise store.Stale()
            copies = list(change.get("copies", []))
            if change["kind"] == "delete":
                # Copies that an Undo brought back meanwhile are not extra ones.
                url = store.url_key(change["before"]["url"])
                for other in db.execute("SELECT data FROM actions WHERE owner=? AND profile=? AND status='done' "
                                        "AND inverse<>''", (self.owner, target)):
                    after = store.unpack(other["data"], self.owner)["after"]
                    if after and store.url_key(after["url"]) == url and [after["id"], after["stamp"]] not in copies:
                        copies.append([after["id"], after["stamp"]])
            kind = {"add": "delete", "update": "update", "delete": "add"}[change["kind"]]
            store.enqueue(db, self.owner, target, [dict(kind=kind, before=change["after"], after=change["before"],
                                                       copies=copies)], inverse=token)

    def smart(self, source, target, enabled, follow=False):
        """follow: from Safari only, also carry edits and deletions of the links Smart Sync added."""
        store.identifier(target)
        store.require(source != target and not (follow and source != "safari"))
        with store.transaction(self.owner) as db:
            key = (self.owner, source, target)
            if not enabled:
                db.execute("DELETE FROM rules WHERE owner=? AND source=? AND target=?", key)
                db.execute("UPDATE actions SET status='cancelled' WHERE owner=? AND source=? AND profile=? "
                           "AND status='queued'", key)
                if source == "safari":
                    self._stop_following(db, target)
                return
            store.profile(db, self.owner, target)
            data = safari_profile(self.owner) if source == "safari" else store.profile(db, self.owner, source)
            if not data:
                raise store.Stale()
            state = _baseline(data)
            if source != "safari" or data["identified"]:
                known = _remember(db, self.owner, data)
                state.update({k: known[k] for k in ("retired", "missing_ids") if k in known})
            db.execute("INSERT OR IGNORE INTO rules VALUES(?,?,?,?)", (*key, store.pack(state, self.owner)))
            if source != "safari":
                return
            row = db.execute("SELECT data FROM rules WHERE owner=? AND source=? AND target=?", key).fetchone()
            state = store.unpack(row["data"], self.owner)
            if follow == ("follow" in state):
                return
            if follow:
                state["follow"] = bookmark_follow.start()
            else:
                del state["follow"]
                self._stop_following(db, target)
            db.execute("UPDATE rules SET data=? WHERE owner=? AND source=? AND target=?",
                       (store.pack(state, self.owner), *key))

    def _stop_following(self, db, target):
        db.execute("UPDATE actions SET status='cancelled' WHERE owner=? AND source=? AND profile=? "
                   "AND status='queued'", (self.owner, bookmark_follow.SOURCE, target))

    def export(self, path, items):
        from .bookmarks import Item, render
        from .i18n import t

        target = Path(path)
        store.require(target.suffix.lower() in (".htm", ".html") and items)
        links = [Item("", False, store.text(r["title"], 1024, empty=True), store.web(r["url"])) for r in items]
        page = render(links, t("Bookmarks"))
        if store.active_owner() != self.owner:
            raise PermissionError
        with target.open("x", encoding="utf-8") as stream:
            stream.write(page)
