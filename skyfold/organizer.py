"""Desktop bookmarks organizer. No network, direct browser profile access or Safari writes."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from . import bookmark_store as store
from . import native_host


def safari_profile(owner):
    """Use the same complete, account-checked cache as the read-only extension."""
    data = native_host.answer({"cmd": "bookmarks"})
    if not data.get("ok") or store.active_owner() != owner:
        return None
    try:
        updated = int(datetime.fromisoformat(data["updated"]).timestamp())
    except (TypeError, ValueError, OverflowError):
        updated = 0
    folders, links = {"root": "Safari"}, []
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
                    store.text(node["t"], 1024, empty=True)
                except ValueError:
                    continue
                links.append(dict(id=key, stamp="", title=node["t"], url=node["u"], index=n,
                                  folder=parent, changed=0))
    return dict(id="safari", browser="Safari", label="iCloud", updated=updated, scope="Safari",
                root="root", folders=folders, items=links)


def _baseline(data):
    return dict(urls=[store.url_key(row["url"]) for row in data["items"]],
                ids=[[row["id"], row["stamp"]] for row in data["items"]] if data["id"] != "safari" else [])


def smart_additions(db, owner, data):
    """Only previously unseen, unambiguous additions. Never chase a removal or edit."""
    src = data["id"]
    rules = db.execute("SELECT * FROM rules WHERE owner=? AND source=?", (owner, src)).fetchall()
    if not rules:
        return
    counts = Counter(store.url_key(r["url"]) for r in data["items"])
    current = {store.url_key(r["url"]): r for r in data["items"] if counts[store.url_key(r["url"])] == 1}
    # A -> B and B -> C are separate permissions. A copy just delivered to B
    # is not a new user bookmark to forward into C (e.g. a work profile).
    delivered = set()
    if src != "safari":
        for row in db.execute("SELECT data FROM actions WHERE owner=? AND profile=? "
                              "AND status IN ('sent','done','unknown')", (owner, src)):
            change = store.unpack(row["data"], owner)
            if change["kind"] == "add":
                delivered.add(store.url_key(change["after"]["url"]))
    for rule in rules:
        target = rule["target"]
        where = (owner, src, target)
        baseline = store.unpack(rule["data"], owner)
        ids, seen = set(map(tuple, baseline["ids"])), set(baseline["urls"])
        dest = store.profile(db, owner, target)
        unavailable = {store.url_key(r["url"]) for r in dest["items"]}
        # A queued auto-copy may outlive a browser process. Invalidate it if
        # the source changes again before the destination reconnects.
        for row in db.execute("SELECT token,data FROM actions WHERE owner=? AND source=? AND profile=? "
                              "AND status='queued'", where):
            after = store.unpack(row["data"], owner)["after"]
            original = current.get(after["url"])
            if not original or original["title"] != after["title"]:
                db.execute("UPDATE actions SET status='cancelled' WHERE token=?", (row["token"],))
        pending = store.pending(db, owner, target)
        unavailable.update(store.url_key(a["after"]["url"]) for a in pending if a["after"])
        new = [dict(kind="add", after=dict(title=r["title"], url=url, folder=dest["root"]))
               for url, r in current.items()
               if url not in seen and url not in delivered and url not in unavailable
               and (r["id"], r["stamp"]) not in ids]
        # Large imports are for manual comparison. Never split them into silent small batches.
        # The Safari export has no stable local IDs. A removal alongside a
        # new URL might be an edit. Leave that comparison for manual review.
        ambiguous = src == "safari" and not seen.issubset(counts)
        if not ambiguous and 0 < len(new) <= min(25, store.MAX_PENDING - len(pending)):
            store.enqueue(db, owner, target, new, source=src)
        state = _baseline(data)
        if baseline != state:
            db.execute("UPDATE rules SET data=? WHERE owner=? AND source=? AND target=?",
                       (store.pack(state, owner), *where))


def safari_changed():
    """Refresh opt-in copy rules only after a complete export or browser check."""
    if not store.location().exists():
        return
    owner = store.active_owner()
    with store.transaction(owner) as db:
        if db.execute("SELECT 1 FROM rules WHERE owner=? AND source='safari'", (owner,)).fetchone():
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
                            "SELECT source,target FROM rules WHERE owner=?", (self.owner,))])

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
            old = store.unpack(row["data"], self.owner)
            current = store.profile(db, self.owner, key)
            by_id, urls = store.index(current)
            pending = store.pending(db, self.owner, key)
            urls.update(store.url_key(a["after"]["url"]) for a in pending if a["after"])
            proposals = []
            for item in old["items"]:
                if len(proposals) + len(pending) >= store.MAX_PENDING:
                    break
                url = store.url_key(item["url"])
                if url in urls or item["id"] in by_id:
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
            kind = {"add": "delete", "update": "update", "delete": "add"}[change["kind"]]
            store.enqueue(db, self.owner, target, [dict(kind=kind, before=change["after"], after=change["before"],
                                                       copies=change.get("copies", []))], inverse=token)

    def smart(self, source, target, enabled):
        store.identifier(target)
        store.require(source != target)
        with store.transaction(self.owner) as db:
            key = (self.owner, source, target)
            if not enabled:
                db.execute("DELETE FROM rules WHERE owner=? AND source=? AND target=?", key)
                db.execute("UPDATE actions SET status='cancelled' WHERE owner=? AND source=? AND profile=? "
                           "AND status='queued'", key)
                return
            store.profile(db, self.owner, target)
            data = safari_profile(self.owner) if source == "safari" else store.profile(db, self.owner, source)
            if not data:
                raise store.Stale()
            db.execute("INSERT OR IGNORE INTO rules VALUES(?,?,?,?)", (*key, store.pack(_baseline(data), self.owner)))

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
