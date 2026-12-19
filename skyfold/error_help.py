"""What a sync problem means, in plain words, for the problem window and the activity row's tip.

The activity keeps the technical line ("Couldn't delete in iCloud (IMG_1.HEIC): PyiCloudAPIResponseException
(503)"); this reads it and says what it was doing, why it most likely happened and whether you need
to do anything. Only the action and the status code are read, never file names."""

from __future__ import annotations

import re

from .i18n import t

# What Skyfold was doing, by the line's text before its first value. The keys are the very texts the
# sync writes (in whichever language is on); the sentences are written out for the translation check.
def _doing() -> list[tuple[str, str]]:
    return [
        (t("Couldn't delete in iCloud ({name}): {error}"),
         t("Skyfold was deleting a file in iCloud (it was deleted on this PC).")),
        (t("Couldn't delete {name}: {error}"), t("Skyfold was deleting a file.")),
        (t("Upload failed ({name}): {error}"), t("Skyfold was sending a file from this PC to iCloud.")),
        (t("Download failed ({name}): {error}"), t("Skyfold was downloading a file from iCloud.")),
        (t("Couldn't create folder in iCloud ({name}): {error}"), t("Skyfold was creating a folder in iCloud.")),
        (t("Couldn't create folder ({name}): {error}"), t("Skyfold was creating a folder on this PC.")),
        (t("Couldn't read {name}: {error}"), t("Skyfold was reading a file.")),
        (t("Drive: iCloud didn't let Skyfold read the folder {name}. It is left as it is and tried again "
           "next time."), t("Skyfold was reading a folder in iCloud Drive.")),
    ]


def _status(message: str) -> int | None:
    found = re.findall(r"\((\d{3})\)", message)
    return int(found[-1]) if found else None


def _why(message: str) -> tuple[str, bool | str] | None:
    """(what most likely happened, whether it fixes itself) for the line, or None if not known."""
    low = message.lower()
    code = _status(message)
    if code in (500, 502, 503, 504):
        return t("Apple's iCloud server was busy or briefly unavailable (error {code}). This is on Apple's "
                 "side, not on your PC or your connection.", code=code), True
    if code == 429:
        return t("iCloud asked Skyfold to slow down for a moment (too many requests, error 429)."), True
    if code in (401, 421, 450):
        return t("Your sign-in to iCloud ran out (error {code}). Skyfold renews it, or asks you to sign in "
                 "again.", code=code), True
    if code == 403:
        return t("iCloud doesn't allow this here (error 403), for example in a folder someone shares with "
                 "you as view only."), False
    if code == 404:
        return t("iCloud no longer has this item (error 404). It was most likely deleted or moved on another "
                 "device meanwhile."), True
    if code in (409, 412):
        return t("The item changed in iCloud at the same moment (error {code}), for example on your iPhone. "
                 "Skyfold looks at it again.", code=code), True
    if code == 400:
        return t("iCloud refused this request (error 400). This happens with an item iCloud handles "
                 "differently, such as a folder someone else shares, or briefly on Apple's side."), False
    if "sync database" in low or "disk space" in low:
        return t("Skyfold couldn't open its own sync data on this PC. The disk is most likely full, or "
                 "another program holds the file."), "disk"
    if any(w in low for w in ("timed out", "timeout", "connection", "network", "reach")):
        return t("The connection to Apple dropped or was too slow."), True
    if "denied" in low or "permission" in low or "being used" in low or "in use" in low:
        return t("Windows didn't let Skyfold use the file: another program has it open, or it is "
                 "protected."), True
    return None


def explain(message: str) -> str:
    """A few plain sentences for the problem window: doing what, why, and what happens now."""
    parts = []
    for key, doing in _doing():
        head = str(key).split("{", 1)[0].rstrip(" (:")
        if head and message.startswith(head):
            parts.append(str(doing))
            break
    why = _why(message)
    if why is not None:
        parts.append(why[0])
        if why[1] == "disk":
            parts.append(t("Nothing was lost. Free some space on the disk, then choose Try again now."))
            return "\n\n".join(parts)
        parts.append(t("Nothing was lost. Skyfold tries again by itself; you don't need to do anything.")
                     if why[1] else
                     t("Skyfold tries again by itself. If it keeps coming back, copy the text and report it "
                       "in an issue."))
    else:
        parts.append(t("Skyfold tries again by itself."))
    return "\n\n".join(parts)


def short(message: str) -> str | None:
    """One line for the activity row's tip (the why only), or None."""
    why = _why(message)
    return why[0] if why is not None else None
