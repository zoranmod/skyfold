"""One empty folder trial. Pure request construction and readback checks, no I/O.

Never use this to adopt an existing folder. The protected top is a reference,
not an operation target. An accepted write still needs device verification.
"""
from __future__ import annotations

import base64
import json
import uuid
import zlib

from pyicloud.common.cloudkit.models import CKModifyRequest

from .observe import check_new_top_folder, observe
from .probe import TOP, ZONE, Halt, encoded
from .readers import bm
from .transport import FOLDER, _index, _same

TITLE = "Skyfold test"


def _fresh(value):
    if (not isinstance(value, str) or len(value) != 36
            or str(uuid.UUID(value)).upper() != value or uuid.UUID(value).version != 4):
        raise Halt("Expected a new trial identifier.")


def candidate(before, key, device):
    """Only a create. Never copy a user's device, date, identity or version fields."""
    try:
        _fresh(key)
        _fresh(device)
        existing = _index(before)
        if not existing or key == device or key in existing or device in existing:
            raise Halt("Missing baseline or occupied identifier.")
        for row in before:
            if (row.get("serverErrorCode") or row.get("deleted") is not False
                    or not row.get("recordChangeTag") or not isinstance(row.get("fields"), dict)):
                raise Halt("Incomplete baseline.")
            fields = row["fields"]
            name = bm._text(fields.get("Title"))
            if row["recordType"] == FOLDER and not name:
                raise Halt("Cannot check folder title.")
            if name and " ".join(name.split()).casefold() == TITLE.casefold():
                raise Halt("Test name already present.")
            parent = fields.get("ParentFolder", {}).get("value", {}).get("recordName")
            if parent == key:
                raise Halt("An existing record would become a child.")
            if parent == TOP:
                pos = bm._order(fields.get("Position"), 0, "")
                if pos[0] == 0 and pos[1] >= 5000:
                    raise Halt("Reserved trial position unavailable.")
        position = {"default": {"sortValues": [
            {"changeID": 0, "sortValue": 5000, "deviceIdentifier": device}
        ]}}
        data = zlib.compress(json.dumps(position, separators=(",", ":")).encode("ascii"))
        fields = {
            "Title": encoded(TITLE),
            "ParentFolder": {"type": "REFERENCE", "value": {
                "recordName": TOP, "action": "NONE", "zoneID": dict(ZONE)}},
            "Position": {"type": "BYTES", "value": base64.b64encode(data).decode("ascii")},
        }
        record = {"recordName": key, "recordType": FOLDER, "fields": fields}
        body = {"zoneID": dict(ZONE), "atomic": True,
                "operations": [{"operationType": "create", "record": record}]}
        parsed = CKModifyRequest.model_validate(body)
        result = parsed.model_dump(mode="json", exclude_unset=True, exclude_none=True)
        if not _same(body, result):
            raise Halt("Unexpected serialization.")
        return result
    except Halt:
        raise
    except Exception:
        raise Halt("Invalid trial request or snapshot.") from None


def wire(before, key, device):
    body = candidate(before, key, device)
    return json.dumps(body, separators=(",", ":"), allow_nan=False).encode("ascii")


def verify(before, after, key, response):
    """Require both a matching receipt and an independent, isolated addition."""
    change = check_new_top_folder(before, after, TITLE)
    _check_receipt(before, after, key, response, FOLDER)
    return change


def _check_receipt(before, after, key, response, kind):
    previous, current = _index(before), _index(after)
    if current.keys() - previous.keys() != {key}:
        raise Halt("Wrong new identity.")
    if not isinstance(response, dict) or response.get("serverErrorCode"):
        raise Halt("No verified reply.")
    results = response.get("records")
    if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
        raise Halt("Ambiguous reply.")
    row = results[0]
    if (row.get("serverErrorCode") or row.get("deleted") or row.get("recordName") != key
            or row.get("recordType") != kind or row.get("recordChangeTag") != current[key]["recordChangeTag"]
            or not _same(row.get("fields"), current[key]["fields"])):
        raise Halt("Reply does not match independent read.")


def check_device_rename(before, after, key, expected):
    """Read-only comparison against a fresh baseline, never authorize a write."""
    change = observe(before, after)
    old, new = _index(before).get(key), _index(after).get(key)
    if (change.kind != "modified" or change.record_type != FOLDER or not old or not new
            or old == new or not expected.strip() or expected == TITLE):
        raise Halt("Expected a rename on the original trial folder.")
    for row, name in ((old, TITLE), (new, expected)):
        fields = row["fields"]
        if (bm._text(fields.get("Title")) != name
                or fields.get("ParentFolder", {}).get("value", {}).get("recordName") != TOP):
            raise Halt("Title or location mismatch.")
    for rows, name in ((before, TITLE), (after, expected)):
        matches = [n for n in bm.build(rows) if n.is_folder and n.title == name]
        if len(matches) != 1 or matches[0].name != key or matches[0].children:
            raise Halt("Trial folder is ambiguous or no longer empty.")
    return change
