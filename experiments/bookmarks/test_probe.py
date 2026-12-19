"""Integration tests of the lab with the pinned pyicloud models and Skyfold's reader."""

import base64
import json
import sqlite3
import uuid
import zlib
from copy import deepcopy

import pytest

from .fixture import MemoryZone
from .probe import Canary, Halt, Outcome, candidate, encoded, run

NOW = 1790000000123


@pytest.fixture
def trial(tmp_path):
    item = Canary(uuid.uuid4().hex)
    zone = MemoryZone(item)
    log = tmp_path / "attempt.sqlite"
    return zone, lambda: run(zone, item, log, millis=NOW)


def test_create_only_request_matches_web_fields():
    c = Canary(uuid.uuid4().hex)
    body = candidate(c, "parent", NOW)
    assert body["zoneID"] == {"zoneName": "Bookmarks"} and body["atomic"] is True
    op, = body["operations"]
    assert op["operationType"] == "create"
    book = op["record"]
    assert set(book) == {"recordType", "recordName", "fields"}
    assert book["recordName"] == c.record_name and book["recordType"] == "BookmarkLeaf"
    fields = book["fields"]
    assert set(fields) == {"Title", "URL", "ParentFolder", "Position", "DateAdded"}
    for key, value in (("Title", c.title), ("URL", c.url)):
        assert fields[key]["type"] == "ENCRYPTED_BYTES"
        assert base64.b64decode(fields[key]["value"], validate=True).decode() == value
    assert fields["ParentFolder"]["value"] == {"recordName": "parent", "action": "VALIDATE"}
    assert fields["DateAdded"] == {"type": "TIMESTAMP", "value": NOW}
    position = json.loads(zlib.decompress(base64.b64decode(fields["Position"]["value"])))
    assert position["default"]["sortValues"][0]["sortValue"] == 1000


@pytest.mark.parametrize("bad", ["", "fake", "0" * 32, "../", " " * 32, uuid.uuid4().hex.upper()])
def test_no_arbitrary_input(bad):
    with pytest.raises(Halt):
        Canary(bad)


def test_roundtrip_paginated_with_latest_version_and_no_resend(trial):
    zone, attempt = trial
    assert attempt() == Outcome.PRESENT
    assert zone.pages == 4
    assert attempt() == Outcome.PRESENT
    zone.rename_in_simulator()
    assert attempt() == Outcome.RETURNED
    assert attempt() == Outcome.RETURNED
    assert zone.writes == 1
    assert zone.pages > zone.reads


def test_lost_reply_is_reconciled_from_actual_new_record(trial):
    zone, attempt = trial
    write = zone.create_once

    def disconnected(body):
        write(body)
        raise TimeoutError("do not log private data")

    zone.create_once = disconnected
    assert attempt() == Outcome.PRESENT
    assert attempt() == Outcome.PRESENT
    assert zone.writes == 1


@pytest.mark.parametrize("status,body,expected", [
    (200, {"records": []}, Outcome.UNKNOWN),
    (200, {"records": [{"recordName": "other", "recordChangeTag": "v1"}]}, Outcome.UNKNOWN),
    (200, {"records": [{"recordName": "our-id", "recordChangeTag": "v1"}]}, Outcome.UNKNOWN),
    (200, {"records": [{"recordName": "our-id", "serverErrorCode": "ACCESS_DENIED"}]}, Outcome.REJECTED),
    (200, {"records": [{"recordName": "our-id", "serverErrorCode": "CONFLICT"}]}, Outcome.UNKNOWN),
    (200, {"serverErrorCode": "INTERNAL_ERROR"}, Outcome.UNKNOWN),
    (301, {}, Outcome.UNKNOWN),
    (401, {}, Outcome.REJECTED),
    (403, {}, Outcome.REJECTED),
    (429, {}, Outcome.UNKNOWN),
    (503, {}, Outcome.UNKNOWN),
])
def test_no_success_from_post_alone_and_no_automatic_retry(trial, status, body, expected):
    zone, attempt = trial
    calls = []

    def reply(request):
        calls.append(request)
        return status, json.loads(json.dumps(body).replace("our-id", zone.canary.record_name))

    zone.create_once = reply
    assert attempt() == expected
    assert attempt() == Outcome.UNKNOWN
    assert len(calls) == 1


@pytest.mark.parametrize("fault", ["deleted", "renamed", "foreign", "child", "duplicate", "no-tag",
                                   "stale-tag", "tag-change", "partial", "old-marker", "account", "profile"])
