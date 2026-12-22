"""A simulated Safari library in which one client reports its old copy of an edited bookmark as a new one.

Synthetic only: identities, values and a clock. No CloudKit shapes, no session, no transport. It models
what docs/bookmarks-protocol.md observed four times (a second identity with the old title, address or
place, seconds to hours after an edit, once with no Skyfold write at all) and nothing about its cause.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace


class Exists(Exception):
    """A create with a record name the zone already holds or held. CloudKit refuses it as well."""


class Conflict(Exception):
    """An update with a version tag that is no longer the record's."""


@dataclass(frozen=True)
class Record:
    name: str
    title: str
    url: str
    parent: str
    device: str
    created: int
    tag: int = 1


class Zone:
    def __init__(self):
        self.now = 0
        self.live: dict[str, Record] = {}
        self.gone: set[str] = set()
        self.clients: list = []
        self.writes: Counter = Counter()
        self._names = 0

    def fresh(self) -> str:
        self._names += 1
        return f"rec-{self._names:04d}"

    def create(self, device, title, url, parent, name=None) -> str:
        name = name or self.fresh()
        if name in self.live or name in self.gone:
            raise Exists(name)
        self.live[name] = Record(name, title, url, parent, device, self.now)
        self.writes[device] += 1
        return name

    def update(self, device, name, tag=None, **values) -> Record:
        old = self.live[name]
        if tag is not None and tag != old.tag:
            raise Conflict(name)
        self.live[name] = replace(old, tag=old.tag + 1, **values)
        self.writes[device] += 1
        return self.live[name]

    def delete(self, device, name) -> None:
        del self.live[name]
        self.gone.add(name)
        self.writes[device] += 1

    def advance(self, seconds: int) -> None:
        for client in self.clients:  # an awake client notices an edit when it is made, not at the next read
            client.wake(self)
        self.now += seconds
        for client in self.clients:
            client.wake(self)

    def links(self) -> list[dict]:
        """One complete read, as Skyfold's cache gives it: identity, title, address, folder."""
        return [dict(id=r.name, title=r.title, url=r.url, folder=r.parent) for r in self.live.values()]


class StaleClient:
    """Keeps what it saw. When a bookmark it knows is edited (or, with on_delete, removed) elsewhere, it
    later reports its old copy as a new bookmark, under its own device name. While asleep it does nothing,
    so the delay has no upper bound: the copy comes when the device next wakes."""

    def __init__(self, zone: Zone, *, delay=600, device="stale", on_delete=False):
        self.delay, self.device, self.on_delete = delay, device, on_delete
        self.awake = True
        self.seen: dict[str, tuple] = {}
        self.due: list[tuple] = []
        zone.clients.append(self)
        self.wake(zone)

    def wake(self, zone: Zone) -> None:
        if not self.awake:
            return
        for name, record in list(zone.live.items()):
            values = (record.title, record.url, record.parent)
            old = self.seen.get(name)
            if old is not None and old != values and record.device != self.device:
                self.due.append((zone.now + self.delay, old))
            self.seen[name] = values
        for name in [n for n in self.seen if n not in zone.live]:
            old = self.seen.pop(name)
            if self.on_delete:
                self.due.append((zone.now + self.delay, old))
        ready = [entry for entry in self.due if entry[0] <= zone.now]
        self.due = [entry for entry in self.due if entry[0] > zone.now]
        for _, (title, url, parent) in ready:
            name = zone.create(self.device, title, url, parent)
            self.seen[name] = (title, url, parent)
