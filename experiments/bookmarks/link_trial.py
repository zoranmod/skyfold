"""Offline link trials. Only the original trial folder may be a destination."""
from __future__ import annotations

import base64
import json
import zlib
from urllib.parse import urlsplit

from .observe import check_new_link, observe
from .probe import TOP, ZONE, Halt, encoded
from .readers import bm
from .root_trial import TITLE, _check_receipt, _fresh
from .transport import FOLDER, LINK, Step, _body, _index

NAME = "Skyfold PC 01"
URL = "https://example.org/"
CONTROL_NAME = "Skyfold PC 03"
CONTROL_URL = "https://example.net/"


def _parent(row):
    return row["fields"].get("ParentFolder", {}).get("value", {}).get("recordName")


def wire(before, receipt, key, device):
    """The caller supplies the saved folder receipt, never a search by title."""
    return _prepare(before, receipt, key, device, control=False)


def control_wire(before, receipt, key, device):
    """Independent control, with both earlier records present and left in place."""
    return _prepare(before, receipt, key, device, control=True)


def _prepare(before, receipt, key, device, *, control):
    name_to_add, url = (CONTROL_NAME, CONTROL_URL) if control else (NAME, URL)
    host = urlsplit(url).hostname
    try:
        root = receipt["recordName"]
        for ident in (key, root, device):
            _fresh(ident)
        existing = _index(before)
        if len({key, root, device}) != 3 or key in existing or device in existing:
            raise Halt("Occupied trial identifier.")
        for row in (receipt, existing[root]):
            if (row.get("recordType") != FOLDER or not row.get("recordChangeTag")
                    or row.get("deleted") is not False or _parent(row) != TOP
                    or bm._text(row["fields"]["Title"]) != TITLE):
                raise Halt("Unexpected folder identity, location or title.")
        children = [r for r in before if _parent(r) == root]
        if control:
            if (len(children) != 2 or {bm._text(r["fields"].get("Title")) for r in children}
                    != {NAME, "Skyfold PC 02"} or any(
                        r.get("recordType") != LINK or bm._text(r["fields"].get("URL")) != URL
                        or bm._order(r["fields"].get("Position"), 0, "")[1] >= 5000 for r in children)):
                raise Halt("Unexpected previous trial records.")
        elif children:
            raise Halt("First link requires an empty folder.")
        for row in before:
            if (row.get("serverErrorCode") or row.get("deleted") is not False
                    or not row.get("recordChangeTag") or _parent(row) == key):
                raise Halt("Changed or nonempty trial scope.")
            fields = row["fields"]
            name = " ".join((bm._text(fields.get("Title")) or "").split()).casefold()
            if row["recordName"] != root and name in (TITLE.casefold(), name_to_add.casefold()):
                raise Halt("Ambiguous trial name.")
            if row["recordType"] == LINK:
                address = bm._text(fields.get("URL"))
                if not address or urlsplit(address).hostname in (host, "www." + host):
                    raise Halt("Missing or conflicting address.")
        if not any(n.name == root and n.is_folder and len(n.children) == len(children) for n in bm.build(before)):
            raise Halt("Trial folder not visible.")
        position = {"default": {"sortValues": [
            {"changeID": 0, "sortValue": 5000 if control else 1000, "deviceIdentifier": device}
        ]}}
        data = zlib.compress(json.dumps(position, separators=(",", ":")).encode("ascii"))
        fields = {
            "Title": encoded(name_to_add), "URL": encoded(url),
            "ParentFolder": {"type": "REFERENCE", "value": {
                "recordName": root, "action": "NONE", "zoneID": dict(ZONE)}},
            "Position": {"type": "BYTES", "value": base64.b64encode(data).decode("ascii")},
            "MinimumAPIVersion": {"type": "NUMBER_INT64", "value": 1},
        }
        # Independent initial versions, never copy any user's field values.
        for group in ("TitleURLAndIdentityHash", "ParentAndPosition", "MinimumAPIVersion"):
            fields[group + "_generation"] = {"type": "NUMBER_INT64", "value": 1}
            fields[group + "_deviceIdentifier"] = {"type": "STRING", "value": device}
        body = _body(Step("link", "create", key, fields), existing)
        if body["operations"][0]["record"]["recordType"] != LINK:
            raise Halt("Wrong trial type.")
        return json.dumps(body, separators=(",", ":"), allow_nan=False).encode("ascii")
    except Halt:
        raise
    except Exception:
        raise Halt("Invalid link baseline or request.") from None


def verify(before, after, root, key, response):
    change = check_new_link(before, after, root, NAME, URL)
    _check_receipt(before, after, key, response, LINK)
    return change


def verify_control(before, after, root, key, response):
    """No adoption of a previous duplicate and no changes to any earlier row."""
    change = observe(before, after)
    if change.kind != "created" or change.record_type != LINK:
        raise Halt("Expected one additional link.")
    _check_receipt(before, after, key, response, LINK)
    row = _index(after)[key]
    if (_parent(row) != root or bm._text(row["fields"].get("Title")) != CONTROL_NAME
            or bm._text(row["fields"].get("URL")) != CONTROL_URL):
        raise Halt("Wrong control link.")
    children = [n for folder in bm.build(after) if folder.name == root for n in folder.children]
    if len(children) != 3 or sum(n.name == key and n.url == CONTROL_URL and
                                 n.title == CONTROL_NAME for n in children) != 1:
        raise Halt("Unexpected control folder contents.")
    return change
