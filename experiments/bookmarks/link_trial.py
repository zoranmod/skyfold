"""Offline first-link trial. Only the original trial folder may be a destination."""
from __future__ import annotations

import base64
import json
import zlib
from urllib.parse import urlsplit

from .observe import check_new_link
from .probe import TOP, ZONE, Halt, encoded
from .readers import bm
from .root_trial import TITLE, _check_receipt, _fresh
from .transport import FOLDER, LINK, Step, _body, _index

NAME = "Skyfold PC 01"
URL = "https://example.org/"


def _parent(row):
    return row["fields"].get("ParentFolder", {}).get("value", {}).get("recordName")


def wire(before, receipt, key, device):
    """The caller supplies the saved folder receipt, never a search by title."""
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
        for row in before:
            if (row.get("serverErrorCode") or row.get("deleted") is not False
                    or not row.get("recordChangeTag") or _parent(row) in (root, key)):
                raise Halt("Changed or nonempty trial scope.")
            fields = row["fields"]
            name = " ".join((bm._text(fields.get("Title")) or "").split()).casefold()
            if row["recordName"] != root and name in (TITLE.casefold(), NAME.casefold()):
                raise Halt("Ambiguous trial name.")
            if row["recordType"] == LINK:
                address = bm._text(fields.get("URL"))
                if not address or urlsplit(address).hostname in ("example.org", "www.example.org"):
                    raise Halt("Missing or conflicting address.")
        if not any(n.name == root and n.is_folder and not n.children for n in bm.build(before)):
            raise Halt("Trial folder not visible.")
        position = {"default": {"sortValues": [
            {"changeID": 0, "sortValue": 1000, "deviceIdentifier": device}
        ]}}
        data = zlib.compress(json.dumps(position, separators=(",", ":")).encode("ascii"))
        fields = {
            "Title": encoded(NAME), "URL": encoded(URL),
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
