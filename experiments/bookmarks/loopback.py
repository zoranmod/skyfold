"""Optional test harness over Skyfold's native-message framing. Never registered as a host.

One pipe, one synthetic ticket. A second command simulates a server-side title
edit. Closing the pipe discards the whole private fixture, including its journal.
"""

from __future__ import annotations

import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .fixture import MemoryZone
from .probe import LAB_MILLIS, Canary, Halt, Outcome, inspect, run
from .readers import bm, host
from .session_fixture import offline_session


def serve(inp, out, journal: Path) -> None:
    with ExitStack() as stack:
        _exchange(inp, out, journal, stack)


def _exchange(inp, out, journal, stack):
    c = zone = port = None
    while (msg := host.read_message(inp)) is not None:
        try:
            token = msg.get("nonce")
            if not isinstance(token, str):
                raise Halt("Missing test ticket.")
            if c is None:
                c = Canary(token)
                if msg != {"cmd": "start", "nonce": c.nonce, "title": c.title, "url": c.url, "folder": "Inbox"}:
                    raise Halt("Only the lab's original synthetic test is accepted.")
                zone = MemoryZone(c)
                port = stack.enter_context(offline_session(zone))
            elif msg == {"cmd": "simulate-rename", "nonce": c.nonce}:
                zone.rename_in_simulator()
            elif msg != {"cmd": "read", "nonce": c.nonce}:
                raise Halt("Unexpected message.")
            result = run(port, c, journal, millis=LAB_MILLIS)
            if result not in (Outcome.PRESENT, Outcome.RETURNED):
                raise Halt("No confirmation.")
            _, raw = inspect(c, port, empty=False)
            if raw is None or zone.writes != 1:
                raise Halt("Inconsistent result.")
            # Return fields decoded by Skyfold, not echoes of the input.
            title, url = (bm._text(raw["fields"][key]) for key in ("Title", "URL"))
            export = bm.render(bm.build(port.snapshot()), "Safari Bookmarks")
            host.write_message(out, {"ok": True, "offline": True, "writes": zone.writes,
                                     "recordName": raw["recordName"], "tag": raw["recordChangeTag"],
                                     "title": title, "url": url, "folder": "Inbox", "html": export})
        except Exception:
            host.write_message(out, {"ok": False, "offline": True, "error": "invalid-trial"})
            return


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        serve(sys.stdin.buffer, sys.stdout.buffer, Path(tmp) / "loopback.sqlite")
