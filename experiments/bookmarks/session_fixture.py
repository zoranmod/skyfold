"""Exercise the pinned pyicloud session with only an in-process Requests adapter."""

from __future__ import annotations

from contextlib import contextmanager
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from pyicloud.session import PyiCloudSession
from requests.adapters import BaseAdapter

from .fixture import BASE, MemoryZone
from .probe import LAB_MILLIS, PATH, Halt, candidate
from .readers import bm


class LocalAdapter(BaseAdapter):
    """Reject every request except the two local JSON routes. No socket code."""

    def __init__(self, zone):
        self.zone = zone
        self.calls = []

    def send(self, request, **options):
        if (request.method != "POST" or request.url not in
                (BASE + PATH + "/changes/zone", BASE + PATH + "/records/modify")
                or "Cookie" in request.headers or "Authorization" in request.headers
                or options.get("verify") is not True or options.get("timeout") != 60
                or request.headers.get("Content-Type") != "application/json"):
            raise Halt("Not a lab request.")
        self.calls.append(request.url.rsplit("/", 1)[1])
        response = self.zone._reply(request.url, request.body)
        response.url = request.url
        response.request = request
        response.headers["Content-Type"] = "application/json"
        return response

    def close(self):
        pass


class SessionPort:
    """A single canary over pyicloud. Only constructed with the local fixture."""

    def __init__(self, zone, api):
        self.account, self.profile = zone.account, zone.profile
        self.api = api
        self.canary = zone.canary
        self.parent = zone.parent
        self.used = False

    def _session(self):
        session = self.api.session
        if (self.api.get_webservice_url("ckdatabasews") != BASE or session.trust_env or self.api.params
                or set(session.adapters) != {BASE + "/"} or type(session.adapters[BASE + "/"]) is not LocalAdapter):
            raise Halt("The offline adapter is required.")
        return session

    def snapshot(self):
        self._session()
        return bm.fetch(self.api)

    def create_once(self, request):
        session = self._session()
        if self.used or request != candidate(self.canary, self.parent, LAB_MILLIS):
            raise Halt("Only a single lab marker is accepted.")
        self.used = True
        # request_raw lets us distinguish HTTP status from per-record results.
        res = session.request_raw("POST", BASE + PATH + "/records/modify", json=request, params={},
                                  timeout=60, allow_redirects=False)
        try:
            return res.status_code, res.json()
        except ValueError:
            return res.status_code, {}


@contextmanager
def offline_session(zone: MemoryZone):
    with TemporaryDirectory() as empty:
        api = SimpleNamespace(account_name="bookmarks@skyfold.invalid",
                              get_webservice_url=zone.service_url, params={})
        with PyiCloudSession(api, "lab", empty, verify=True) as session:
            # No restored tokens, proxy use, default HTTP(S) transports or real account paths.
            session.trust_env = False
            session.adapters.clear()
            session.mount(BASE + "/", LocalAdapter(zone))
            api.session = session
            yield SessionPort(zone, api)
