"""Small, individually framed exchanges with the browser extension."""
from __future__ import annotations

import json
import secrets

from . import bookmark_follow, bookmark_store as store
from .organizer import _remember, safari_candidates, safari_profile, smart_additions, source_matches


def _release(db, owner, profile):
    key = profile["id"]
    # A new complete read closes the previous delivery. No ACK means the
    # browser might have edited a bookmark before its process was terminated.
    db.execute("UPDATE actions SET status='unknown' WHERE owner=? AND profile=? AND status='sent'",
               (owner, key))
    result = []
    lookup = store.index(profile)
    safari = None
    checked_safari = False
    followed = None
    for row in db.execute("SELECT token,data,source FROM actions WHERE owner=? AND profile=? "
                          "AND status='queued' ORDER BY rowid", (owner, key)):
        command = store.unpack(row["data"], owner)
        if row["source"] == "safari":
            if not checked_safari:
                safari = safari_candidates(owner)
                checked_safari = True
            if safari is None:
                continue  # no verified cache yet, keep other commands independent
            if not source_matches(command, safari, safari=True):
                db.execute("UPDATE actions SET status='cancelled' WHERE token=?", (row["token"],))
                continue
        elif row["source"] == bookmark_follow.SOURCE:
            followed = followed or safari_profile(owner) or dict(identified=False)
            if not followed["identified"]:
                continue
            if not bookmark_follow.still_due(command, followed):
                db.execute("DELETE FROM actions WHERE token=?", (row["token"],))  # (planned anew if it is due)
                continue
        if not store.valid_action(command, profile, lookup):
            db.execute("UPDATE actions SET status='stale' WHERE token=?", (row["token"],))
            continue
        db.execute("UPDATE actions SET status='sent' WHERE token=?", (row["token"],))
        command.pop("parents")
        command.pop("safari_key", None)
        command.pop("source_id", None)
        command.pop("copies", None)
        result.append(dict(command, token=row["token"]))
        if len(result) == 5:
            break
    return result


KEEP_VERSIONS = 10


