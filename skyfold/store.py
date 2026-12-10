"""Skyfold from its Microsoft Store package (MSIX, packaging/msix).

Windows gives a packaged program an identity: its package family name. Skyfold asks for it once, and
when there is one, Skyfold is the Store's copy:
- the Store updates it, so Skyfold's own updater stays off and "Check for updates" opens the Store page;
- starting with Windows is the package's startup task (AppxManifest.xml), which the user turns on and
  off in Settings > Apps > Startup (a packaged program's entry under HKCU\\...\\Run is never read);
- its files live in the package's own folder under %LOCALAPPDATA%\\Packages (see config.PRIVATE_DIR),
  because the install folder is read-only and Windows would otherwise redirect new files under
  %LOCALAPPDATA% to a hidden copy of its own;
- the Safari Bookmarks browser extension can't find it: what it writes under HKCU is seen only by
  itself, never by the browsers (see docs/microsoft-store.md).

Everything here answers "no" outside Windows and outside a package, so the GitHub copy and the tests
behave exactly as before.
"""
from __future__ import annotations

import functools
import logging
import os
import sys

log = logging.getLogger(__name__)

STARTUP_TASK = "SkyfoldStartup"  # the TaskId in packaging/msix/AppxManifest.xml
_ERROR_INSUFFICIENT_BUFFER = 122  # (APPMODEL_ERROR_NO_PACKAGE, 15700: not packaged)
_ACTIVATION_STARTUP_TASK = 1020  # Windows.ApplicationModel.Activation.ActivationKind.StartupTask


@functools.cache
def family_name() -> str | None:
    """The package family name Windows gave this process, or None when it isn't packaged."""
    if sys.platform != "win32":
        return None
    import ctypes

    try:
        get = ctypes.WinDLL("kernel32").GetCurrentPackageFamilyName
    except (OSError, AttributeError):
        return None
    get.restype = ctypes.c_long
    get.argtypes = (ctypes.POINTER(ctypes.c_uint32), ctypes.c_wchar_p)
    n = ctypes.c_uint32(0)
    if get(ctypes.byref(n), None) != _ERROR_INSUFFICIENT_BUFFER:
        return None
    buf = ctypes.create_unicode_buffer(n.value)
    if get(ctypes.byref(n), buf) != 0 or not buf.value:
        return None
    return buf.value


def packaged() -> bool:
    """Whether this is the Microsoft Store's copy of Skyfold."""
    return family_name() is not None


def store_page() -> str:
    """Skyfold's page in the Microsoft Store app (found by the package, so no product id is needed)."""
    return f"ms-windows-store://pdp/?PFN={family_name()}"


STARTUP_SETTINGS = "ms-settings:startupapps"


def open_link(link: str) -> None:
    """Opens a Settings page (ms-settings:) or the Store (ms-windows-store:)."""
    try:
        os.startfile(link)  # type: ignore[attr-defined]  # (Windows only, like the package)
    except OSError as exc:
        log.info("Couldn't open %s: %s", link.split(":", 1)[0], exc)


def startup_task_on() -> bool:
    """The package's startup task as Windows keeps it. State: 0 and 1 off (by the app or the user),
    2 on, 3 off by policy, 4 on by policy. Before Windows has looked at it, the manifest's "on" holds."""
    import winreg

    key = (r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel"
           rf"\SystemAppData\{family_name()}\{STARTUP_TASK}")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            state = winreg.QueryValueEx(k, "State")[0]
    except OSError:
        return True
    return state in (2, 4)


def started_at_logon() -> bool:
    """Whether Windows started this copy through its startup task. A startup task can't pass
    arguments (the GitHub copy's Run entry adds --tray), so the package asks Windows how it was
    started instead: then Skyfold waits in the tray rather than opening its panel."""
    if not packaged():
        return False
    try:
        return _activation_kind() == _ACTIVATION_STARTUP_TASK
    except Exception as exc:  # noqa: BLE001 - not knowing only means the panel opens, as from Start
        log.info("Couldn't tell how Windows started Skyfold: %s", exc)
        return False


def _activation_kind() -> int | None:
    """Windows.ApplicationModel.AppInstance.GetActivatedEventArgs().Kind, through the plain WinRT
    C interface (no extra package): IAppInstanceStatics slot 7, IActivatedEventArgs slot 6."""
    import ctypes
    from ctypes import POINTER, byref, c_int, c_long, c_void_p, c_wchar_p

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                    ("d", ctypes.c_ubyte * 8)]

    combase = ctypes.WinDLL("combase")
    ole32 = ctypes.WinDLL("ole32")

    def call(obj: c_void_p, slot: int, *args, restype=c_long):
        vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        proto = ctypes.WINFUNCTYPE(restype, c_void_p, *([c_void_p] * len(args)))
        return proto(vtable[slot])(obj, *args)

    combase.RoInitialize.restype = c_long
    started = combase.RoInitialize(0) in (0, 1)  # (S_OK / S_FALSE: to be balanced below)
    hstring = c_void_p()
    factory = c_void_p()
    try:
        name = "Windows.ApplicationModel.AppInstance"
        combase.WindowsCreateString.restype = c_long
        if combase.WindowsCreateString(c_wchar_p(name), len(name), byref(hstring)) < 0:
            return None
        iid = GUID()
        ole32.IIDFromString(c_wchar_p("{9d11e77f-9ea6-47af-a6ec-46784c5ba254}"), byref(iid))  # IAppInstanceStatics
        combase.RoGetActivationFactory.restype = c_long
        if combase.RoGetActivationFactory(hstring, byref(iid), byref(factory)) < 0 or not factory:
            return None
        event = c_void_p()
        if call(factory, 7, byref(event)) < 0 or not event:  # GetActivatedEventArgs
            return None
        try:
            kind = c_int(-1)
            return kind.value if call(event, 6, byref(kind)) >= 0 else None  # get_Kind
        finally:
            call(event, 2, restype=ctypes.c_ulong)  # Release
    finally:
        if factory:
            call(factory, 2, restype=ctypes.c_ulong)
        if hstring:
            combase.WindowsDeleteString(hstring)
        if started:
            combase.RoUninitialize()
