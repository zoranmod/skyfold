"""Account-bound, local-only storage for browser snapshots and reversible operations.

UI and native-messaging hosts are different processes. Commit a dispatch before
returning it, never infer success from a pipe write, never replay a dispatched edit.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
import zlib
from contextlib import contextmanager
from functools import lru_cache
from urllib.parse import quote, urlsplit

from . import config, native_host

BROWSERS = {"Edge", "Chrome", "Firefox", "Brave", "Vivaldi", "Opera", "Opera GX", "Chromium"}
MAX_LINKS = 100_000
MAX_PENDING = 1000
MAX_HISTORY = 500


class Stale(ValueError):
    """The reviewed version or connection changed."""


def require(ok):
    if not ok:
        raise ValueError("Invalid bookmark data")


def text(value, maximum, *, empty=False):
    require(isinstance(value, str) and (empty or value) and len(value) <= maximum and "\0" not in value)
    value.encode("utf-8")  # reject lone surrogates before persistence
    return value


def identifier(value):
    require(re.fullmatch("[0-9a-f]{32}", text(value, 32)))
    return value


def web(value):
    url = text(value, 8192)
    require(not any(ord(c) <= 32 or ord(c) == 127 for c in url) and "\\" not in url)
    parts = urlsplit(url)
    require(parts.scheme in ("https", "http") and parts.hostname and parts.username is None
            and parts.password is None and parts.port != 0)
    return url


def _escape(part, extra):
    # Like a browser: percent-encode non-ASCII, controls and a few reserved signs, keep existing %XX.
    return "".join(quote(c, safe="") if not 32 < ord(c) < 127 or c in extra else c for c in part)


@lru_cache(maxsize=262144)
def url_key(url):
    """The address as a browser stores it (WHATWG form), so both sides compare equal.

    A browser lowercases the scheme and host, converts an international host to
    punycode, drops a default port, adds a bare host's "/" and percent-encodes
    non-ASCII text. A raw "https://de.wikipedia.org/wiki/Über" read from Safari is
    stored by Edge as ".../wiki/%C3%9Cber". Query strings and fragments stay intact.
    """
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https") or not parts.netloc or "@" in parts.netloc:
            return url
        host = parts.hostname or ""
        if not host.isascii():
            host = host.encode("idna").decode("ascii")
        if ":" in host:
            host = f"[{host}]"
        port = parts.port
    except (ValueError, UnicodeError):
        return url
    if port is not None and port != {"http": 80, "https": 443}[scheme]:
        host += f":{port}"
    head, hash_, fragment = url.partition("#")
    out = f"{scheme}://{host}" + _escape(parts.path or "/", '"<>`{} ')
    if "?" in head:
        out += "?" + _escape(parts.query, "\"<>' ")
    if hash_:
        out += "#" + _escape(fragment, '"<>` ')
    return out


def item(raw):
    require(isinstance(raw, dict))
    pos = raw.get("index")
    require(type(pos) is int and 0 <= pos <= 2**31 - 1)
    return dict(id=text(raw.get("id"), 128), stamp=text(raw.get("stamp"), 128, empty=True),
                title=text(raw.get("title"), 1024, empty=True), folder=text(raw.get("folder"), 128),
                url=web(raw["url"]) if raw.get("url") != "" else "", index=pos)


def same(a, b):
    # A sibling add/remove shifts indices even when this item is unchanged.
    return a is not None and b is not None and all(a[k] == b[k] for k in ("id", "stamp", "folder", "title", "url"))


def _epoch():
    return config.PRIVATE_DIR / "bookmark-connection"


def active_owner(expected_account=None):
    from . import auth

    settings = config.Settings.load(strict=True)
    if not settings.bookmarks_enabled or auth.signed_out() or not settings.apple_id.strip():
        raise PermissionError("Bookmarks disabled")
    identity = native_host.cache_owner(settings.apple_id)
    if expected_account is not None and identity != native_host.cache_owner(expected_account):
        raise PermissionError
    # A separate revocation marker lets sign-out invalidate an old outbox even
    # when a browser process temporarily holds the SQLite write lock.
    generation = _generation(_epoch())
    return hashlib.sha256((identity + identifier(generation)).encode()).hexdigest()


def _generation(path):
    """Read the marker, or create it whole. A crash never leaves a half-written one behind."""
    try:
        generation = path.read_text(encoding="ascii")
    except (FileNotFoundError, UnicodeDecodeError):
        generation = ""
    if re.fullmatch("[0-9a-f]{32}", generation):
        return generation
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
    temp.write_text(secrets.token_hex(16), encoding="ascii")
    try:
        if path.exists():
            # Empty or damaged (e.g. power loss right after creating it). Nothing could be stored
            # under it, because no owner was ever derived from it.
            os.replace(temp, path)
        else:
            try:
                os.link(temp, path)  # all or nothing; another process may win the race
            except FileExistsError:
                pass
    finally:
        temp.unlink(missing_ok=True)
    return path.read_text(encoding="ascii")


def _protect(raw, entropy):
    import win32crypt

    return win32crypt.CryptProtectData(raw, "Skyfold", entropy, None, None, 1)


def _unprotect(raw, entropy):
    import win32crypt

    return win32crypt.CryptUnprotectData(raw, entropy, None, None, 1)[1]


def pack(value, owner):
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
    return _protect(zlib.compress(raw, 1), owner.encode())


def unpack(blob, owner):
    return json.loads(zlib.decompress(_unprotect(blob, owner.encode())))


def location():
    return config.PRIVATE_DIR / "bookmark-organizer.sqlite3"


_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS bindings(owner TEXT PRIMARY KEY, secret TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS profiles(owner TEXT, id TEXT, data BLOB, PRIMARY KEY(owner,id))",
    "CREATE TABLE IF NOT EXISTS parts(owner TEXT, id TEXT, batch TEXT, part INTEGER, data BLOB,"
    " PRIMARY KEY(owner,id,part))",
    "CREATE TABLE IF NOT EXISTS actions(token TEXT PRIMARY KEY, owner TEXT, profile TEXT, status TEXT,"
    " created INTEGER, source TEXT, inverse TEXT, data BLOB)",
    "CREATE INDEX IF NOT EXISTS work ON actions(owner,profile,status)",
    "CREATE TABLE IF NOT EXISTS rules(owner TEXT, source TEXT, target TEXT, data BLOB,"
    " PRIMARY KEY(owner,source,target))",
    "CREATE TABLE IF NOT EXISTS versions(token TEXT PRIMARY KEY, owner TEXT, profile TEXT, "
    "created INTEGER, size INTEGER, data BLOB)",
)


@contextmanager
def transaction(owner, *, write=True):
    if active_owner() != owner:
        raise PermissionError
    path = location()
    path.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='versions'").fetchone():
            for ddl in _SCHEMA:
                db.execute(ddl)
        yield db
        if active_owner() != owner:
            raise PermissionError
        if write:
            # Include cancellations and stale reviews even if no browser returns an ACK.
            db.execute("DELETE FROM actions WHERE rowid IN (SELECT rowid FROM actions WHERE owner=? "
                       "AND status NOT IN ('queued','sent') AND token NOT IN (SELECT inverse FROM actions "
                       "WHERE owner=? AND status IN ('queued','sent')) ORDER BY rowid DESC LIMIT -1 OFFSET ?)",
                       (owner, owner, MAX_HISTORY))
        db.commit()
    finally:
        db.close()  # rollback on any failure


def retire():
    """Revoke connections on service disable/sign-out. Never resume an old outbox."""
    path = location()
    _epoch().unlink(missing_ok=True)
    from . import favorites_sender

    try:
        favorites_sender.revoke()
    except OSError:
        # The retired epoch already prevents an old pairing from sending.
        pass
    if not path.is_file():
        return
    db = sqlite3.connect(path, timeout=2)
    try:
        with db:
            # This file belongs to the current Windows user. Skyfold has one active account.
            db.execute("DROP TABLE IF EXISTS mobile_import")
            db.execute(_SCHEMA[-1])
            for table in ("rules", "actions", "parts", "profiles", "bindings", "versions"):
                db.execute("DELETE FROM " + table)
    finally:
        db.close()


def profile(db, owner, key):
    row = db.execute("SELECT data FROM profiles WHERE owner=? AND id=?", (owner, key)).fetchone()
    if row is None:
        raise Stale()
    return unpack(row[0], owner)


def snapshot_profile(meta, rows, old):
    """Build a complete profile or reject the entire transfer, including orphan links."""
    require(len(rows) <= MAX_LINKS)
    now = int(time.time())
    root = meta["root"]
    nodes = {r["id"]: r for r in rows}
    require(len(nodes) == len(rows) and root not in nodes)
    folders = {root: "" if root == "@all" else meta["scope"]}
    before = {r["id"]: r for r in old["items"]} if old else {}
    leaves = []
    for node in rows:
        path = []
        key = node["folder"] if node["url"] else node["id"]
        while key not in folders:
            require(key in nodes and not nodes[key]["url"] and len(path) < 128)
            path.append(key)
            key = nodes[key]["folder"]
        while path:
            key = path.pop()
            parent = folders[nodes[key]["folder"]]
            name = nodes[key]["title"]
            folders[key] = (parent + " / " + name) if parent else name
            require(len(folders[key]) <= 4096)
        if node["url"]:
            saved = before.get(node["id"])
            node["changed"] = saved["changed"] if same(node, saved) else now
            leaves.append(node)
    return dict(meta, updated=now, items=leaves, folders=folders,
                stamps={k: nodes[k]["stamp"] for k in folders if k != root})


def index(data):
    return {r["id"]: r for r in data["items"]}, {url_key(r["url"]) for r in data["items"]}


def _siblings(data, row):
    url = url_key(row["url"])
    return sorted([r["id"], r["stamp"]] for r in data["items"]
                  if r["id"] != row["id"] and url_key(r["url"]) == url)


def valid_action(command, data, lookup):
    by_id, urls = lookup
    before, after = command["before"], command["after"]
    if before and not same(before, by_id.get(before["id"])):
        return False
    if after:
        if after["folder"] not in data["folders"]:
            return False
        if command.get("restore"):
            if _siblings(data, after) != command["copies"]:
                return False
        elif (not before or url_key(before["url"]) != url_key(after["url"])) and url_key(after["url"]) in urls:
            return False
    for key, stamp in command["parents"].items():
        if key not in data["folders"] or data["stamps"].get(key) != stamp:
            return False
    return True


def pending(db, owner, key):
    return [unpack(row[0], owner) for row in db.execute(
        "SELECT data FROM actions WHERE owner=? AND profile=? AND status IN ('queued','sent')", (owner, key))]


def enqueue(db, owner, key, requests, *, source="", inverse=""):
    """One transaction for the reviewed batch. Validate against stored complete versions."""
    data = profile(db, owner, key)
    lookup = index(data)
    reserved = pending(db, owner, key)
    require(0 < len(requests) <= MAX_PENDING - len(reserved))
    touched = {a["before"]["id"] for a in reserved if a["before"]}
    additions = {url_key(a["after"]["url"]) for a in reserved if a["after"]}
    for request in requests:
        kind = request["kind"]
        require(kind in ("add", "update", "delete"))
        before, after = request.get("before"), request.get("after")
        require((before is None) == (kind == "add") and (after is None) == (kind == "delete"))
        if before is not None:
            before = item(before)
            require(before["url"] and before["id"] not in touched)
            touched.add(before["id"])
        if after is not None:
            restore = bool(inverse and kind == "add")
            address = web(after["url"])
            after = dict(title=text(after["title"], 1024, empty=True), url=address if restore else url_key(address),
                         folder=text(after["folder"], 128), id=before["id"] if before else "",
                         stamp=before["stamp"] if before else "",
                         index=before["index"] if before else after["index"] if restore else -1)
            if not before or url_key(before["url"]) != url_key(address):
                require(url_key(address) not in additions)
                additions.add(url_key(address))
        positions = {v["folder"]: data["stamps"].get(v["folder"]) for v in (before, after) if v}
        command = dict(kind=kind, before=before, after=after, parents=positions)
        if source == "safari":
            require(kind == "add")
            command["safari_key"] = request["source_id"]
        if kind == "delete":
            command["copies"] = _siblings(data, before)
        elif inverse and kind == "add":
            command["restore"] = True
            command["copies"] = request["copies"]
        if not valid_action(command, data, lookup):
            raise Stale()
        db.execute("INSERT INTO actions VALUES (?,?,?,?,?,?,?,?)",
                   (secrets.token_hex(16), owner, key, "queued", int(time.time()), source, inverse,
                    pack(command, owner)))
