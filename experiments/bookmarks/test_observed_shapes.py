"""Synthetic equivalents of observed read shapes. No external requests or saved account data."""
import base64
import zlib
from copy import deepcopy

import pytest

from .observe import check_new_link, check_new_top_folder, observe
from .probe import TOP, Halt, encoded
from .transport import FOLDER, LINK, _position


def _sample(kind):
    stamp = {"timestamp": 112233, "userRecordName": "sample-owner", "deviceID": "sample-device"}
    parent = {"recordName": "sample-parent", "action": "NONE",
              "zoneID": {"zoneName": "Bookmarks", "zoneType": "REGULAR_CUSTOM_ZONE",
                         "ownerRecordName": "sample-owner"}}
    fields = {"Title": encoded("Sample text"), "Position": _position(12, 1),
              "ParentFolder": {"type": "REFERENCE", "value": parent},
              "DateAdded": encoded("sample-date"), "ShowIconOnly": encoded("sample-flag"),
              "MinimumAPIVersion": {"type": "NUMBER_INT64", "value": 1},
              "IdentityHash": {"type": "BYTES", "value": base64.b64encode(b"opaque-example").decode()}}
    groups = ["DateAdded", "ShowIconOnly", "ParentAndPosition", "MinimumAPIVersion"]
    if kind == LINK:
        for field in ("ImageURL", "FeatureText", "TopicTitle", "PreviewText"):
            fields[field] = encoded("Sample text")
        fields["URL"] = encoded("https://example.invalid/sample")
        fields["HasUserDefinedPreviewText"] = {"type": "NUMBER_INT64", "value": 1}
        groups += ["TitleURLAndIdentityHash", "ImageURL", "FeatureText", "TopicTitle",
                   "PreviewTextAndHasUserDefinedPreviewText"]
    else:
        groups += ["TitleAndIdentityHash", "IsTabGroup"]
        fields["IsTabGroup"] = {"type": "NUMBER_INT64", "value": 0}
    for group in groups:
        fields[group + "_generation"] = {"type": "NUMBER_INT64", "value": 2}
        fields[group + "_deviceIdentifier"] = {"type": "STRING", "value": "sample-device"}
    return {"recordName": "sample-id", "recordType": kind, "recordChangeTag": "sample-tag",
            "created": stamp, "modified": dict(stamp), "deleted": False, "pluginFields": {}, "fields": fields}


@pytest.mark.parametrize("kind", [LINK, FOLDER])
def test_observed_shape_redacts_every_value(kind):
    row = _sample(kind)
    other = {"recordName": "sample-state", "recordType": "MigrationState"}
    result = observe([other], [row, other])
    names = dict(result.changed)
    assert result.kind == "created" and result.record_type == kind
    assert set(names) == set(row["fields"])
    assert names["ParentFolder"] == "REFERENCE/NONE/Bookmarks"
    assert names["DateAdded"] == "ENCRYPTED_BYTES"
    assert names["IdentityHash"] == "BYTES"
    for private in ["Sample text", "sample-", "invalid", encoded("Sample text")["value"]]:
        assert private not in repr(result)
    after = deepcopy(row)
    after["fields"]["Title"] = encoded("other title")
    after["recordChangeTag"] = "other-tag"
    after["modified"]["timestamp"] += 10
    result = observe([row], [after])
    assert result.tag_changed and result.changed == (("Title", "ENCRYPTED_BYTES/base64/UTF-8"),)


def _phone_folder():
    row = _sample(FOLDER)
    fields = row["fields"]
    fields["ParentFolder"]["value"]["recordName"] = TOP
    for group in ("ShowIconOnly", "IsTabGroup"):
        for suffix in ("", "_generation", "_deviceIdentifier"):
            del fields[group + suffix]
    return row


def test_phone_created_top_folder_without_optional_groups():
    row = _phone_folder()
    existing = _sample(FOLDER)
    existing["recordName"] = "unrelated"
    existing["fields"]["Title"] = encoded("Earlier folder")
    existing["fields"]["ParentFolder"]["value"]["recordName"] = TOP
    result = check_new_top_folder([existing], [row, existing], "Sample text")
    assert len(result.changed) == 14
    assert dict(result.changed)["Position"] == "BYTES/base64/zlib/default.sortValues"
    assert "sample-" not in repr(result)


def test_phone_rename_with_unrelated_additions_stops_whole_zone_check():
    original = _phone_folder()
    renamed = deepcopy(original)
    renamed["recordChangeTag"] = "sample-next"
    renamed["modified"]["timestamp"] += 10
    fields = renamed["fields"]
    fields["Title"] = encoded("Sample rename")
    fields["IdentityHash"]["value"] = base64.b64encode(b"opaque-other").decode()
    fields["TitleAndIdentityHash_deviceIdentifier"]["value"] = "sample-other-device"
    fields["TitleAndIdentityHash_generation"]["value"] += 1
    extra = [dict(_sample(FOLDER), recordName=f"sample-added-{i}") for i in range(2)]
    with pytest.raises(Halt, match="exactly one"):
        observe([original], [renamed, *extra])
    # Isolated comparison describes the known record only. No write authorization.
    change = observe([original], [renamed])
    assert change.kind == "modified" and change.tag_changed
    assert dict(change.changed) == {
        "IdentityHash": "BYTES", "Title": "ENCRYPTED_BYTES/base64/UTF-8",
        "TitleAndIdentityHash_deviceIdentifier": "STRING",
        "TitleAndIdentityHash_generation": "NUMBER_INT64",
    }
    assert "sample" not in repr(change).lower()


