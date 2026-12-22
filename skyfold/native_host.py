"""The browser side of Safari bookmarks: Skyfold as a "native messaging host".

The Skyfold Safari Bookmarks extension (Firefox, Chrome, Edge) asks for the bookmarks; the browser
starts Skyfold.exe with its own arguments, and Skyfold answers on stdin/stdout with the bookmarks it
last read from iCloud (a cache in Skyfold's private directory). This process never signs in
and never touches iCloud. The optional organizer exchanges local, scoped snapshots and
reviewed operations separately from the one-way Safari mirror.

Only the extensions named here may start it: the browsers check that against the host manifest, which
Skyfold registers for the current Windows user when Safari bookmarks are turned on.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
from pathlib import Path

HOST = "com.skyfold.bookmarks"
FIREFOX_ID = "safari-bookmarks@skyfold"
CHROME_ID = "jnjmklnljkebbfbhkcjjjfcmmppfpdel"  # from the public key in extension/manifest.chrome.json
# ids the stores gave the extension (Edge Add-ons, Chrome Web Store): added once known
STORE_IDS: tuple[str, ...] = ("ggcdepiimncfgfelhikkbjpdfikmfhdj",)  # Edge Add-ons (Store ID 0RDCK9PBJ2DZ)
CHROMIUM_IDS = (CHROME_ID, *STORE_IDS)
MAX_MESSAGE = 1024 * 1024  # browsers accept at most 1 MB from a host
SAFE_SCHEMES = ("http://", "https://", "ftp://", "mailto:", "file:")
BROWSERS = {  # registry places where each browser looks for hosts (current user)
    "firefox": r"Software\Mozilla\NativeMessagingHosts",
    "chrome": r"Software\Google\Chrome\NativeMessagingHosts",
    "edge": r"Software\Microsoft\Edge\NativeMessagingHosts",
    "chromium": r"Software\Chromium\NativeMessagingHosts",
}


def is_native_call(argv: list[str]) -> bool:
    """Started by a browser for the extension? (Chrome/Edge pass the extension's origin; Firefox the
    host manifest's path and the extension id.)"""
    args = argv[1:]
    if any(a.startswith(f"chrome-extension://{i}/") for i in CHROMIUM_IDS for a in args):
        return True
    return len(args) >= 2 and args[0].lower().endswith(".json") and args[1] == FIREFOX_ID


def cache_file() -> Path:
    from .config import PRIVATE_DIR

    return PRIVATE_DIR / "safari-bookmarks.json"


def cache_owner(apple_id: str) -> str:
    """Whose bookmarks a cache holds: a fingerprint of the Apple ID, never the address itself."""
    name = (apple_id or "").strip().lower()
    return hashlib.sha256(name.encode("utf-8")).hexdigest() if name else ""


def _std_binary():
    """The real stdin/stdout pipes the browser gave this (windowed) process, as binary streams."""
    if sys.platform == "win32":
        import ctypes
        import msvcrt

        k = ctypes.windll.kernel32
        k.GetStdHandle.restype = ctypes.c_void_p
        fin = msvcrt.open_osfhandle(k.GetStdHandle(-10), os.O_RDONLY | os.O_BINARY)
        fout = msvcrt.open_osfhandle(k.GetStdHandle(-11), os.O_WRONLY | os.O_BINARY)
        return os.fdopen(fin, "rb", 0), os.fdopen(fout, "wb", 0)
    return sys.stdin.buffer, sys.stdout.buffer


def _read_exact(stream, n: int) -> bytes | None:
    """n bytes, gathered over as many reads as the pipe needs; None when it ends first."""
    parts, left = [], n
    while left:
        chunk = stream.read(left)
        if not chunk:
            return None  # the browser closed the pipe mid-frame
        parts.append(chunk)
        left -= len(chunk)
    return b"".join(parts)


def read_message(stream) -> dict | None:
    head = _read_exact(stream, 4)
    if head is None:
        return None
    n = struct.unpack("<I", head)[0]
    if n > MAX_MESSAGE:
        return None
    data = _read_exact(stream, n)
    if data is None:
        return None
    try:
        msg = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return msg if isinstance(msg, dict) else None


def write_message(stream, obj: dict) -> None:
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_MESSAGE:
        data = json.dumps({"ok": False, "error": "too-many"}).encode("utf-8")
    remaining = memoryview(struct.pack("<I", len(data)) + data)
    while remaining:
        written = stream.write(remaining)
        if not written:
            raise BrokenPipeError
        remaining = remaining[written:]
    stream.flush()


def _valid_tree(tree) -> bool:
    """A broken cache is not a request to empty the browser folder."""
    if not isinstance(tree, list):
        return False
    stack = list(tree)
    while stack:
        node = stack.pop()
        if not isinstance(node, dict) or not isinstance(node.get("t"), str):
            return False
        if "c" in node:
            if not isinstance(node["c"], list) or "u" in node:
                return False
            stack.extend(node["c"])
        elif not isinstance(node.get("u"), str) or not node["u"].lower().startswith(SAFE_SCHEMES):
            return False
    return True


def answer(msg: dict) -> dict:
    cmd = msg.get("cmd")
    if cmd == "ping":
        return {"ok": True}
    if cmd == "organizer":
        from .bookmark_bridge import respond

        return respond(msg)
    if cmd != "bookmarks":
        return {"ok": False, "error": "unknown"}
    return cached_bookmarks()


def cached_bookmarks(*, local_keys=False):
    """Only the in-process organizer can request private source identities."""
    try:
        from . import auth

        if auth.signed_out():
            return {"ok": False, "error": "no-bookmarks"}  # signed out: nobody's bookmarks are handed out
    except Exception:  # noqa: BLE001 - sign-out state unknown: answer as if signed out, never from the cache
        return {"ok": False, "error": "no-bookmarks"}
    try:
        data = json.loads(cache_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"ok": False, "error": "no-bookmarks"}  # Skyfold hasn't read them yet (or it's turned off)
    except (OSError, ValueError, RecursionError):
        return {"ok": False, "error": "unreadable"}
    # The copy is handed out only to the Apple ID it was read for. A session can expire and someone
    # else sign in without Sign out ever being pressed: the copy of the earlier account may still be
    # there then. One written before 1.2.1 names no owner: it waits for the next read of the bookmarks.
    try:
        from .config import Settings

        settings = Settings.load()
        owner = cache_owner(settings.apple_id) if settings.bookmarks_enabled else ""
    except Exception:  # noqa: BLE001 - who is signed in can't be told: nobody's bookmarks are handed out
        return {"ok": False, "error": "no-bookmarks"}
    if not owner or not isinstance(data, dict) or data.get("owner") != owner:
        return {"ok": False, "error": "no-bookmarks"}
    if not _valid_tree(data.get("tree")):
        return {"ok": False, "error": "unreadable"}
    result = {"ok": True, "updated": data.get("updated"), "tree": data["tree"]}
    if local_keys:
        result["local_keys"] = data.get("local_keys")
    return result


def serve(inp=None, out=None) -> int:
    if inp is None or out is None:
        inp, out = _std_binary()
    while True:
        msg = read_message(inp)
        if msg is None:
            return 0
        try:
            write_message(out, answer(msg))
        except BrokenPipeError:
            return 0


# registration -------------------------------------------------------------------------
def _manifest(path: str, browser: str) -> dict:
    m = {"name": HOST, "description": "Skyfold: Safari bookmarks from iCloud", "path": path, "type": "stdio"}
    if browser == "firefox":
        m["allowed_extensions"] = [FIREFOX_ID]
    else:
        m["allowed_origins"] = [f"chrome-extension://{i}/" for i in CHROMIUM_IDS]
    return m


def register(enable: bool, exe: str | None = None, winreg=None) -> bool:
    """Make the browsers find (or no longer find) Skyfold for the extension. Only for the current
    Windows user, only the keys named HOST. Returns whether anything changed."""
    from .config import PRIVATE_DIR, save_text

    if winreg is None:
        import winreg  # noqa: PLW0621
    exe = exe or sys.executable
    folder = PRIVATE_DIR / "native-host"
    changed = False
    for browser, base in BROWSERS.items():
        key_path = base + "\\" + HOST
        manifest = folder / f"{HOST}.{browser}.json"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                current = winreg.QueryValueEx(k, "")[0]
        except OSError:
            current = None
        if not enable:
            if current is not None and Path(current) == manifest:  # only our own registration
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
                    changed = True
                except OSError:
                    pass
            continue
        text = json.dumps(_manifest(exe, browser), indent=2)
        try:
            old = manifest.read_text(encoding="utf-8")
        except OSError:
            old = None
        if old != text:
            folder.mkdir(parents=True, exist_ok=True)
            save_text(manifest, text)
            changed = True
        if current is None or Path(current) != manifest:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(manifest))
            changed = True
    return changed
