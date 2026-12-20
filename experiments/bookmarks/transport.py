"""One-record CloudKit request rehearsal. The only endpoint is the offline fixture.

No Apple account, URL, live flag, external input, persistence or automatic retries.
The Safari read shape is documented separately. This is not a write schema. See docs/bookmarks-protocol.md.
"""

from __future__ import annotations

import argparse
import base64
import json
import zlib
from copy import deepcopy
from dataclasses import dataclass

from pyicloud.common.cloudkit.models import CKModifyRequest

from .fixture import BASE
from .probe import LAB_MILLIS, PATH, TOP, ZONE, Halt, encoded
from .session_fixture import SessionPort

ROOT, SUB, FIRST, SECOND = ("lab-root", "lab-sub", "lab-first", "lab-second")
FOLDER, LINK = "BookmarkList", "BookmarkLeaf"
MODIFY = PATH + "/records/modify"


def _parent(key):
    return {"type": "REFERENCE", "value": {"recordName": key, "action": "VALIDATE"}}


def _position(order, change):
    # Same *hypothesis* as probe.candidate, never copy a real device identifier.
    data = {"default": {"sortValues": [{"changeID": change, "sortValue": order,
                                        "deviceIdentifier": "lab-device"}]}}
    raw = zlib.compress(json.dumps(data, separators=(",", ":")).encode())
    return {"type": "BYTES", "value": base64.b64encode(raw).decode("ascii")}


def _new(title, parent, order, path=None):
    fields = {"Title": encoded(title), "DateAdded": {"type": "TIMESTAMP", "value": LAB_MILLIS},
              "Position": _position(order, 0), "ParentFolder": _parent(parent)}
    if path:
        fields["URL"] = encoded("https://example.invalid/" + path)
    return fields


@dataclass(frozen=True)
class Step:
    name: str
    operation: str
    key: str
    fields: dict


def _steps():
    # Closed script. Only these two folders and two synthetic links can be addressed.
    return (
        Step("root", "create", ROOT, _new("Skyfold test", TOP, 1000)),
        Step("link", "create", FIRST, _new("First", ROOT, 1000, "one")),
        Step("rename", "update", FIRST, {"Title": encoded("Edited")}),
        Step("url", "update", FIRST, {"URL": encoded("https://example.invalid/changed")}),
        Step("folder", "create", SUB, _new("Shelf", ROOT, 2000)),
        Step("move", "update", FIRST, {"ParentFolder": _parent(SUB)}),
        Step("second", "create", SECOND, _new("Second", SUB, 2000, "two")),
        Step("reorder", "update", SECOND, {"Position": _position(500, 1)}),
        Step("delete", "delete", SECOND, {}),
        Step("conflict", "update", FIRST, {"Title": encoded("PC version")}),
    )


def _body(step, before):
    key = step.key
    record = {"recordName": key, "recordType": FOLDER if key in (ROOT, SUB) else LINK}
    if step.operation == "create":
        if key in before:
            raise Halt("Occupied record name.")
    else:
        # before contains only confirmed creations in this run. No name-based adoption.
        if key not in before or before[key].get("deleted"):
            raise Halt("No confirmed ownership.")
        record["recordChangeTag"] = before[key]["recordChangeTag"]
    if step.fields:
        record["fields"] = deepcopy(step.fields)
    request = {"zoneID": ZONE, "atomic": True,
               "operations": [{"operationType": step.operation, "record": record}]}
    wire = CKModifyRequest.model_validate(request).model_dump(mode="json", exclude_none=True, exclude_unset=True)
    if wire != request:
        raise Halt("Unexpected serialization.")
    return wire


def _expected(step, before, tag):
    if step.operation == "delete":
        return {"recordName": step.key, "deleted": True}
    record = _body(step, before)["operations"][0]["record"]
    record["fields"] = {**before.get(step.key, {}).get("fields", {}), **step.fields}
    return {**record, "recordChangeTag": tag}


def _index(records):
    if type(records) is not list:
        raise Halt("Incomplete snapshot.")
    result = {}
    for row in records:
        key = row.get("recordName") if type(row) is dict else None
        if not isinstance(key, str) or not key or key in result:
            raise Halt("Missing or duplicate identity.")
        result[key] = row
    return result


def _same(left, right):
    # Python equality alone would accept True as 1 in a tombstone.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


class Rehearsal:
    """One explicit step per call. Any departure from the script latches a stop."""

    def __init__(self, port: SessionPort):
        if type(port) is not SessionPort:
            raise Halt("Requires the isolated session fixture.")
        self._port = port
        self._scope = port.account, port.profile
        self._state = {}
        self._seen = set()
        self._index = 0
        self.stopped = False
        self.conflict = None

    def _snapshot(self):
        if self._scope != (self._port.account, self._port.profile):
            raise Halt("Test scope changed.")
        return _index(self._port.snapshot())

    def run(self, name):
        if self.stopped:
            raise Halt("Stopped. No retries.")
        self.stopped = True
        try:
            step = _steps()[self._index]
            if step.name != name or not _same(self._snapshot(), self._state):
                raise Halt("Unexpected step or zone contents.")
            body = _body(step, self._state)
            session = self._port._session()  # no default adapters, no cookies, no proxy
            try:
                response = session.request_raw("POST", BASE + MODIFY, json=body, params={},
                                               timeout=60, allow_redirects=False)
            finally:
                # Also read after a lost response. Do not retry even if the read appears unchanged.
                after = self._snapshot()
            if response.status_code != 200:
                raise Halt("HTTP error.")
            reply = response.json()
            if (type(reply) is not dict or set(reply) != {"records"} or type(reply["records"]) is not list
                    or len(reply["records"]) != 1):
                raise Halt("Unexpected reply shape.")
            row = reply["records"][0]
            if type(row) is not dict or row.get("recordName") != step.key:
                raise Halt("Wrong reply identity.")
            if step.name == "conflict":
                remote = after.get(FIRST, {})
                local = _expected(step, self._state, None)
                local.pop("recordChangeTag")
                tag = self._fresh(remote, FIRST)
                other = _expected(Step("remote", "update", FIRST, {"Title": encoded("Device version")}),
                                  self._state, tag)
                if (row != {"recordName": FIRST, "serverErrorCode": "CONFLICT"}
                        or not _same(after, {**self._state, FIRST: other})):
                    raise Halt("Unexpected conflict result.")
                self.conflict = deepcopy((local, other))
                raise Halt("Conflict. Both versions held for review.")
            tag = None if step.operation == "delete" else self._fresh(row, step.key)
            expected = _expected(step, self._state, tag)
            if not _same(row, expected) or not _same(after, {**self._state, step.key: expected}):
                raise Halt("Unconfirmed result or unexpected side effect.")
            self._state = after
            self._seen.add((step.key, tag))
            self._index += 1
            self.stopped = False
        except Halt:
            raise
        except Exception:
            raise Halt("Uncertain outcome. Inspect before proceeding.") from None

    def _fresh(self, row, key):
        tag = row.get("recordChangeTag")
        if not isinstance(tag, str) or not tag.strip() or (key, tag) in self._seen:
            raise Halt("Missing or reused change tag.")
        return tag


def dry_run(name):
    """Build a single request using fictional version tags, without even opening the fixture."""
    before = {}
    for number, step in enumerate(_steps(), 1):
        if step.name == name:
            return _body(step, before)
        before[step.key] = _expected(step, before, f"lab-v{number}")
    raise Halt("Unknown step.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", required=True, choices=[s.name for s in _steps()])
    print(json.dumps(dry_run(parser.parse_args().dry_run), indent=2))
