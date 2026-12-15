"""Skyfold speaks English and German. t() looks a text up, fills in values and picks singulars; a
language stored by an older version ("bs") is read without complaint and gives English."""

from __future__ import annotations

import ast
import json
import string
from pathlib import Path

import pytest

from skyfold import config, i18n

ROOT = Path(__file__).resolve().parent.parent / "skyfold"


def _used_keys() -> set[str]:
    keys: set[str] = set()
    for p in ROOT.rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "t"
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                keys.add(node.args[0].value)
    return keys


def test_every_text_is_a_valid_format_string():
    """t() calls str.format on a text that is given values: a stray brace would fail only when shown."""
    for text in _used_keys():
        list(string.Formatter().parse(text))  # raises ValueError on "{" without "}"


def test_every_singular_belongs_to_a_text_the_app_uses():
    unused = sorted(k for k in i18n._FORMS_EN if k not in _used_keys())
    assert not unused, "\n".join(unused)



@pytest.fixture
def english_after():
    yield
    i18n.set_language("en")  # (the rest of the suite runs in English)


def test_english_and_german_are_offered():
    assert i18n.LANGUAGES == {"en": "English", "de": "Deutsch"}
    assert not hasattr(i18n, "BS") and not hasattr(i18n, "_FORMS_BS")


@pytest.mark.parametrize("code", ["bs", "en", "fr", "", None])
def test_any_other_language_asked_for_gives_english(code, english_after):
    i18n.set_language(code)
    assert i18n.language() == "en"
    assert i18n.t("Downloading {i} of {n}", i=2, n=5) == "Downloading 2 of 5"
    assert i18n.t("Settings") == "Settings" and i18n.t("{n} items", n=3) == "3 items"


def test_german_is_looked_up_and_counts_its_singular(english_after):
    i18n.set_language("de")
    assert i18n.language() == "de"
    assert i18n.t("Settings") == "Einstellungen"
    assert i18n.t("{n} items", n=1) == "1 Objekt" and i18n.t("{n} items", n=3) == "3 Objekte"
    assert i18n.t("{photos} photos · {videos} videos · {size}", photos=1, videos=2, size="5 MB") \
        == "1 Foto · 2 Videos · 5 MB"
    i18n.set_language("en")
    assert i18n.t("Settings") == "Settings"


def test_settings_saved_in_bosnian_load_and_show_english(tmp_path, monkeypatch, english_after):
    """A settings.json from the time the app had Bosnian: every choice is kept, and the language it
    asks for gives English."""
    file = tmp_path / "settings.json"
    stored = json.dumps({"language": "bs", "theme": "oled", "poll_minutes": 7})
    file.write_text(stored, encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", file)
    s = config.Settings.load()
    assert (s.theme, s.poll_minutes, s.language) == ("oled", 7, "bs")
    i18n.set_language(s.language)
    assert i18n.language() == "en" and i18n.t("Settings…") == "Settings…"
    assert file.read_text(encoding="utf-8") == stored


def test_a_new_copy_follows_windows():
    assert config.Settings().language == "system"


def test_the_settings_window_offers_the_languages(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QLabel

    from skyfold.ui import dialogs, theme

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    d = dialogs.SettingsDialog(config.Settings(language="de"), theme.LIGHT)
    try:
        assert "Language" in [w.text() for w in d.findChildren(QLabel)]
        assert [d.lang.itemData(i) for i in range(d.lang.count())] == ["system", "en", "de"]
        assert [d.lang.itemText(i) for i in range(d.lang.count())] == ["Same as Windows", "English", "Deutsch"]
        assert d.lang.currentData() == "de"
        assert d.theme.count() >= 4  # (the choice above it is still there)
    finally:
        d.close()
        app.processEvents()


def test_choosing_only_a_language_is_saved(tmp_path, monkeypatch):
    """Codex review B2: the language combo was not wired to Settings' apply-at-once, so choosing
    Deutsch alone changed nothing."""
    import time

    from PySide6.QtWidgets import QApplication

    from skyfold.ui import dialogs, theme

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    d = dialogs.SettingsDialog(config.Settings(language="en"), theme.LIGHT)
    seen = []
    d.changed.connect(lambda: seen.append(d.result_settings().language))
    try:
        d.lang.setCurrentIndex(d.lang.findData("de"))
        end = time.monotonic() + 2
        while not seen and time.monotonic() < end:
            app.processEvents()
        assert seen == ["de"]
    finally:
        d.close()
        app.processEvents()
