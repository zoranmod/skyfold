"""One conditional rename of the confirmed experiment link. No network or account data."""
import json

from .link_trial import CONTROL_NAME, CONTROL_URL, NAME, URL, verify, verify_control
from .observe import observe
from .probe import Halt, encoded
from .readers import bm
from .root_trial import TITLE, _fresh
from .transport import LINK, Step, _body, _index, _same

NEW_NAME = "Skyfold PC 02"
CONTROL_NEW_NAME = "Skyfold PC 04"
GENERATION = "TitleURLAndIdentityHash_generation"


def check_writer(fields):
    """This isolated trial always creates all three groups with one new writer."""
    device = fields.get("TitleURLAndIdentityHash_deviceIdentifier")
    if not isinstance(device, dict) or set(device) != {"type", "value"} or device["type"] != "STRING":
        raise Halt("Missing title group writer.")
    _fresh(device["value"])
    for group in ("ParentAndPosition", "MinimumAPIVersion"):
        if not _same(fields.get(group + "_deviceIdentifier"), device):
            raise Halt("Unexpected trial writer.")


def wire(pre_create, before, root, receipt, *, control=False):
    """Reject any drift from the original create, including a different tag."""
    try:
        key = receipt["recordName"]
        _fresh(root)
        _fresh(key)
        verify_create = verify_control if control else verify
        verify_create(pre_create, before, root, key, {"records": [receipt]})
        destination = CONTROL_NEW_NAME if control else NEW_NAME
        current = _index(before)
        row = current[key]
        if (not _same(row, receipt) or bm._text(current[root]["fields"]["Title"]) != TITLE
                or any(bm._text(r["fields"].get("Title")) == destination for r in before)):
            raise Halt("Unexpected trial scope.")
        fields = row["fields"]
        check_writer(fields)
        if ("IdentityHash" in fields
                or not _same(fields[GENERATION], {"type": "NUMBER_INT64", "value": 1})):
            raise Halt("Unexpected title metadata.")
        patch = {"Title": encoded(destination), GENERATION: {"type": "NUMBER_INT64", "value": 2}}
        body = _body(Step("rename", "update", key, patch), {key: receipt})
        return json.dumps(body, separators=(",", ":"), allow_nan=False).encode("ascii")
    except Halt:
        raise
    except Exception:
        raise Halt("Invalid trial rename.") from None


def check(before, after, root, key, reply, *, control=False):
    """Confirm both the update receipt and one isolated change on the same ID."""
    result = observe(before, after)
    old, new = _index(before), _index(after)
    if (result.kind != "modified" or result.record_type != LINK or not result.tag_changed
            or set(dict(result.changed)) != {"Title", GENERATION}
            or key not in new or key not in old or old[key] == new[key]):
        raise Halt("Unexpected rename delta.")
    original, destination, address = ((CONTROL_NAME, CONTROL_NEW_NAME, CONTROL_URL)
                                      if control else (NAME, NEW_NAME, URL))
    for row, name, version in ((old[key], original, 1), (new[key], destination, 2)):
        f = row["fields"]
        check_writer(f)
        if (bm._text(f.get("Title")) != name or bm._text(f.get("URL")) != address
                or f.get("ParentFolder", {}).get("value", {}).get("recordName") != root
                or not _same(f.get(GENERATION), {"type": "NUMBER_INT64", "value": version})):
            raise Halt("Unexpected bookmark content.")
    matches = [n for folder in bm.build(after) if folder.name == root for n in folder.children]
    if (len(matches) != (3 if control else 1)
            or sum(n.name == key and n.title == destination and n.url == address for n in matches) != 1):
        raise Halt("Unexpected folder after rename.")
    _check_response(reply, new[key])
    return result


def _check_response(reply, expected):
    if not isinstance(reply, dict) or reply.get("serverErrorCode"):
        raise Halt("No verified response.")
    records = reply.get("records")
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        raise Halt("Ambiguous update response.")
    saved = records[0]
    if (saved.get("serverErrorCode") or saved.get("deleted")
            or any(not _same(saved.get(k), expected[k]) for k in
                   ("recordName", "recordType", "recordChangeTag", "fields"))):
        raise Halt("Update receipt mismatch.")


def recheck(before, confirmed, later, root, key, reply, *, control=False):
    """Detect divergence after initial success. No retry, cleanup or adoption."""
    result = check(before, confirmed, root, key, reply, control=control)
    address = CONTROL_URL if control else URL
    expected, current = _index(confirmed), _index(later)
    for other, row in current.items():
        if other == key or row.get("deleted") or row.get("recordType") != LINK:
            continue
        fields = row.get("fields")
        if not isinstance(fields, dict):
            raise Halt("Incomplete follow-up record.")
        parent = fields.get("ParentFolder")
        ref = parent.get("value") if isinstance(parent, dict) else None
        if (isinstance(ref, dict) and ref.get("recordName") == root
                and bm._text(fields.get("URL")) == address and other not in expected):
            raise Halt("Late duplicate in trial folder. Keep both and stop.")
    if not _same(expected, current):
        raise Halt("Zone changed after the rename. Stop.")
    return result
