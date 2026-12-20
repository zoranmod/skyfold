"""Compare two in-memory raw zone snapshots. No login, data files or value logging.

This describes field shapes, not whether a field may be written. Never pass a
filtered UI tree here. Unknowns require stopping and reviewing the schema.
"""
from __future__ import annotations

import base64
import json
import zlib
from dataclasses import dataclass

from .probe import TOP, Halt
from .readers import bm
from .transport import FOLDER, LINK, _index, _same


@dataclass(frozen=True)
class Change:
    kind: str
    record_type: str
    changed: tuple[tuple[str, str], ...]
    tag_changed: bool


# Only known field names can leave the observer. Never return raw field contents,
# opaque identifiers, account metadata, generation counters or bookmark text.
_GROUPS = {
    "PreviewTextAndHasUserDefinedPreviewText",
    "DateAdded", "FeatureText", "ImageURL", "MinimumAPIVersion", "ParentAndPosition",
    "ShowIconOnly", "TitleURLAndIdentityHash", "TitleAndIdentityHash", "TopicTitle", "IsTabGroup",
}
_OPAQUE = {"DateAdded", "FeatureText", "ImageURL", "PreviewText", "ShowIconOnly", "TopicTitle"}


def _shape(key, field):
    if type(field) is not dict or set(field) != {"type", "value"}:
        raise Halt("Unexpected field metadata.")
    kind, value = field["type"], field["value"]
    for suffix, expected, cls in (("_generation", "NUMBER_INT64", int), ("_deviceIdentifier", "STRING", str)):
        if key.endswith(suffix) and key.removesuffix(suffix) in _GROUPS and kind == expected and type(value) is cls:
            return expected
    if key in _OPAQUE and kind == "ENCRYPTED_BYTES" and type(value) is str:
        base64.b64decode(value, validate=True)
        return "ENCRYPTED_BYTES"
    if key == "IdentityHash" and kind == "BYTES" and type(value) is str:
        if base64.b64decode(value, validate=True):
            return "BYTES"
    if key in ("MinimumAPIVersion", "IsTabGroup", "HasUserDefinedPreviewText") and kind == "NUMBER_INT64" and type(value) is int:
        return kind
    if key in ("Title", "URL") and kind == "ENCRYPTED_BYTES" and type(value) is str:
        base64.b64decode(value, validate=True).decode("utf-8")
        return "ENCRYPTED_BYTES/base64/UTF-8"
    if key == "ParentFolder" and kind == "REFERENCE" and type(value) is dict:
        zone = value.get("zoneID")
        if (set(value) == {"recordName", "action", "zoneID"} and value["action"] == "NONE"
                and type(value["recordName"]) is str and value["recordName"] and type(zone) is dict
                and set(zone) == {"zoneName", "zoneType", "ownerRecordName"}
                and zone["zoneName"] == "Bookmarks" and zone["zoneType"] == "REGULAR_CUSTOM_ZONE"
                and type(zone["ownerRecordName"]) is str and zone["ownerRecordName"]):
            return "REFERENCE/NONE/Bookmarks"
        if (set(value) <= {"recordName", "action"} and type(value.get("recordName")) is str
                and value["recordName"] and value.get("action", "VALIDATE") == "VALIDATE"):
            return "REFERENCE/VALIDATE" if "action" in value else "REFERENCE"
    if key == "Position" and kind == "BYTES" and type(value) is str:
        data = base64.b64decode(value, validate=True)
        dec = zlib.decompressobj()
        raw = dec.decompress(data, 65536)
        if not dec.eof or dec.unused_data:
            raise Halt("Invalid or oversized position.")
        position = json.loads(raw)
        if position == {}:
            return "BYTES/base64/zlib/empty"
        if set(position) != {"default"} or set(position["default"]) != {"sortValues"}:
            raise Halt("Unknown position shape.")
        entries = position["default"]["sortValues"]
        if (type(entries) is list and entries and all(type(entry) is dict and
                set(entry) == {"changeID", "deviceIdentifier", "sortValue"} and
                type(entry["changeID"]) is int and type(entry["deviceIdentifier"]) is str and
                type(entry["sortValue"]) is int for entry in entries)):
            return "BYTES/base64/zlib/default.sortValues"
    if key == "DateAdded" and kind == "TIMESTAMP" and type(value) is int:
        return "TIMESTAMP"
    if key == "Deleted" and kind == "INT64" and type(value) is int and value in (0, 1):
        return "INT64"
    raise Halt("Unknown field, type or encoding.")


