"""One conditional rename of the confirmed experiment link. No network or account data."""
import json

from .link_trial import NAME, URL, verify
from .observe import observe
from .probe import Halt, encoded
from .readers import bm
from .root_trial import TITLE, _fresh
from .transport import LINK, Step, _body, _index, _same

NEW_NAME = "Skyfold PC 02"
GENERATION = "TitleURLAndIdentityHash_generation"


def wire(pre_create, before, root, receipt):
    """Reject any drift from the original create, including a different tag."""
    try:
        key = receipt["recordName"]
        _fresh(root)
        _fresh(key)
        verify(pre_create, before, root, key, {"records": [receipt]})
        current = _index(before)
        row = current[key]
        if (not _same(row, receipt) or bm._text(current[root]["fields"]["Title"]) != TITLE
                or any(bm._text(r["fields"].get("Title")) == NEW_NAME for r in before)):
            raise Halt("Unexpected trial scope.")
        fields = row["fields"]
        if ("IdentityHash" in fields
                or not _same(fields[GENERATION], {"type": "NUMBER_INT64", "value": 1})):
            raise Halt("Unexpected title metadata.")
        patch = {"Title": encoded(NEW_NAME), GENERATION: {"type": "NUMBER_INT64", "value": 2}}
        body = _body(Step("rename", "update", key, patch), {key: receipt})
        return json.dumps(body, separators=(",", ":"), allow_nan=False).encode("ascii")
    except Halt:
        raise
    except Exception:
        raise Halt("Invalid trial rename.") from None


def check(before, after, root, key, reply):
    """Confirm both the update receipt and one isolated change on the same ID."""
    result = observe(before, after)
    old, new = _index(before), _index(after)
    if (result.kind != "modified" or result.record_type != LINK or not result.tag_changed
            or set(dict(result.changed)) != {"Title", GENERATION}
            or key not in new or key not in old or old[key] == new[key]):
        raise Halt("Unexpected rename delta.")
    for row, name, version in ((old[key], NAME, 1), (new[key], NEW_NAME, 2)):
        f = row["fields"]
        if (bm._text(f.get("Title")) != name or bm._text(f.get("URL")) != URL
                or f.get("ParentFolder", {}).get("value", {}).get("recordName") != root
                or not _same(f.get(GENERATION), {"type": "NUMBER_INT64", "value": version})):
            raise Halt("Unexpected bookmark content.")
    matches = [n for folder in bm.build(after) if folder.name == root for n in folder.children]
    if len(matches) != 1 or matches[0].name != key or matches[0].title != NEW_NAME or matches[0].url != URL:
        raise Halt("Unexpected folder after rename.")
    if not isinstance(reply, dict) or reply.get("serverErrorCode"):
        raise Halt("No verified response.")
    records = reply.get("records")
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        raise Halt("Ambiguous update response.")
    saved = records[0]
    if (saved.get("serverErrorCode") or saved.get("deleted")
            or any(not _same(saved.get(k), new[key][k]) for k in
                   ("recordName", "recordType", "recordChangeTag", "fields"))):
        raise Halt("Update receipt mismatch.")
    return result


def recheck(before, confirmed, later, root, key, reply):
    """Detect divergence after initial success. No retry, cleanup or adoption."""
    result = check(before, confirmed, root, key, reply)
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
                and bm._text(fields.get("URL")) == URL and other not in expected):
            raise Halt("Late duplicate in trial folder. Keep both and stop.")
    if not _same(expected, current):
        raise Halt("Zone changed after the rename. Stop.")
    return result
