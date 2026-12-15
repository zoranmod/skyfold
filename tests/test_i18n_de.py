"""German: every text the app shows has a German wording that keeps its {values}, so a new English
text without one fails here instead of showing up half in English."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from skyfold import i18n
from skyfold.i18n_de import DE, FORMS_DE

ROOT = Path(__file__).resolve().parent.parent / "skyfold"
VALUES = re.compile(r"\{[^}]*\}")


def _texts_in_code() -> set[str]:
    """The literal texts given to t() anywhere in the app."""
    keys: set[str] = set()
    for p in ROOT.rglob("*.py"):
        if p.name.startswith("i18n"):
            continue
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "t" and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                keys.add(node.args[0].value)
    return keys


def _texts_given_through_names() -> set[str]:
    """Texts that reach t() through a table (t(label), t(MONTH_NAMES[m])…)."""
    from skyfold.bookmarks import SAFARI_FOLDERS
    from skyfold.config import FOLDER_STRUCTURES
    from skyfold.notes_view import _MEDIA_TEXT
    from skyfold.ui.photos_window import MONTH_NAMES, WEEKDAYS
    from skyfold.ui.tokens import THEME_NAMES

    reasons = re.findall(r'return "([^"]+)"', (ROOT / "drive_engine.py").read_text(encoding="utf-8")
                         .split("def windows_name_problem", 1)[1].split("\ndef ", 1)[0])
    assert len(reasons) >= 4
    return {*SAFARI_FOLDERS.values(), *FOLDER_STRUCTURES.values(), *_MEDIA_TEXT.values(), *MONTH_NAMES,
            *WEEKDAYS, *THEME_NAMES.values(), *reasons}


def test_every_text_has_a_german_wording():
    missing = sorted((_texts_in_code() | _texts_given_through_names()) - DE.keys())
    assert not missing, "No German for:\n" + "\n".join(missing)


def test_german_keeps_every_value_and_has_no_stray_brace():
    for en, de in DE.items():
        assert sorted(VALUES.findall(en)) == sorted(VALUES.findall(de)), en
        list(__import__("string").Formatter().parse(de))  # raises on "{" without "}"


def test_every_text_with_a_singular_has_one_in_german():
    assert set(FORMS_DE) == set(i18n._FORMS_EN)
    for en, form in FORMS_DE.items():
        if callable(form):
            continue
        name, one, _ = form
        assert "{" + name + "}" in en and sorted(VALUES.findall(one)) == sorted(VALUES.findall(en)), en


def test_german_is_not_left_in_english():
    """A wording identical to the English is fine for names (OLED, Video, iCloud Drive…), not for
    sentences."""
    same = sorted(en for en, de in DE.items() if en == de and len(en.split()) > 3)
    assert not same, "\n".join(same)


@pytest.mark.parametrize("tags, expected", [
    (["de-DE"], "de"), (["de-AT", "en-US"], "de"), (["de-CH"], "de"),
    (["en-US"], "en"), (["en-GB", "de-DE"], "en"), (["fr-FR"], "en"), ([], "en"),
])
def test_same_as_windows_picks_the_language(tags, expected):
    assert i18n.pick_language(tags) == expected


def test_numbers_follow_the_language():
    from skyfold.ui_text import count_text, size_text

    try:
        i18n.set_language("de")
        assert count_text(1234567) == "1.234.567" and size_text(1_500_000_000) == "1,5 GB"
        i18n.set_language("en")
        assert count_text(1234567) == "1,234,567" and size_text(1_500_000_000) == "1.5 GB"
    finally:
        i18n.set_language("en")


def test_texts_made_when_the_app_loads_are_already_german(_account_files_in_tmp):
    """Some texts are made once, when their module is imported (the panel's state titles…): the
    language must be chosen before that, whatever module the app imports first."""
    import subprocess
    import sys

    from skyfold import config

    config.SETTINGS_FILE.write_text('{"language": "de"}', encoding="utf-8")
    code = """
import skyfold.app
from skyfold import i18n
from skyfold.i18n_de import DE
from skyfold.ui.flyout import STATE_TITLES
assert i18n.language() == "de"
assert STATE_TITLES["idle"] == DE["Everything is in sync"], STATE_TITLES["idle"]
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60, cwd=Path(__file__).resolve().parents[1],
                   env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"})
