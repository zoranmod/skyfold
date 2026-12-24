"""The browser extension that comes with Skyfold: its folder, and the buttons that light up in the panel."""
import json

import pytest

from skyfold import browser_extension as be


@pytest.fixture
def places(tmp_path, monkeypatch):
    source, folder = tmp_path / "app", tmp_path / "private" / "browser-extension"
    (source / "icons").mkdir(parents=True)
    (source / "manifest.json").write_text(json.dumps({"version": "1.1.0"}), encoding="utf-8")
    (source / "icons" / "16.png").write_bytes(b"one")
    monkeypatch.setattr(be, "bundled", lambda: source)
    monkeypatch.setattr(be, "FOLDER", folder)
    return source, folder


def test_an_update_renews_the_folder_only_for_someone_who_uses_it(places):
    source, folder = places
    be.refresh()
    assert not folder.exists()  # never opened: nothing is written
    assert be.install() == folder
    (source / "icons" / "16.png").write_bytes(b"two")
    (source / "manifest.json").write_text(json.dumps({"version": "1.2.0"}), encoding="utf-8")
    (folder / "old.js").write_text("gone in the new version", encoding="utf-8")
    be.refresh()
    assert (folder / "icons" / "16.png").read_bytes() == b"two"
    assert json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["version"] == "1.2.0"
    assert sorted(p.name for p in folder.rglob("*") if p.is_file()) == ["16.png", "manifest.json"]


def test_a_folder_that_cannot_be_written_never_stops_skyfold(places, monkeypatch):
    be.install()

    def fail():
        raise PermissionError("in use")

    monkeypatch.setattr(be, "install", fail)
    be.refresh()


def test_the_package_brings_the_extension():
    from pathlib import Path

    text = (Path(__file__).parents[1] / "build.ps1").read_text(encoding="utf-8")
    assert text.index("extension\\build.py") < text.index("-m PyInstaller")
    assert "dist\\extension\\chrome;extension\\chrome" in text


@pytest.mark.parametrize("mode", ["dark", "light", "stealth"])
@pytest.mark.parametrize("glass", [False, True])
def test_the_panels_icon_buttons_show_that_they_can_be_pressed(qapp, monkeypatch, mode, glass):  # noqa: F811
    """The glass panel's own style sheet had hidden the hover effect of the three buttons at the bottom."""
    from skyfold.ui import flyout, glow, theme

    monkeypatch.setattr(glow, "animations_on", lambda: False)
    before = qapp.styleSheet()
    c = theme.palette(mode)
    qapp.setStyleSheet(theme.stylesheet(c))
    f = flyout.Flyout(c)
    try:
        f.glass = glass
        f._glass_style()
        f.show_at(None)
        for button in (f.open_btn, f.folder_btn, f.more_btn, f.gear):
            button.setEnabled(True)
            rest = button.grab().toImage()
            button._light_up(True)
            assert button.grab().toImage() != rest
            button._light_up(False)
            assert button.grab().toImage() == rest
            button._light_up(True)
            button.setEnabled(False)
            off = button.grab().toImage()
            button._light_up(False)
            assert button.grab().toImage() == off  # a button that can't be used never lights up
    finally:
        f.close()
        qapp.setStyleSheet(before)


def test_open_folder_copies_the_path_and_shows_the_folder(qapp, places, monkeypatch):  # noqa: F811
    import subprocess

    from PySide6.QtWidgets import QApplication

    from skyfold.config import Settings
    from skyfold.ui import dialogs, theme

    _source, folder = places
    shown, warned = [], []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **k: shown.append(args))
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(a))
    steps = []
    monkeypatch.setattr(dialogs, "inform", lambda _p, _title, text, **k: steps.append(text))
    d = dialogs.SettingsDialog(Settings(), theme.DARK)
    try:
        d.extension_btn.click()
        assert QApplication.clipboard().text() == str(folder)
        assert shown and shown[0][-1] == str(folder) and (folder / "manifest.json").is_file()
        assert len(steps) == 1 and "edge://extensions" in steps[0] and "Load unpacked" in steps[0]

        def fail():
            raise FileNotFoundError("not part of this copy")

        monkeypatch.setattr(be, "install", fail)
        d.extension_btn.click()
        assert len(warned) == 1 and len(shown) == 1 and len(steps) == 1
    finally:
        d.close()


from tests.test_review27_codex_ui_probes import qapp  # noqa: E402,F401
