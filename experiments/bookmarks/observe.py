"""Compare two in-memory raw zone snapshots. No login, data files or value logging.

This describes field shapes, not whether a field may be written. Never pass a
filtered UI tree here. Unknowns require stopping and reviewing the schema.
"""
from __future__ import annotations

import base64
import json
import zlib
from dataclasses import dataclass

from .probe import Halt
from .transport import FOLDER, LINK, _index, _same


@dataclass(frozen=True)
class Change:
    kind: str
    record_type: str
    changed: tuple[tuple[str, str], ...]
    tag_changed: bool


def _shape(key, field):
    if type(field) is not dict or set(field) != {"type", "value"}:
        raise Halt("Unexpected field metadata.")
    kind, value = field["type"], field["value"]
    if key in ("Title", "URL") and kind == "ENCRYPTED_BYTES" and type(value) is str:
        base64.b64decode(value, validate=True).decode("utf-8")
        return "ENCRYPTED_BYTES/base64/UTF-8"
    if key == "ParentFolder" and kind == "REFERENCE" and type(value) is dict:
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
    if set(row) - {"recordName", "recordType", "recordChangeTag", "fields", "deleted"}:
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
