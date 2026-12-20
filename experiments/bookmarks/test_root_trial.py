"""Synthetic, offline controls for the one-folder trial."""
from copy import deepcopy
import json
from uuid import uuid4

import pytest

from .probe import TOP, Halt, encoded
from .root_trial import TITLE, check_device_rename, verify, wire
from .test_observed_shapes import _phone_folder
from .transport import _position


def _id():
    return str(uuid4()).upper()


def test_position_update_does_not_prove_a_device_rename():
    folder = dict(_phone_folder(), recordName=_id())
    key = folder["recordName"]
    folder["fields"]["Title"] = encoded(TITLE)
    sparse = deepcopy(folder)
    for name in list(sparse["fields"]):
        if name not in {"Title", "ParentFolder", "Position"}:
            del sparse["fields"][name]
    later = deepcopy(sparse)
    later["recordChangeTag"] = "sample-later"
    later["fields"]["Position"] = _position(7000, 1)
    for suffix in ("_generation", "_deviceIdentifier"):
        field = "ParentAndPosition" + suffix
        later["fields"][field] = folder["fields"][field]
    with pytest.raises(Halt):
        check_device_rename([sparse], [later], key, "Sample renamed")
    renamed = deepcopy(later)
    renamed["recordChangeTag"] = "sample-final"
    renamed["fields"]["Title"] = encoded("Sample renamed")
    result = check_device_rename([later], [renamed], key, "Sample renamed")
    assert result.changed == (("Title", "ENCRYPTED_BYTES/base64/UTF-8"),)
    # Actual device rename filled in both groups together. No single field
    # can be singled out as the reason why the title appeared on the Mac.
    additional = {"IdentityHash", "TitleAndIdentityHash_generation",
                  "TitleAndIdentityHash_deviceIdentifier", "MinimumAPIVersion",
                  "MinimumAPIVersion_generation", "MinimumAPIVersion_deviceIdentifier"}
    for field in additional:
        renamed["fields"][field] = folder["fields"][field]
    result = check_device_rename([later], [renamed], key, "Sample renamed")
    assert set(dict(result.changed)) == additional | {"Title"}
    with pytest.raises(Halt):
        check_device_rename([later], [renamed], _id(), "Sample renamed")
    with pytest.raises(Halt):
        check_device_rename([later], [dict(renamed, recordName=_id())], key, "Sample renamed")


def test_folder_create_only():
    old, key, device = _phone_folder(), _id(), _id()
    raw = wire([old], key, device)
    assert raw == wire([old], key, device)
    body = json.loads(raw)
    operation, = body["operations"]
    assert body["atomic"] is True and body["zoneID"] == {"zoneName": "Bookmarks"}
    assert operation["operationType"] == "create"
    record = operation["record"]
    assert record["recordName"] == key and record["recordType"] == "BookmarkList"
    assert set(record) == {"fields", "recordName", "recordType"}
    fields = record["fields"]
    assert set(fields) == {"Title", "ParentFolder", "Position"}
    assert fields["Title"] == encoded(TITLE)
    assert fields["ParentFolder"]["value"] == {"recordName": TOP, "action": "NONE",
                                                "zoneID": {"zoneName": "Bookmarks"}}
    assert b"sample-" not in raw


@pytest.mark.parametrize("case", ["existing", "name", "orphan", "malformed", "deleted",
                                  "occupied", "same", "bad-id", "empty"])
def test_folder_preflight_rejects(case):
    old, key, device = _phone_folder(), _id(), _id()
    if case == "existing":
        old["recordName"] = key
    elif case == "name":
        old["fields"]["Title"] = encoded(" SKYFOLD  TEST ")
    elif case == "orphan":
        old["fields"]["ParentFolder"]["value"]["recordName"] = key
    elif case == "malformed":
        del old["recordChangeTag"]
    elif case == "deleted":
        old["deleted"] = True
    elif case == "occupied":
        old["fields"]["Position"] = _position(5000, 0)
    elif case == "same":
        device = key
    elif case == "bad-id":
        key = TOP
    with pytest.raises(Halt):
        wire([] if case == "empty" else [old], key, device)


@pytest.mark.parametrize("case", ["ok", "stale", "wrong", "other", "lost", "extra", "denied"])
def test_only_matching_receipt_and_new_identity_confirm(case):
    old = _phone_folder()
    new = dict(_phone_folder(), recordName=_id())
    new["fields"]["Title"] = encoded(TITLE)
    key = new["recordName"]
    after = [deepcopy(old), new]
    reply = {"records": [deepcopy(new)]}
    if case == "ok":
        assert verify([old], after, key, reply).kind == "created"
        return
    if case == "stale":
        reply["records"][0]["recordChangeTag"] = "different"
    elif case == "wrong":
        key = _id()
    elif case == "other":
        after[0]["recordChangeTag"] = "changed"
    elif case == "lost":
        reply = None
    elif case == "extra":
        reply["records"].append(old)
    elif case == "denied":
        reply["records"][0]["serverErrorCode"] = "ACCESS_DENIED"
    with pytest.raises(Halt):
        verify([old], after, key, reply)
