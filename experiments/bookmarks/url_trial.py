"""A single, tagged URL change on the control bookmark. No network or account access."""
import json

from .link_trial import CONTROL_URL
from .observe import observe
from .probe import TOP, Halt, encoded
from .readers import bm
from .rename_trial import CONTROL_NEW_NAME, GENERATION, _check_response, check as check_rename, check_writer
from .root_trial import TITLE, _fresh
from .transport import LINK, Step, _body, _index, _same

NEW_URL = "https://example.com/skyfold-pc-04"


def wire(pre_rename, before, root, receipt):
    """Require the control rename receipt and an unchanged zone since that rename."""
    try:
        key = receipt["recordName"]
        _fresh(root)
        _fresh(key)
        check_rename(pre_rename, before, root, key, {"records": [receipt]}, control=True)
        existing = _index(before)
        folder = existing[root]["fields"]
        if (not _same(existing[key], receipt) or "IdentityHash" in receipt["fields"]
                or folder["ParentFolder"]["value"]["recordName"] != TOP
                or bm._text(folder.get("Title")) != TITLE):
            raise Halt("Unexpected trial scope.")
        for row in before:
            if row["recordName"] == key:
                continue
            fields = row["fields"]
            if (bm._text(fields.get("URL")) in (CONTROL_URL, NEW_URL)
                    or bm._text(fields.get("Title")) == CONTROL_NEW_NAME):
                raise Halt("Ambiguous trial link.")
        patch = {"URL": encoded(NEW_URL), GENERATION: {"type": "NUMBER_INT64", "value": 3}}
        body = _body(Step("url", "update", key, patch), {key: receipt})
        return json.dumps(body, separators=(",", ":"), allow_nan=False).encode("ascii")
    except Halt:
        raise
    except Exception:
        raise Halt("Invalid address trial.") from None


def check(before, after, root, key, reply):
    result = observe(before, after)
    old, new = _index(before), _index(after)
    if (result.kind != "modified" or result.record_type != LINK or not result.tag_changed
            or set(dict(result.changed)) != {"URL", GENERATION}
            or key not in old or key not in new or old[key] == new[key]):
        raise Halt("Unexpected address change.")
    for row, address, version in ((old[key], CONTROL_URL, 2), (new[key], NEW_URL, 3)):
        fields = row["fields"]
        check_writer(fields)
        if (bm._text(fields.get("Title")) != CONTROL_NEW_NAME or bm._text(fields.get("URL")) != address
                or fields.get("ParentFolder", {}).get("value", {}).get("recordName") != root
                or not _same(fields.get(GENERATION), {"type": "NUMBER_INT64", "value": version})):
            raise Halt("Unexpected bookmark content.")
    children = [n for folder in bm.build(after) if folder.name == root for n in folder.children]
    if len(children) != 3 or sum(n.name == key and n.url == NEW_URL and
                                 n.title == CONTROL_NEW_NAME for n in children) != 1:
        raise Halt("Unexpected folder after address update.")
    _check_response(reply, new[key])
    return result


def recheck(before, confirmed, later, root, key, reply, *, iphone=None, mac=None):
    """Require a stable zone AND independent observations in the specified folder.

    A device observation contains all address-column values for the trial title
    in that folder. None means unverified. Never substitute a web read for it.
    """
    result = check(before, confirmed, root, key, reply)
    if not _same(_index(confirmed), _index(later)):
        raise Halt("Zone changed after the address edit.")
    for addresses in (iphone, mac):
        if type(addresses) not in (tuple, list) or len(addresses) != 1 or addresses[0] != NEW_URL:
            raise Halt("Address not confirmed on both devices.")
    return result