def test_suspicious_or_changed_folder_blocks_send(trial, fault):
    zone, attempt = trial
    snapshot = zone.snapshot

    def change():
        if zone.reads == 1:  # fresh check after plan, before handing over the body
            root = zone.records[0]
            if fault == "deleted":
                zone.records.append({"recordName": zone.parent, "deleted": True})
            elif fault == "renamed":
                root["fields"]["Title"] = encoded("Other folder")
            elif fault == "foreign":
                root["zoneID"] = {"zoneName": "Other"}
            elif fault == "child":
                zone.records.append({"recordName": "unsupported", "recordType": "SomethingNew",
                                     "fields": {"ParentFolder": {"value": {"recordName": zone.parent},
                                                                 "type": "REFERENCE"}}})
            elif fault == "duplicate":
                zone.records.append(dict(root, recordName="other"))
            elif fault == "no-tag":
                root.pop("recordChangeTag")
            elif fault == "stale-tag":
                root["recordChangeTag"] = ""
            elif fault == "tag-change":
                root["recordChangeTag"] = "v2"
            elif fault == "partial":
                raise TimeoutError("do not log private data")
            elif fault == "old-marker":
                zone.records.append({"recordName": zone.canary.record_name, "deleted": True})
            else:
                setattr(zone, fault, "switched")
        return snapshot()

    zone.snapshot = change
    with pytest.raises(Halt) as exc:
        attempt()
    assert "private data" not in str(exc.value)
    assert zone.writes == 0


@pytest.mark.parametrize("bad", ["URL", "Title", "ParentFolder", "Position", "type", "id", "version",
                                 "missing", "moved-folder", "tombstone", "duplicate", "stale-rename"])
def test_readback_must_be_unambiguous_and_stable(trial, bad):
    zone, attempt = trial
    assert attempt() == Outcome.PRESENT
    record = zone.records[1]
    if bad in ("URL", "Title", "ParentFolder", "Position"):
        record["fields"][bad] = encoded("wrong")
    elif bad == "type":
        record["recordType"] = "BookmarkList"
    elif bad == "id":
        record["recordName"] = "somebody-else"
    elif bad == "version":
        record.pop("recordChangeTag")
    elif bad == "moved-folder":
        zone.records[0]["recordName"] = "different"
    elif bad == "tombstone":
        zone.records.append({"recordName": record["recordName"], "deleted": True})
    elif bad == "duplicate":
        zone.records.append(dict(record, recordName="other"))
    elif bad == "stale-rename":
        record["fields"]["Title"] = encoded(zone.canary.renamed)
    else:
        zone.records.pop()
        assert attempt() == Outcome.UNKNOWN
        assert zone.writes == 1
        return
    with pytest.raises(Halt):
        attempt()
    assert zone.writes == 1


def test_forced_exit_after_commit_then_reopen_without_replay(trial):
    zone, attempt = trial
    original = zone.create_once

    def crash(request):
        original(request)
        raise SystemExit

    zone.create_once = crash
    with pytest.raises(SystemExit):
        attempt()
    assert attempt() == Outcome.PRESENT
    assert zone.writes == 1


def test_uncertain_send_stays_pending_when_readback_fails(trial):
    zone, attempt = trial
    snap = zone.snapshot

    def interrupted():
        if zone.writes:
            raise TimeoutError
        return snap()

    zone.snapshot = interrupted
    with pytest.raises(Halt):
        attempt()
    zone.snapshot = snap
    assert attempt() == Outcome.PRESENT
    assert zone.writes == 1


def test_restart_on_different_account_never_reads_or_posts(trial):
    zone, attempt = trial
    assert attempt() == Outcome.PRESENT
    reads = zone.reads
    zone.account = "other-account"
    with pytest.raises(Halt):
        attempt()
    assert zone.reads == reads
    assert zone.writes == 1


def test_unwritable_journal_blocks_create(tmp_path):
    c = Canary(uuid.uuid4().hex)
    zone = MemoryZone(c)
    with pytest.raises(sqlite3.Error):
        run(zone, c, tmp_path, millis=NOW)
    assert zone.writes == 0


def test_tampered_page_sequence_blocks_send(monkeypatch, trial):
    zone, attempt = trial
    original = zone._reply

    def broken(url, request):
        reply = original(url, request)
        body = deepcopy(reply.json())
        body["zones"][0].update(moreComing=True, syncToken="same")
        reply._content = json.dumps(body).encode()
        return reply

    monkeypatch.setattr(zone, "_reply", broken)
    with pytest.raises(Halt):
        attempt()
    assert zone.writes == 0