def _describe(row):
    if row is None:
        return {}
    for key in ("created", "modified"):
        if key in row:
            stamp = row[key]
            if (type(stamp) is not dict or set(stamp) != {"timestamp", "userRecordName", "deviceID"}
                    or type(stamp["timestamp"]) is not int or type(stamp["userRecordName"]) is not str
                    or type(stamp["deviceID"]) is not str):
                raise Halt("Unexpected record timestamp.")
    if row.get("pluginFields", {}) != {}:
        raise Halt("Unexpected plug-in metadata.")
    if set(row) - {"recordName", "recordType", "recordChangeTag", "fields", "deleted",
                   "created", "modified", "pluginFields"}:
        raise Halt("Unknown record metadata.")
    if row.get("deleted") is True and "fields" not in row:
        return {"deleted": "tombstone"}
    if "deleted" in row and row["deleted"] is not False:
        raise Halt("Unexpected deletion marker.")
    if row.get("recordType") not in (FOLDER, LINK) or not isinstance(row.get("recordChangeTag"), str):
        raise Halt("Unexpected record type or version.")
    fields = row["fields"]
    if not row["recordChangeTag"].strip() or type(fields) is not dict or not fields:
        raise Halt("Incomplete record.")
    return {key: _shape(key, field) for key, field in fields.items()}


def check_new_top_folder(before: list, after: list, expected: str) -> Change:
    """Observe a manually created empty folder, never grant ownership of it.

    A single new folder can be a temporary name or under a protected parent.
    The rendered tree alone is insufficient: orphans also appear at its top.
    """
    result = observe(before, after)
    if result.kind != "created" or result.record_type != FOLDER or not expected.strip():
        raise Halt("Expected one new folder.")
    old, new = _index(before), _index(after)
    key, = new.keys() - old.keys()
    fields = new[key]["fields"]
    if (dict(result.changed).get("ParentFolder") != "REFERENCE/NONE/Bookmarks"
            or fields["ParentFolder"]["value"]["recordName"] != TOP):
        raise Halt("Unexpected parent.")
    if bm._text(fields.get("Title")) != expected:
        raise Halt("Unexpected title.")
    try:
        has_children = any(
            row.get("fields", {}).get("ParentFolder", {}).get("value", {}).get("recordName") == key
            for row in before if not row.get("deleted")
        )
        matches = [item for item in bm.build(after) if item.is_folder and item.title == expected]
    except Exception:
        raise Halt("Incomplete folder tree.") from None
    if has_children or len(matches) != 1 or matches[0].name != key or matches[0].children:
        raise Halt("Expected a unique empty folder at the top.")
    return result


def check_new_link(before: list, after: list, folder_id: str, title: str, url: str) -> Change:
    """Read-only check of one device-created link in a known, previously empty folder."""
    result = observe(before, after)
    if result.kind != "created" or result.record_type != LINK or not title or not url:
        raise Halt("Expected one new bookmark.")
    old, new = _index(before), _index(after)
    key, = new.keys() - old.keys()
    fields = new[key]["fields"]
    if (dict(result.changed).get("ParentFolder") != "REFERENCE/NONE/Bookmarks"
            or fields["ParentFolder"]["value"]["recordName"] != folder_id
            or bm._text(fields.get("Title")) != title or bm._text(fields.get("URL")) != url):
        raise Halt("Unexpected bookmark or destination.")
    try:
        folder = old[folder_id]
        if (folder["recordType"] != FOLDER or folder.get("deleted")
                or folder["fields"]["ParentFolder"]["value"]["recordName"] != TOP):
            raise Halt("Expected a live top-level folder.")
        children = [row["recordName"] for row in after if not row.get("deleted")
                    and row.get("fields", {}).get("ParentFolder", {}).get("value", {}).get("recordName") == folder_id]
        parent, = [node for node in bm.build(after) if node.name == folder_id and node.is_folder]
        child, = parent.children
    except Exception:
        raise Halt("Expected one visible bookmark in the observed folder.") from None
    if children != [key] or child.name != key or child.is_folder or child.title != title or child.url != url:
        raise Halt("Unexpected contents of observed folder.")
    return result


def observe(before: list, after: list) -> Change:
    """Exactly one identity must differ. Never return titles, addresses, IDs or version values."""
    try:
        a, b = _index(before), _index(after)
        changed = [k for k in a.keys() | b.keys() if not _same(a.get(k), b.get(k))]
        if len(changed) != 1:
            raise Halt("Expected exactly one changed identity.")
        key, = changed
        old, new = a.get(key), b.get(key)
        prev, now = _describe(old), _describe(new)
        record_type = (old or new)["recordType"]
        if record_type not in (FOLDER, LINK) or (new or {}).get("recordType", record_type) != record_type:
            raise Halt("Record type changed.")
        if new is None:
            raise Halt("Missing record. Disappearance alone does not prove deletion.")
        tag_changed = bool(old and old.get("recordChangeTag") != new.get("recordChangeTag"))
        if old and not tag_changed:
            raise Halt("Expected a changed version.")
        if new.get("deleted"):
            return Change("deleted", record_type, (("deleted", "tombstone"),), tag_changed)
        prior = (old or {}).get("fields", {})
        delta = tuple((k, now.get(k, "removed")) for k in sorted(prev.keys() | now.keys())
                      if not _same(prior.get(k), new["fields"].get(k)))
        return Change("modified" if old else "created", record_type, delta, tag_changed)
    except Halt:
        raise
    except Exception:
        raise Halt("Unrecognized zone data.") from None
