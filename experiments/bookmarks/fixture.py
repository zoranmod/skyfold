"""CloudKit-shaped fixture for the bookmark canary. No network, profile or real account."""

from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace

from requests import Request, Response

from skyfold import bookmarks as bm

from .probe import PATH, TOP, ZONE, Canary, encoded

BASE = "https://bookmarks.invalid"


class MemoryZone:
    """Simulate a service implementing ONLY a single synthetic create and readback.

    The prepared bytes cross a real JSON boundary. This does not certify the
    private Safari schema, authorization or indexing on any Apple device.
    """

    def __init__(self, canary: Canary):
        self.canary = canary
        self.account, self.profile = "test-account", "test-profile"
        self.parent = "fixture-folder"
        self.records = [
            {"recordName": self.parent, "recordType": "BookmarkList", "recordChangeTag": "folder-v1",
             "fields": {"Title": encoded(canary.folder),
                        "ParentFolder": {"type": "REFERENCE", "value": {"recordName": TOP}}}},
        ]
        self.writes = self.reads = self.pages = 0
        self.reader = SimpleNamespace(get_webservice_url=self.service_url, session=self, params={})

    @staticmethod
    def service_url(name):
        if name != "ckdatabasews":
            raise AssertionError("Unsupported service.")
        return BASE

    def snapshot(self):
        self.reads += 1
        return bm.fetch(self.reader)

    def create_once(self, request: dict):
        response = self.post(BASE + PATH + "/records/modify", json=request, params={},
                             timeout=60, allow_redirects=False)
        return response.status_code, response.json()

    def post(self, url, *, json, params, timeout, allow_redirects):
        if allow_redirects is not False or params or timeout != 60:
            raise AssertionError("Unexpected request settings.")
        # Request.prepare only serializes. This class has no Session or send method.
        wire = Request("POST", url, json=json).prepare()
        return self._reply(wire.url, wire.body)

    def _reply(self, url, data):
        body = json.loads(data)
        if url == BASE + PATH + "/changes/zone":
            self.pages += 1
            zone, = body["zones"]
            if zone["zoneID"] != ZONE:
                raise AssertionError("Unexpected zone.")
            start = int(zone.get("syncToken", 0))
            page = {"zoneID": ZONE, "records": self.records[start:start + 1],
                    "moreComing": start + 1 < len(self.records), "syncToken": str(start + 1)}
            result = {"zones": [page]}
        elif url == BASE + PATH + "/records/modify":
            self.writes += 1
            op, = body["operations"]
            if body.get("zoneID") != ZONE or body.get("atomic") is not True or op["operationType"] != "create":
                raise AssertionError("This fixture supports only one create.")
            item = op["record"]
            fields = item["fields"]
            if (item["recordType"] != "BookmarkLeaf" or item["recordName"] != self.canary.record_name
                    or fields["ParentFolder"]["value"]["recordName"] != self.parent
                    or fields["Title"] != encoded(self.canary.title) or fields["URL"] != encoded(self.canary.url)
                    or "recordChangeTag" in item):
                raise AssertionError("Only this fixture's own synthetic marker may be added.")
            if any(r["recordName"] == item["recordName"] for r in self.records):
                result = {"records": [{"recordName": item["recordName"], "serverErrorCode": "CONFLICT"}]}
            else:
                created = {**item, "recordChangeTag": "created-v1"}
                self.records.append(created)
                result = {"records": [created]}
        else:
            raise AssertionError("Unsupported path.")
        response = Response()
        response.status_code = 200
        response._content = json.dumps(result).encode()
        return response

    def rename_in_simulator(self):
        record = deepcopy(self.records[-1])
        if record["recordName"] != self.canary.record_name:
            raise AssertionError("No test bookmark.")
        record["recordChangeTag"] = "renamed-v2"
        record["fields"]["Title"] = encoded(self.canary.renamed)
        self.records.append(record)
