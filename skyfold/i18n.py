"""The app's wording. The texts in the code are English; German maps English -> German
(i18n_de.py). t() looks a text up, fills in the values and picks the singular where a count is 1.

Usage: t("Downloading {i} of {n}", i=3, n=10). The language is chosen once at start-up (config reads
it from settings.json before any module builds its labels), so changing it needs a restart.
"""

from __future__ import annotations

LANGUAGES = {"en": "English", "de": "Deutsch"}  # what Settings offers, besides "Same as Windows"
_lang = "en"
_catalog: dict[str, str] = {}


from .safelog import Text  # noqa: E402


def windows_languages() -> list[str]:
    """Windows' display languages in the user's order of preference, as tags such as "de-DE"
    (empty where Windows can't say, e.g. in tests on another system)."""
    try:
        import ctypes
        from ctypes import wintypes

        get = ctypes.windll.kernel32.GetUserPreferredUILanguages
        count, size = wintypes.ULONG(0), wintypes.ULONG(0)
        if not get(0x8, ctypes.byref(count), None, ctypes.byref(size)):  # MUI_LANGUAGE_NAME
            return []
        buf = ctypes.create_unicode_buffer(size.value)
        if not get(0x8, ctypes.byref(count), buf, ctypes.byref(size)):
            return []
        return [tag for tag in buf[:size.value].split("\0") if tag]
    except (AttributeError, OSError, ValueError):
        return []


def pick_language(tags: list[str]) -> str:
    """The app's language for "Same as Windows": a code from LANGUAGES, given Windows' display
    languages in order of preference (e.g. ["de-AT", "en-US"]). Only the first counts: someone whose
    Windows is English sees English even with German further down the list."""
    first = tags[0].split("-")[0].lower() if tags else ""
    return first if first in LANGUAGES else "en"


def set_language(code: str) -> None:
    """"system" follows Windows; anything unknown (such as "bs" from the time the app also spoke
    Bosnian) is English."""
    global _lang, _catalog
    if code == "system":
        code = pick_language(windows_languages())
    _lang = code if code in LANGUAGES else "en"
    if _lang == "de":
        from .i18n_de import DE

        _catalog = DE
    else:
        _catalog = {}


def language() -> str:
    return _lang


class Said(Text):
    """t()'s result: Skyfold's own wording that also remembers its English text and values, so a
    message kept for later (the activity history) can be said again in the language of the day."""

    key: str
    args: dict


def t(text: str, **kw) -> str:
    s = _catalog.get(text, text)
    forms = (_forms_de() if _lang == "de" else _FORMS_EN).get(text)
    if forms and kw:
        s = forms(kw, s) if callable(forms) else _form(kw.get(forms[0]), forms[1], forms[2], s)
    shown = {k: _number(v) for k, v in kw.items()} if kw else kw  # (1,284 / 1.284, never 1284)
    out = Said(s.format(**shown) if kw else s)  # marked as Skyfold's own wording (see safelog)
    out.key, out.args = text, kw
    return out


def _number(v):
    if isinstance(v, int) and not isinstance(v, bool) and abs(v) >= 1000:
        from .ui_text import count_text

        return count_text(v)
    return v


def _enc(v):
    if isinstance(v, Said):
        return {"k": v.key, "a": {name: _enc(x) for name, x in v.args.items()}}
    if isinstance(v, (bool, int, float)):
        return v
    return str(v)


def to_record(text) -> str:
    """How a message is kept so it can be shown again in any language ("" for one that can't: text
    put together outside t(), which is then kept as it reads)."""
    import json

    if not isinstance(text, Said):
        return ""
    try:
        return json.dumps(_enc(text), ensure_ascii=False)
    except (TypeError, ValueError):
        return ""


def _dec(v):
    if isinstance(v, dict) and isinstance(v.get("k"), str):
        args = v.get("a") if isinstance(v.get("a"), dict) else {}
        return t(v["k"], **{str(name): _dec(x) for name, x in args.items()})
    return v


def from_record(record: str, fallback: str) -> str:
    """The kept message in the current language; as it was written when it can't be read."""
    import json

    if not record:
        return fallback
    try:
        return str(_dec(json.loads(record)))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return fallback


def _forms_de() -> dict:
    from .i18n_de import FORMS_DE

    return FORMS_DE


