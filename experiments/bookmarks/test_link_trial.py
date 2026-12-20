"""No real folder IDs, network or user data."""
from copy import deepcopy
import json
from uuid import uuid4

import pytest

from .link_trial import CONTROL_URL, NAME, URL, control_wire, verify, verify_control, wire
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


def _previous_pair():
    before, receipt, key, device = setup_trial()
    for i, label in enumerate((NAME, "Skyfold PC 02")):
        row = dict(_sample(LINK), recordName=f"previous-{i}")
        fields = row["fields"]
        fields["ParentFolder"]["value"]["recordName"] = receipt["recordName"]
        fields["Title"], fields["URL"] = encoded(label), encoded(URL)
        before.append(row)
    return before, receipt, key, device


def test_control_is_a_distinct_create_and_preserves_the_pair():
    before, receipt, key, device = _previous_pair()
    with pytest.raises(Halt):
        wire(before, receipt, key, device)
    body = json.loads(control_wire(before, receipt, key, device))
    op, = body["operations"]
    assert op["operationType"] == "create" and op["record"]["recordName"] == key
    record = dict(op["record"], recordChangeTag="created", deleted=False)
    assert record["fields"]["URL"] == encoded(CONTROL_URL)
    record["fields"]["ParentFolder"]["value"]["zoneID"].update(
        zoneType="REGULAR_CUSTOM_ZONE", ownerRecordName="fixture")
    after = deepcopy(before) + [record]
    args = receipt["recordName"], key, {"records": [record]}
    assert verify_control(before, after, *args).kind == "created"
    after[1]["recordChangeTag"] = "later"
    with pytest.raises(Halt):
        verify_control(before, after, *args)


@pytest.mark.parametrize("case", ["missing", "extra", "address", "title", "taken", "parent"])
def test_control_requires_the_observed_pair(case):
    before, receipt, key, device = _previous_pair()
    if case == "missing":
        before.pop()
    elif case == "extra":
        before.append(dict(before[1], recordName="extra"))
    elif case == "address":
        before[1]["fields"]["URL"] = encoded("https://different.invalid/")
    elif case == "title":
        before[1]["fields"]["Title"] = encoded("Other")
    elif case == "taken":
        extra = _sample(LINK)
        extra["fields"]["URL"] = encoded(CONTROL_URL)
        before.append(extra)
    else:
        before[1]["fields"]["ParentFolder"]["value"]["recordName"] = "another"
    with pytest.raises(Halt):
        control_wire(before, receipt, key, device)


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
