"""No real account or fixtures. Rehearse pyicloud serialization and the production zone reader."""
import json
import uuid
from copy import deepcopy

import pytest
from requests import Response

from .fixture import BASE, MemoryZone
from .probe import PATH, ZONE, Canary, Halt, encoded
from .readers import bm
from .session_fixture import offline_session
from .transport import FIRST, MODIFY, ROOT, SECOND, SUB, Rehearsal, dry_run

NAMES = ("root", "link", "rename", "url", "folder", "move", "second", "reorder", "delete", "conflict")


class ScriptZone(MemoryZone):
    """Independent minimal merge semantics. Only accessible through LocalAdapter."""

    def __init__(self):
        super().__init__(Canary(uuid.uuid4().hex))
        self.records = []
        self.requests = []
        self.fault = None

    def _reply(self, url, data):
        if url == BASE + PATH + "/changes/zone":
            return super()._reply(url, data)
        assert url == BASE + MODIFY
        body = json.loads(data)
        assert body["zoneID"] == ZONE and body["atomic"] is True
        op, = body["operations"]
        self.requests.append(body)
        verb, new = op["operationType"], op["record"]
        key = new["recordName"]
        old = next((x for x in self.records if x["recordName"] == key), None)
        if self.fault == "race":
            old["fields"]["Title"] = encoded("Device version")
            old["recordChangeTag"] = "lab-device-version"
        if (verb == "create" and old is not None) or (verb != "create" and
                (not old or new["recordChangeTag"] != old["recordChangeTag"])):
            row = {"recordName": key, "serverErrorCode": "CONFLICT"}
        else:
            if verb == "create":
                row = deepcopy(new)
                self.records.append(row)
            elif verb == "update":
                old["fields"].update(deepcopy(new["fields"]))
                row = old
            else:
                assert verb == "delete"
                old.clear()
                old.update(recordName=key, deleted=True)
                row = old
            if verb != "delete":
                row["recordChangeTag"] = f"lab-v{len(self.requests)}"
        response = Response()
        response.status_code = 200
        reply = {"records": [deepcopy(row)]}
        if self.fault:
            if self.fault == "lost":
                raise TimeoutError
            if self.fault == "malformed":
                response._content = b"?"
                return response
            if callable(self.fault):
                self.fault(self.records, reply, response)
        response._content = json.dumps(reply).encode()
        return response


@pytest.fixture
def lab():
    zone = ScriptZone()
    with offline_session(zone) as port:
        yield zone, port, Rehearsal(port)


def test_all_operations_one_at_a_time_through_local_adapter(lab):
    zone, port, writer = lab
    tags = {}
    for n, name in enumerate(NAMES[:-1], 1):
        writer.run(name)
        assert len(zone.requests) == n
        assert zone.requests[-1] == dry_run(name)
        op, = zone.requests[-1]["operations"]
        r = op["record"]
        key = r["recordName"]
        assert r.get("recordChangeTag") == tags.get(key)
        if op["operationType"] != "delete":
            tags[key] = f"lab-v{n}"
        if name in ("rename", "url", "move", "reorder"):
            assert list(r["fields"]) == [{"rename": "Title", "url": "URL", "move": "ParentFolder", "reorder": "Position"}[name]]
        root, = bm.build(port.snapshot())
        assert root.name == ROOT and root.title == "Skyfold test"
        if n == 1:
            assert not root.children
        elif name in ("link", "rename", "url", "folder"):
            first = root.children[0]
            assert first.name == FIRST and first.title == ("First" if n == 2 else "Edited")
            assert first.url == "https://example.invalid/" + ("changed" if name in ("url", "folder") else "one")
        else:
            shelf, = root.children
            assert shelf.name == SUB
            order = {"move": [FIRST], "second": [FIRST, SECOND], "reorder": [SECOND, FIRST], "delete": [FIRST]}
            assert [child.name for child in shelf.children] == order[name]
            assert next(child for child in shelf.children if child.name == FIRST).url == "https://example.invalid/changed"
    zone.fault = "race"
    with pytest.raises(Halt, match="Both versions"):
        writer.run("conflict")
    assert zone.requests[-1] == dry_run("conflict")
    pc, remote = writer.conflict
    assert pc["fields"]["Title"] == encoded("PC version")
    assert remote["fields"]["Title"] == encoded("Device version")
    assert pc["recordName"] == remote["recordName"] == FIRST
    assert "recordChangeTag" not in pc
    assert bm.build(port.snapshot())[0].children[0].children[0].title == "Device version"
    with pytest.raises(Halt):
        writer.run("conflict")
    assert len(zone.requests) == len(NAMES)


