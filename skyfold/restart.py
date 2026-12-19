"""Start Skyfold again once this copy has closed (after a language change).

A hidden PowerShell waits for this process to end, then starts Skyfold the way Windows would: the
exe of a portable copy, or the Microsoft Store's copy through its app entry (a packaged app must be
started through Windows, not from its install folder). Waiting first matters: a second copy that
starts while this one still runs would see it and step aside."""

from __future__ import annotations

import base64
import logging
import os
import subprocess
import sys
from pathlib import Path

from . import store

log = logging.getLogger(__name__)


def _quoted(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"  # a PowerShell single-quoted string


def command(pid: int, family: str | None = None, exe: str | None = None, script: str | None = None) -> str:
    """The PowerShell that waits for `pid` to end and starts Skyfold again."""
    wait = f"try {{ Wait-Process -Id {int(pid)} -Timeout 60 -ErrorAction SilentlyContinue }} catch {{}}; "
    if family:
        return wait + f"Start-Process -FilePath 'explorer.exe' -ArgumentList {_quoted('shell:AppsFolder\\' + family + '!Skyfold')}"
    if script:  # (from the source: python run.py)
        # Start-Process takes a command line, so a space inside the script path needs a second
        # level of quoting in addition to PowerShell's string literal.
        args = subprocess.list2cmdline([script])
        return wait + f"Start-Process -FilePath {_quoted(exe or sys.executable)} -ArgumentList {_quoted(args)}"
    return wait + f"Start-Process -FilePath {_quoted(exe or sys.executable)} -ArgumentList '--tray'"


def relaunch(pid: int | None = None, popen=subprocess.Popen) -> None:
    """Hand over to the hidden starter; the caller then quits Skyfold."""
    if getattr(sys, "frozen", False):
        cmd = command(pid or os.getpid(), store.family_name(), sys.executable)
    else:
        cmd = command(pid or os.getpid(), None, sys.executable, str(Path(__file__).resolve().parent.parent / "run.py"))
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    encoded = base64.b64encode(cmd.encode("utf-16-le")).decode("ascii")  # (no quoting trouble with any path)
    popen([str(shell), "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
          close_fds=True)
    log.info("Restart: Skyfold starts again once this copy has closed")
