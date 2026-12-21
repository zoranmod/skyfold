"""Run from the Skyfold source checkout on the Mac. See docs/favorites.md."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from skyfold import favorites_wire as wire


def _save(path: Path, contents: bytes):
    """Same-volume, private, durable replacement of our own local state."""
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(contents)
            target.flush()
            os.fsync(target.fileno())
        os.replace(name, path)
        if sys.platform == "darwin":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def _exclusive(folder: Path):
    import fcntl

    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.stat()
    if folder.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError
    with (folder / "lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def pair(folder: Path):
    """One secret per pair. Never print a key again or silently reset an existing pair."""
    if not sys.stdout.isatty():
        raise PermissionError
    code = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    with (folder / "key").open("xb") as key_file:
        key_file.write(wire.pairing_key(code))
        key_file.flush()
        os.fsync(key_file.fileno())
    print("Enter this code privately in Skyfold on your PC. Do not send it in chat.")
    print(code)


def sync_once(folder: Path, drive: Path, receiver, *, apply=False, assist=False):
    key = (folder / "key").read_bytes()
    packet = drive / wire.filename(key)
    if not packet.exists():
        return "waiting"
    raw = wire.read_packet(packet)
    revision, tree = wire.unseal(key, raw)
    marker = folder / "seen.json"
    digest = hashlib.sha256(raw).hexdigest()
    seen = json.loads(marker.read_bytes()) if marker.exists() else {}
    if (revision < seen.get("revision", 0)
            or (revision == seen.get("revision") and digest != seen["digest"])):
        return "stale"
    if revision != seen.get("revision"):
        _save(marker, wire.encode(dict(revision=revision, digest=digest)))
    # An unconfirmed attempt survives a crash. Only an exact match clears it.
    baseline = folder / "confirmed.sff"
    pending = folder / "pending"
    prior = None
    if baseline.exists():
        old_revision, prior = wire.unseal(key, wire.read_packet(baseline))
        if old_revision > revision or (old_revision == revision and prior != tree):
            return "stale"
    result = receiver.apply_favorites(tree, prior, apply=False)
    if result != "matched" and pending.exists():
        return "uncertain"
    offer = folder / "offered"
    if assist and result == "ready" and offer.exists() and offer.read_text("ascii") == digest:
        return "declined"
    if (apply or assist) and result == "ready" and prior is not None:
        # Only a local authenticated baseline which still equals actual Favorites
        # can be used as the backup. No Safari action before the durable flag.
        if receiver.read_favorites() != prior:
            return "changed"
        if wire.read_packet(packet) != raw:
            return "stale"
        _save(folder / "before.sff", wire.read_packet(baseline))
        if assist:
            # Closing the panel declines this revision, even across restarts.
            # An explicit --apply can reopen it, never an uncertain drag.
            _save(offer, digest.encode("ascii"))
        _save(pending, digest.encode("ascii"))
        result = receiver.apply_favorites(tree, prior, apply=True)
        if result in ("cancelled", "changed", "review", "unavailable"):
            pending.unlink()
    if result in ("matched", "applied"):
        if receiver.read_favorites() != tree:
            return "uncertain" if pending.exists() else "changed"
        if not baseline.exists() or wire.read_packet(baseline) != raw:
            _save(baseline, raw)
        pending.unlink(missing_ok=True)
    return result


MESSAGES = {
    "waiting": "Waiting for the PC snapshot in iCloud Drive.",
    "matched": "Safari Favorites match the PC, including order and folders.",
    "ready": "One link can be added. Run with --apply to review it on this Mac.",
    "applied": "Verified the updated Safari Favorites.",
    "cancelled": "Cancelled before the drag.",
    "declined": "Already offered. Run with --apply to review again.",
    "review": "Review the differences manually. No automatic replacement.",
    "changed": "Safari changed independently. Check both copies.",
    "stale": "Old or replaced snapshot. Check the PC and iCloud Drive.",
    "unavailable": "Open Edit Bookmarks in Safari and fully expand Favorites.",
    "uncertain": "An attempt is unconfirmed. Check Safari before continuing.",
    "error": "Cannot verify the snapshot or local state. Check pairing and access.",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pair", action="store_true")
    mode.add_argument("--watch", action="store_true")
    mode.add_argument("--assist", action="store_true",
                      help="Watch and offer one verified addition per revision. Requires a manual drag.")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("Requires macOS")
    os.umask(0o077)
    folder = Path.home() / "Library/Application Support/Skyfold Favorites"
    drive = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs"
    if args.pair:
        with _exclusive(folder):
            pair(folder)
        return 0
    from experiments.bookmarks import mac_receiver
    print("Focus Safari Edit Bookmarks within five seconds. Fully expand Favorites.")
    time.sleep(5)
    last = None
    while True:
        try:
            with _exclusive(folder):
                result = sync_once(folder, drive, mac_receiver, apply=args.apply, assist=args.assist)
        except Exception:
            result = "error"
        if result != last:
            print(MESSAGES.get(result, MESSAGES["error"]), flush=True)
            last = result
        if not (args.watch or args.assist):
            return 0 if result in ("matched", "applied", "ready") else 1
        time.sleep(30)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:
        sys.exit(MESSAGES["error"])
