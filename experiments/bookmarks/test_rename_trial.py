from copy import deepcopy
import json

import pytest

from . import link_trial, rename_trial
from .probe import Halt
from .test_link_trial import _previous_pair, setup_trial


def _trial():
    baseline, folder, key, device = setup_trial()
    request = json.loads(link_trial.wire(baseline, folder, key, device))
    record = request["operations"][0]["record"]
    record["fields"]["ParentFolder"]["value"]["zoneID"].update(
        zoneType="REGULAR_CUSTOM_ZONE", ownerRecordName="synthetic-owner")
    receipt = dict(record, deleted=False, recordChangeTag="synthetic-initial")
    return baseline, baseline + [deepcopy(receipt)], folder["recordName"], receipt


def test_delayed_second_identity_blocks_followup_even_with_exact_rename_receipt():
    baseline, before, root, receipt = _trial()
    key = receipt["recordName"]
    body = json.loads(rename_trial.wire(baseline, before, root, receipt))
    confirmed = deepcopy(before)
    confirmed[1]["fields"].update(body["operations"][0]["record"]["fields"])
    confirmed[1]["recordChangeTag"] = "new-version"
    reply = {"records": [deepcopy(confirmed[1])]}
    assert rename_trial.recheck(before, confirmed, confirmed[::-1], root, key, reply).tag_changed

    copy = deepcopy(receipt)
    copy["recordName"] = "synthetic-later-id"
    copy["recordChangeTag"] = "synthetic-later-version"
    copy["fields"]["IdentityHash"] = {"type": "BYTES", "value": "YQ=="}
    later = confirmed + [copy]
    original = deepcopy(later)
    with pytest.raises(Halt, match="Late duplicate") as error:
        rename_trial.recheck(before, confirmed, later, root, key, reply)
    assert later == original and "synthetic" not in str(error.value)
    with pytest.raises(Halt, match="Zone changed"):
        rename_trial.recheck(before, confirmed, confirmed[:1], root, key, reply)


def test_control_rename_preserves_previous_pair_and_detects_late_copy():
    baseline, folder, key, device = _previous_pair()
    root = folder["recordName"]
    body = json.loads(link_trial.control_wire(baseline, folder, key, device))
    leaf = dict(body["operations"][0]["record"], recordChangeTag="initial", deleted=False)
    leaf["fields"]["ParentFolder"]["value"]["zoneID"].update(
        zoneType="REGULAR_CUSTOM_ZONE", ownerRecordName="fixture")
    before = baseline + [leaf]
    with pytest.raises(Halt):
        rename_trial.wire(baseline, before, root, leaf)
    for item in baseline[1:]:
        with pytest.raises(Halt):
            rename_trial.wire(baseline, before, root, item, control=True)
    request = json.loads(rename_trial.wire(baseline, before, root, leaf, control=True))
    operation, = request["operations"]
    record = operation["record"]
    assert operation["operationType"] == "update" and record["recordName"] == key
    assert record["recordChangeTag"] == "initial"
    assert set(record["fields"]) == {"Title", rename_trial.GENERATION}
    confirmed = deepcopy(before)
    confirmed[-1]["fields"].update(record["fields"])
    confirmed[-1]["recordChangeTag"] = "updated"
    args = root, key, {"records": [deepcopy(confirmed[-1])]}
    assert rename_trial.recheck(before, confirmed, confirmed[::-1], *args, control=True).tag_changed
    later = confirmed + [dict(leaf, recordName="another")]
    with pytest.raises(Halt, match="Late duplicate"):
        rename_trial.recheck(before, confirmed, later, *args, control=True)
    with pytest.raises(Halt):
        rename_trial.recheck(before, confirmed, confirmed[1:], *args, control=True)


def test_rename_is_conditional_and_preserves_other_fields():
    baseline, before, root, receipt = _trial()
    body = json.loads(rename_trial.wire(baseline, before, root, receipt))
    op, = body["operations"]
    item = op["record"]
    assert body["atomic"] is True and op["operationType"] == "update"
    assert item["recordName"] == receipt["recordName"]
    assert item["recordChangeTag"] == receipt["recordChangeTag"]
    assert set(item["fields"]) == {"Title", rename_trial.GENERATION}


@pytest.mark.parametrize("case", ["tag", "extra", "wrong", "missing", "moved", "new-field"])
def test_refuse_drift_before_rename(case):
    baseline, before, root, receipt = _trial()
    if case == "tag":
        before[1]["recordChangeTag"] = "newer"
    elif case == "extra":
        before.append(dict(receipt, recordName="another"))
    elif case == "wrong":
        root = receipt["recordName"]
    elif case == "missing":
        before.pop()
    elif case == "moved":
        before[1]["fields"]["ParentFolder"]["value"]["recordName"] = "another"
    elif case == "new-field":
        before[1]["fields"]["IdentityHash"] = {"type": "BYTES", "value": "YQ=="}
    with pytest.raises(Halt):
        rename_trial.wire(baseline, before, root, receipt)


@pytest.mark.parametrize("case", ["ok", "lost", "conflict", "stale", "extra", "wrong-name", "missing-version"])
def test_verify_both_receipt_and_rename(case):
    baseline, before, root, receipt = _trial()
    key = receipt["recordName"]
    body = json.loads(rename_trial.wire(baseline, before, root, receipt))
    after = deepcopy(before)
    after[1]["fields"].update(body["operations"][0]["record"]["fields"])
    after[1]["recordChangeTag"] = "next"
    reply = {"records": [deepcopy(after[1])]}
    if case == "ok":
        assert rename_trial.check(before, after, root, key, reply).tag_changed
        return
    if case == "lost":
        reply = None
    elif case == "conflict":
        reply = {"records": [{"serverErrorCode": "CONFLICT"}]}
    elif case == "stale":
        reply["records"][0]["recordChangeTag"] = "stale"
    elif case == "extra":
        after.append(dict(receipt, recordName="another"))
    elif case == "wrong-name":
        after[1]["fields"]["Title"] = receipt["fields"]["Title"]
    elif case == "missing-version":
        after[1]["fields"].pop(rename_trial.GENERATION)
    with pytest.raises(Halt):
        rename_trial.check(before, after, root, key, reply)