@pytest.mark.parametrize("case", ["ok", "parent", "title", "url", "hidden", "additional", "changed"])
def test_observe_first_link_by_parent_identity(case):
    folder = _phone_folder()
    parent_id = folder["recordName"]
    link = dict(_sample(LINK), recordName="sample-link")
    link["fields"]["ParentFolder"]["value"]["recordName"] = parent_id
    expected = (parent_id, "Sample text", "https://example.invalid/sample")
    before = [folder]
    after = [folder, link]
    if case == "ok":
        result = check_new_link(before, after, *expected)
        assert result.kind == "created" and "sample" not in repr(result).lower()
        return
    if case == "parent":
        link["fields"]["ParentFolder"]["value"]["recordName"] = "sample-other"
    elif case in ("title", "url"):
        link["fields"][case.upper() if case == "url" else "Title"] = encoded("sample-other")
    elif case == "hidden":
        folder["fields"]["IsTabGroup"] = {"type": "NUMBER_INT64", "value": 1}
    elif case == "additional":
        extra = dict(link, recordName="sample-other")
        before.append(extra)
        after.append(extra)
    elif case == "changed":
        after[0] = dict(folder, recordChangeTag="sample-next")
    with pytest.raises(Halt) as error:
        check_new_link(before, after, *expected)
    assert "sample" not in str(error.value).lower()


def test_top_level_link_with_expected_address_does_not_confirm_folder_delivery():
    folder = _phone_folder()
    link = dict(_sample(LINK), recordName="sample-leaf")
    fields = link["fields"]
    fields["ParentFolder"]["value"]["recordName"] = TOP
    for name in list(fields):
        if name.startswith(("ShowIconOnly", "ImageURL", "TopicTitle", "PreviewText", "HasUserDefinedPreviewText")):
            del fields[name]
    before, after = [folder], [folder, link]
    result = observe(before, after)
    assert result.kind == "created" and len(result.changed) == 18
    assert dict(result.changed)["URL"] == "ENCRYPTED_BYTES/base64/UTF-8"
    with pytest.raises(Halt, match="destination"):
        check_new_link(before, after, folder["recordName"], "Sample text", "https://example.invalid/sample")


def test_one_new_folder_is_not_necessarily_the_requested_folder():
    row = _sample(FOLDER)
    parent = row["fields"]["ParentFolder"]["value"]
    # A missing parent also appears at the top of the exported tree.
    with pytest.raises(Halt, match="Unexpected parent"):
        check_new_top_folder([], [row], "Sample text")
    parent["recordName"] = TOP
    with pytest.raises(Halt, match="Unexpected title"):
        check_new_top_folder([], [row], "Different")
    duplicate = dict(row, recordName="sample-other")
    with pytest.raises(Halt, match="unique"):
        check_new_top_folder([duplicate], [row, duplicate], "Sample text")
    # An existing orphan hidden from the export would silently become its child.
    hidden = deepcopy(duplicate)
    hidden["fields"]["IsTabGroup"]["value"] = 1
    hidden["fields"]["ParentFolder"]["value"]["recordName"] = row["recordName"]
    with pytest.raises(Halt, match="empty"):
        check_new_top_folder([hidden], [row, hidden], "Sample text")
    assert check_new_top_folder([], [row], "Sample text").kind == "created"


def test_empty_position_in_folder_does_not_invent_an_order():
    row = _sample(FOLDER)
    row["fields"]["Position"]["value"] = base64.b64encode(zlib.compress(b"{}")).decode()
    assert dict(observe([], [row]).changed)["Position"] == "BYTES/base64/zlib/empty"


@pytest.mark.parametrize("case", ["owner", "zone", "action", "stamp", "generation", "device", "unknown",
                                  "hash", "plugin", "extra", "two"])
def test_reject_unknown_shapes_without_logging_private_values(case):
    row = _sample(LINK)
    fields = row["fields"]
    parent = fields["ParentFolder"]["value"]
    if case == "owner":
        parent["zoneID"]["ownerRecordName"] = ""
    elif case == "zone":
        parent["zoneID"]["zoneName"] = "sample-private"
    elif case == "action":
        parent["action"] = "DELETE_SELF"
    elif case == "stamp":
        row["created"]["timestamp"] = True
    elif case == "generation":
        fields["ParentAndPosition_generation"]["value"] = True
    elif case == "device":
        fields["ParentAndPosition_deviceIdentifier"]["value"] = 123
    elif case == "unknown":
        fields["sample-private_generation"] = fields["DateAdded_generation"]
    elif case == "hash":
        fields["IdentityHash"]["value"] = "?"
    elif case == "plugin":
        row["pluginFields"]["sample-private"] = True
    elif case == "extra":
        fields["DateAdded"]["sample-private"] = 1
    rows = [row]
    if case == "two":
        rows.append(dict(row, recordName="sample-second"))
    with pytest.raises(Halt) as error:
        observe([], rows)
    assert "sample" not in str(error.value)