def _count(value) -> int | None:
    """The number a count was given as: 7, or "1,284" / "1.284" / "1 284" as the app writes them."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits and len(digits) < 16 else None


def _form(value, one: str | None, few: str | None, many: str) -> str:
    """The wording for this number: one form for 1, the other for everything else. (`few` is
    unused in English; the shape of the tables allows a language with a third form.)"""
    n = _count(value)
    if n is None:
        return many
    return one if (n == 1 and one) else many


def shortcut(keys: str) -> str:
    """A keyboard shortcut as the keyboard of the app's language names it (German: Strg, Entf)."""
    if language() != "de":
        return keys
    return "+".join({"Ctrl": "Strg", "Del": "Entf", "Shift": "Umschalt"}.get(k, k) for k in keys.split("+"))


def _word(n, one: str, few: str, many: str) -> str:
    return _form(n, one, few, many)


# Wordings that change with the number in them: text -> (the count's name, the form for 1, None),
# or a function of the values for texts with two counts. The text itself is the form for every
# other number.
def _photos_videos_en(kw, s):
    return (_word(kw.get("photos"), "{photos} photo", None, "{photos} photos") + " · "
            + _word(kw.get("videos"), "{videos} video", None, "{videos} videos") + " · {size}")


_FORMS_EN = {
    "{n} items are waiting for your OK to be deleted.": ("n", "{n} item is waiting for your OK to be deleted.", None),
    "Finished with {n} errors. Will retry.": ("n", "Finished with {n} error. Will retry.", None),
    "iCloud Drive: finished with {n} errors. Will retry.": ("n", "iCloud Drive: finished with {n} error. Will retry.", None),
    "Notes: finished with {n} errors. Will retry.": ("n", "Notes: finished with {n} error. Will retry.", None),
    "Followed {n} files moved inside the folder": ("n", "Followed {n} file moved inside the folder", None),
    "Photos: {n} missing files are kept until {folder} can be read. Fix its access rights, or move that folder "
    "out of the photos folder.": (
        "n", "Photos: {n} missing file is kept until {folder} can be read. Fix its access rights, or move that "
             "folder out of the photos folder.", None),
    "Photos: {n} missing files are kept for now, part of the photos folder couldn't be read": (
        "n", "Photos: {n} missing file is kept for now, part of the photos folder couldn't be read", None),
    "The first download is done: {n} files. From now on only changes are synced.": (
        "n", "The first download is done: {n} file. From now on only changes are synced.", None),
    "The first sync is done: {n} files downloaded. From now on only changes are synced.": (
        "n", "The first sync is done: {n} file downloaded. From now on only changes are synced.", None),
    "Drive: {name} is no longer synced; {n} files that aren't in iCloud were kept on this PC": (
        "n", "Drive: {name} is no longer synced; {n} file that isn't in iCloud was kept on this PC", None),
    "{prefix}{i} of {n} files": ("n", "{prefix}{i} of {n} file", None),
    "{n} photos were deleted in iCloud": ("n", "{n} photo was deleted in iCloud", None),
    "{n} photos were deleted on this PC": ("n", "{n} photo was deleted on this PC", None),
    "Drive: uploading, {i} of {n} files done": ("n", "Drive: uploading, {i} of {n} file done", None),
    "{files} files · {size}": ("files", "{files} file · {size}", None),
    "{photos} photos · {videos} videos · {size}": _photos_videos_en,
    "Notes: moved {n} notes to other folders": ("n", "Notes: moved {n} note to another folder", None),
    "Smart Sync left {n} new bookmarks for you to choose here.": (
        "n", "Smart Sync left {n} new bookmark for you to choose here.", None),
    "{n} bookmarks are gone from Safari but stay here. Delete them here if you like.": (
        "n", "{n} bookmark is gone from Safari but stays here. Delete it here if you like.", None),
    "{n} days": ("n", "{n} day", None),
    "{n} items": ("n", "{n} item", None),
    "{n} months": ("n", "{n} month", None),
    "{n} notes": ("n", "{n} note", None),
    "Deleting {n} items…": ("n", "Deleting {n} item…", None),
    "{n} items couldn't be deleted: {error}": ("n", "{n} item couldn't be deleted: {error}", None),
    "{n} files or folders were deleted in iCloud Drive": ("n", "{n} file or folder was deleted in iCloud Drive", None),
    "{n} files or folders were deleted on this PC": ("n", "{n} file or folder was deleted on this PC", None),
}
