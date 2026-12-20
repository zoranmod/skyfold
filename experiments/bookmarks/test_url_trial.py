"""Address-only trial with synthetic receipts."""
from copy import deepcopy
import json

import pytest

from . import link_trial, rename_trial, url_trial
from .probe import Halt, encoded
from .test_link_trial import _previous_pair


def _control():
    start, folder, key, device = _previous_pair()
    root = folder["recordName"]
    body = json.loads(link_trial.control_wire(start, folder, key, device))
    leaf = dict(body["operations"][0]["record"], recordChangeTag="initial", deleted=False)
    leaf["fields"]["ParentFolder"]["value"]["zoneID"].update(
        zoneType="REGULAR_CUSTOM_ZONE", ownerRecordName="synthetic-owner")
    prior = start + [leaf]
    rename = json.loads(rename_trial.wire(start, prior, root, leaf, control=True))
    current = deepcopy(prior)
    current[-1]["fields"].update(rename["operations"][0]["record"]["fields"])
    current[-1]["recordChangeTag"] = "confirmed"
    return prior, current, root, deepcopy(current[-1])


def test_same_identity_one_tagged_address_update():
    prior, current, root, receipt = _control()
    request = json.loads(url_trial.wire(prior, current, root, receipt))
    op, = request["operations"]
    record = op["record"]
    assert request["atomic"] is True and op["operationType"] == "update"
    assert record["recordName"] == receipt["recordName"] and record["recordChangeTag"] == "confirmed"
    assert record["fields"] == {"URL": encoded(url_trial.NEW_URL),
                                rename_trial.GENERATION: {"type": "NUMBER_INT64", "value": 3}}


@pytest.mark.parametrize("case", ["sibling", "wrong-tag", "drift", "stale", "new-id", "hash", "duplicate"])
def test_url_refuses_unexpected_baseline(case):
    prior, current, root, receipt = _control()
    if case == "sibling":
        receipt = current[1]
    elif case == "wrong-tag":
        receipt["recordChangeTag"] = "other"
    elif case == "drift":
        current[1]["recordChangeTag"] = "changed"
    elif case == "stale":
        current[-1]["recordChangeTag"] = "initial"
    elif case == "new-id":
        current[-1]["recordName"] = "different"
    elif case == "hash":
        for row in (prior[-1], current[-1], receipt):
            row["fields"]["IdentityHash"] = {"type": "BYTES", "value": "YQ=="}
    elif case == "duplicate":
        for rows in (prior, current):
            rows[1]["fields"]["URL"] = encoded(url_trial.NEW_URL)
    with pytest.raises(Halt):
        url_trial.wire(prior, current, root, receipt)


@pytest.mark.parametrize("case", ["ok", "lost", "conflict", "changed-title", "other", "old-tag", "extra"])
def test_address_readback(case):
    prior, current, root, receipt = _control()
    body = json.loads(url_trial.wire(prior, current, root, receipt))
    after = deepcopy(current)
    after[-1]["fields"].update(body["operations"][0]["record"]["fields"])
    after[-1]["recordChangeTag"] = "updated"
    reply = {"records": [deepcopy(after[-1])]}
    key = receipt["recordName"]
    if case == "ok":
        assert url_trial.check(current, after, root, key, reply).tag_changed
        return
    if case == "lost":
        reply = None
    elif case == "conflict":
        reply = {"records": [{"serverErrorCode": "CONFLICT"}]}
    elif case == "changed-title":
        after[-1]["fields"]["Title"] = encoded("Another name")
    elif case == "other":
        after[1]["recordChangeTag"] = "changed"
    elif case == "old-tag":
        after[-1]["recordChangeTag"] = "confirmed"
    elif case == "extra":
        after.append(dict(receipt, recordName="second-id"))
    with pytest.raises(Halt):
        url_trial.check(current, after, root, key, reply)