def _thin_versions(db, owner, key, count, now):
    """At most ten earlier versions, chosen so that a burst of small changes can't push out the one that
    matters: the newest three, those right before many links went away, then the first of each hour
    (of each day, when older than a day)."""
    rows = db.execute("SELECT rowid,created,size FROM versions WHERE owner=? AND profile=? ORDER BY rowid DESC",
                      (owner, key)).fetchall()
    keep = [r["rowid"] for r in rows[:3]]
    after = count
    drops = []
    for r in rows:
        if r["size"] - after >= max(5, r["size"] // 10):
            drops.append(r["rowid"])
        after = r["size"]
    keep += drops[:3]
    first = {}
    for r in rows:  # newest to oldest: the last one written is the first of its hour or day
        recent = now - r["created"] < 24 * 3600
        first[(recent, r["created"] // (3600 if recent else 86400))] = r["rowid"]
    keep += first.values()
    keep += [r["rowid"] for r in rows]
    chosen = list(dict.fromkeys(keep))[:KEEP_VERSIONS]
    for r in rows:
        if r["rowid"] not in chosen:
            db.execute("DELETE FROM versions WHERE rowid=?", (r["rowid"],))


def _chunk(db, owner, key, msg, previous):
    """Stage chunks in strict order. Never publish or diff a partial tree."""
    batch = store.identifier(msg["batch"])
    part, total = msg["part"], msg["total"]
    store.require(type(part) is int and type(total) is int and 0 <= part < total <= 256)
    store.require(msg["browser"] in store.BROWSERS and isinstance(msg["items"], list))
    store.require(len(json.dumps(msg["items"], ensure_ascii=False, separators=(",", ":")).encode()) <= 256 * 1024)
    meta = dict(id=key, root=msg["root"], browser=msg["browser"], label=store.text(msg["label"], 80),
                scope=store.text(msg["scope"], 256, empty=True))
    if msg["root"] == "@all":
        meta["defaultFolder"] = store.text(msg.get("defaultFolder"), 128)
        store.require(meta["defaultFolder"] != "@all")
    info = dict(meta=meta, total=total, pull=msg.get("pull", True))
    store.require(type(info["pull"]) is bool)
    if previous and (meta["browser"] != previous["browser"] or
                     meta.get("defaultFolder") != previous.get("defaultFolder")):
        raise store.Stale()
    if part == 0:
        db.execute("DELETE FROM parts WHERE owner=? AND id=?", (owner, key))
    elif db.execute("SELECT COUNT(*) FROM parts WHERE owner=? AND id=? AND batch=?",
                    (owner, key, batch)).fetchone()[0] != part:
        raise store.Stale()
    items = [store.item(row) for row in msg["items"]]
    if part + 1 < total:
        db.execute("INSERT INTO parts VALUES (?,?,?,?,?)",
                   (owner, key, batch, part, store.pack([info, items], owner)))
        return []
    rows = []
    for record in db.execute("SELECT data FROM parts WHERE owner=? AND id=? AND batch=? ORDER BY part",
                             (owner, key, batch)):
        start, chunk = store.unpack(record[0], owner)
        store.require(start == info and len(rows) + len(chunk) <= store.MAX_LINKS)
        rows.extend(chunk)
    rows.extend(items)
    data = store.snapshot_profile(meta, rows, previous)
    # ACK and the extension's post-write snapshot are separate transactions.
    # A timestamp cannot distinguish snapshots within one second.
    data["revision"] = secrets.token_hex(16)
    if msg["root"] == "@all":
        # The browser's virtual tree root is never a writable destination.
        store.require(any(r["id"] == meta["defaultFolder"] and not r["url"] and
                          r["folder"] == "@all" for r in rows))
        store.require(not any(r["folder"] == "@all" and r["url"] for r in rows))
        data["root"] = meta["defaultFolder"]
        del data["folders"]["@all"]
    db.execute("DELETE FROM parts WHERE owner=? AND id=?", (owner, key))
    if previous and previous["items"] and (previous["items"] != data["items"] or
                                            previous["folders"] != data["folders"]):
        # Keep the actual previous ciphertext, never a partially assembled tree.
        db.execute("INSERT INTO versions SELECT ?,owner,id,?,?,data FROM profiles WHERE owner=? AND id=?",
                   (secrets.token_hex(16), previous["updated"], len(previous["items"]), owner, key))
        _thin_versions(db, owner, key, len(data["items"]), data["updated"])
    db.execute("INSERT INTO profiles VALUES(?,?,?) ON CONFLICT(owner,id) DO UPDATE SET data=excluded.data",
               (owner, key, store.pack(data, owner)))
    if previous:
        smart_additions(db, owner, data)
    else:
        _remember(db, owner, data)
    if not info["pull"] or store.config.Settings.load(strict=True).paused:
        return []
    return _release(db, owner, data)


def _ack(db, owner, profile, msg):
    key, token = profile["id"], store.identifier(msg["token"])
    row = db.execute("SELECT * FROM actions WHERE owner=? AND profile=? AND token=? AND status='sent'",
                     (owner, key, token)).fetchone()
    if not row:
        raise store.Stale()
    command = store.unpack(row["data"], owner)
    result = msg["result"]
    store.require(result in ("ok", "stale", "unknown"))
    if result == "ok":
        after = command["after"]
        if after is None:
            store.require(msg["item"] is None)
        else:
            verified = store.item(msg["item"])
            if command["kind"] == "add":
                store.require(not any(v["id"] == verified["id"] for v in profile["items"])
                              and verified["id"] not in profile["folders"])
                after.update(id=verified["id"], stamp=verified["stamp"])
            # (a browser may write the same address in another way than it was sent)
            store.require(store.same(dict(after, url=verified["url"]), verified)
                          and store.same_address(after["url"], verified["url"]))
            command["after"] = verified
        result = "done"
        command["confirmed_on"] = profile.get("revision")
        if row["inverse"]:
            db.execute("UPDATE actions SET status='undone' WHERE owner=? AND token=?",
                       (owner, row["inverse"]))
    db.execute("UPDATE actions SET status=?, data=? WHERE token=?", (result, store.pack(command, owner), token))


def _exchange(msg):
    owner = store.active_owner()
    key = store.identifier(msg["profile"])
    root = store.text(msg["root"], 128)
    op = msg["op"]
    with store.transaction(owner) as db:
        db.execute("INSERT OR IGNORE INTO bindings VALUES(?,?)", (owner, secrets.token_hex(32)))
        secret = db.execute("SELECT secret FROM bindings WHERE owner=?", (owner,)).fetchone()[0]
        check = op in ("check", "hello")
        if msg.get("owner") != secret and not (check and msg.get("owner") == ""):
            raise PermissionError
        response = dict(ok=True, owner=secret)
        # Intermediate chunks are private staging rows. Validate the binding
        # and tree against the latest complete profile on the final chunk.
        # Decrypting the entire previous tree per frame makes large syncs quadratic.
        staging = (op == "snapshot" and type(msg.get("part")) is int and
                   type(msg.get("total")) is int and msg["part"] + 1 < msg["total"])
        data = None
        if not staging:
            try:
                data = store.profile(db, owner, key)
            except store.Stale:
                pass
        if data and ("@all" if "defaultFolder" in data else data["root"]) != root:
            raise store.Stale()
        if check:
            return response
        if op == "snapshot":
            response["actions"] = _chunk(db, owner, key, msg, data)
        elif op == "ack" and data:
            _ack(db, owner, data, msg)
        elif op == "disconnect":
            db.execute("DELETE FROM profiles WHERE owner=? AND id=?", (owner, key))
            db.execute("DELETE FROM versions WHERE owner=? AND profile=?", (owner, key))
            db.execute("DELETE FROM parts WHERE owner=? AND id=?", (owner, key))
            # What already went from here to another browser stays in that browser's history. It also tells
            # that the copy there isn't a new bookmark of its own, to be passed on to a third one.
            db.execute("DELETE FROM actions WHERE owner=? AND (profile=? OR source=? AND status NOT IN "
                       "('sent','done','unknown'))", (owner, key, key))
            db.execute("DELETE FROM rules WHERE owner=? AND (source=? OR target=?)", (owner, key, key))
        else:
            raise ValueError
        return response


def _reply(msg):
    try:
        return _exchange(msg)
    except PermissionError:
        code = "account"
    except store.Stale:
        code = "stale"
    except (TypeError, KeyError, ValueError, RecursionError, OverflowError):
        code = "invalid"
    except Exception:
        # Neither browser errors nor filesystem details belong in the popup.
        code = "unavailable"
    return {"ok": False, "error": code}


def respond(msg):
    if "requestId" in msg:
        try:
            store.identifier(msg["requestId"])
        except ValueError:
            return {"ok": False, "error": "invalid"}
    result = _reply(msg)
    if "requestId" in msg:
        result["requestId"] = msg["requestId"]
    return result