@pytest.mark.parametrize("fault", [
    "lost", "malformed",
    lambda state, reply, res: setattr(res, "status_code", 503),
    lambda state, reply, res: reply.update(serverErrorCode="DENIED"),
    lambda state, reply, res: reply.update(records=[]),
    lambda state, reply, res: reply.update(records=[None]),
    lambda state, reply, res: reply["records"].append({}),
    lambda state, reply, res: reply["records"][0].update(recordName="other"),
    lambda state, reply, res: reply["records"][0].update(recordChangeTag=""),
    lambda state, reply, res: reply["records"][0].update(recordChangeTag="lab-v2"),
    lambda state, reply, res: reply["records"][0].update(serverErrorCode="CONFLICT"),
    lambda state, reply, res: state[-1]["fields"].update(Extra={}),
    lambda state, reply, res: state[-1].update(recordChangeTag="another"),
    lambda state, reply, res: state[-1]["fields"].update(Title=encoded("Other")),
    lambda state, reply, res: state.clear(),
    lambda state, reply, res: state.append(deepcopy(state[0])),
    lambda state, reply, res: state.append({"recordName": "another"}),
    lambda state, reply, res: state[0].update(recordChangeTag="another"),
    "race",
])
def test_stop_and_read_back_even_with_lost_response(lab, fault):
    zone, _, writer = lab
    writer.run("root")
    writer.run("link")
    pages = zone.pages
    zone.fault = fault
    with pytest.raises(Halt):
        writer.run("rename")
    assert zone.pages == pages + 2 + max(1, len(zone.records))
    with pytest.raises(Halt):
        writer.run("rename")
    assert len(zone.requests) == 3


@pytest.mark.parametrize("fault", ["account", "profile", "unknown", "foreign", "tag", "order", "adapter"])
def test_never_adopt_an_existing_folder_or_retarget(lab, fault):
    zone, port, writer = lab
    writer.run("root")
    if fault in ("account", "profile"):
        setattr(port, fault, "other")
    if fault == "unknown":
        zone.records[0]["fields"]["NewField"] = {}
    if fault == "foreign":
        writer = Rehearsal(port)
    if fault == "tag":
        zone.records[0]["recordChangeTag"] = "unknown"
    if fault == "adapter":
        port.api.session.trust_env = True
    with pytest.raises(Halt):
        writer.run("root" if fault == "foreign" else "rename" if fault == "order" else "link")
    assert writer.stopped and len(zone.requests) == 1


def test_dry_run_never_uses_a_session(monkeypatch):
    monkeypatch.setattr("requests.Session.send", lambda *a, **kw: pytest.fail("unexpected dispatch"))
    for step in NAMES:
        payload = dry_run(step)
        assert len(payload["operations"]) == 1
        assert payload["operations"][0]["operationType"] in ("create", "update", "delete")
    with pytest.raises(Halt):
        dry_run("unrecognized")
    with pytest.raises(Halt):
        Rehearsal(object())


def test_observe_each_change_without_disclosing_values(lab):
    from .observe import observe

    _, port, writer = lab
    before = []
    for name in NAMES[:-1]:
        writer.run(name)
        after = port.snapshot()
        summary = observe(before, after)
        fields = {key for key, _ in summary.changed}
        if name in ("root", "folder"):
            assert fields == {"ParentFolder", "Title", "DateAdded", "Position"}
        elif name in ("link", "second"):
            assert fields == {"ParentFolder", "Title", "DateAdded", "Position", "URL"}
        else:
            assert summary.tag_changed
            assert fields == {dict(rename="Title", url="URL", move="ParentFolder", reorder="Position", delete="deleted")[name]}
        for private in ("Edited", "Shelf", "invalid", "lab-", "Skyfold test", encoded("First")["value"]):
            assert private not in repr(summary)
        before = after


@pytest.mark.parametrize("fault", ["none", "duplicate", "unknown", "bytes", "position", "vanished", "tag"])
def test_unknown_diff_halts_without_echoing_data(lab, fault):
    from .observe import observe

    _, port, writer = lab
    writer.run("root")
    before = port.snapshot()
    row, = deepcopy(before)
    if fault == "unknown":
        row["fields"]["secret"] = encoded("secret")
    if fault == "bytes":
        row["fields"]["Title"]["value"] = "*secret*"
    if fault == "position":
        row["fields"]["Position"]["value"] = encoded("secret")["value"]
    if fault == "tag":
        row["fields"]["Title"] = encoded("secret")
    after = [] if fault == "vanished" else [row, row] if fault == "duplicate" else [row]
    with pytest.raises(Halt) as exc:
        observe(before, after)
    assert "secret" not in str(exc.value)

@pytest.mark.parametrize("name", NAMES)
def test_lost_reply_to_any_step_always_checks_then_stops(lab, name):
    zone, _, writer = lab
    for prior in NAMES[:NAMES.index(name)]:
        writer.run(prior)
    pages = zone.pages
    old_pages = max(1, len(zone.records))
    zone.fault = "lost"
    with pytest.raises(Halt):
        writer.run(name)
    # The fake service commits before the timeout. The observer must fetch
    # the new page count as well as the preflight snapshot, even for creates.
    assert zone.pages == pages + old_pages + max(1, len(zone.records))
    with pytest.raises(Halt):
        writer.run(name)
    assert len(zone.requests) == NAMES.index(name) + 1
