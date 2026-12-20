"""No real folder IDs, network or user data."""
from copy import deepcopy
import json
from uuid import uuid4

import pytest

from .link_trial import NAME, URL, verify, wire
from .probe import Halt, encoded
from .root_trial import TITLE
from .test_observed_shapes import _phone_folder, _sample
from .transport import LINK


def setup_trial():
    root, key, device = [str(uuid4()).upper() for _ in range(3)]
    receipt = dict(_phone_folder(), recordName=root)
    receipt["fields"]["Title"] = encoded(TITLE)
    before = [dict(deepcopy(receipt), recordChangeTag="changed-version")]
    return before, receipt, key, device


def test_create_only_with_unique_link_and_verified_parent():
    before, receipt, key, device = setup_trial()
    raw = wire(before, receipt, key, device)
    assert raw == wire(before, receipt, key, device)
    request = json.loads(raw)
    op, = request["operations"]
    assert request["atomic"] is True and op["operationType"] == "create"
    record = op["record"]
    assert record["recordName"] == key and record["recordType"] == LINK
    fields = record["fields"]
    assert fields["Title"] == encoded(NAME) and fields["URL"] == encoded(URL)
    assert fields["ParentFolder"]["value"]["recordName"] == receipt["recordName"]
    assert fields["TitleURLAndIdentityHash_generation"]["value"] == 1
    assert "IdentityHash" not in fields
    fields["ParentFolder"]["value"]["zoneID"].update(
        zoneType="REGULAR_CUSTOM_ZONE", ownerRecordName="sample-owner")
    new = dict(record, deleted=False, recordChangeTag="sample-created")
    reply = {"records": [new]}
    assert verify(before, before + [new], receipt["recordName"], key, reply).kind == "created"
    with pytest.raises(Halt):
        verify(before, before + [new], receipt["recordName"], key, None)


@pytest.mark.parametrize("case", ["name", "missing", "parent", "other", "occupied", "orphan",
                                  "device", "duplicate", "existing", "ambiguous", "deleted"])
def test_only_initially_authorized_scope(case):
    before, receipt, key, device = setup_trial()
    folder = before[0]
    other = _sample(LINK)
    if case == "name":
        folder["fields"]["Title"] = encoded("Another name")
    elif case == "missing":
        before.clear()
    elif case == "parent":
        folder["fields"]["ParentFolder"]["value"]["recordName"] = "another"
    elif case == "other":
        folder["recordName"] = str(uuid4()).upper()
    elif case == "occupied":
        key = folder["recordName"]
    elif case in ("orphan", "existing"):
        other["fields"]["ParentFolder"]["value"]["recordName"] = key if case == "orphan" else folder["recordName"]
        before.append(other)
    elif case == "device":
        device = key
    elif case == "duplicate":
        other["fields"]["URL"] = encoded(URL)
        before.append(other)
    elif case == "ambiguous":
        before.append(dict(folder, recordName="another"))
    elif case == "deleted":
        folder["deleted"] = True
    with pytest.raises(Halt):
        wire(before, receipt, key, device)
