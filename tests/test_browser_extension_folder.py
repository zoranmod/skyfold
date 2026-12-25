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
    assert "extension\\signed\\skyfold-safari-bookmarks.xpi;extension\\signed" in text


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
    answers = ["cancel", "firefox", "chromium", "chromium"]
    monkeypatch.setattr(be, "signed", lambda: folder / be.XPI)
    monkeypatch.setattr(dialogs, "choose", lambda *a, **k: answers.pop(0))
    opened = []
    monkeypatch.setattr(be, "open_in_firefox", lambda: opened.append(1) or True)
    d = dialogs.SettingsDialog(Settings(), theme.DARK)
    try:
        d.extension_btn.click()
        assert not shown and not steps  # Cancel: nothing happens
        d.extension_btn.click()
        assert opened == [1] and "Choose Add" in steps.pop() and not shown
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


def test_the_copy_for_firefox_is_the_same_extension_signed_by_mozilla():
    """A change to the extension needs a new version signed at addons.mozilla.org (extension/signed)."""
    import zipfile
    from pathlib import Path

    root = Path(__file__).parents[1]
    with zipfile.ZipFile(root / "extension" / "signed" / be.XPI) as z:
        names = set(z.namelist())
        assert {"META-INF/mozilla.rsa", "META-INF/manifest.mf"} <= names
        ours = json.loads((root / "extension" / "manifest.firefox.json").read_text(encoding="utf-8"))
        assert json.loads(z.read("manifest.json")) == ours
        for name in ("background.js", "organizer.js", "popup.html", "popup.js", "_locales/en/messages.json",
                     "_locales/de/messages.json"):
            have, want = z.read(name), (root / "extension" / name).read_bytes()
            assert have.replace(b"\r\n", b"\n") == want.replace(b"\r\n", b"\n"), name
    updates = json.loads((root / "site" / "firefox-updates.json").read_text(encoding="utf-8"))
    newest = updates["addons"][ours["browser_specific_settings"]["gecko"]["id"]]["updates"][-1]
    from hashlib import sha256

    assert newest["version"] == ours["version"] and newest["update_link"].endswith("/extension/signed/" + be.XPI)
    assert newest["update_hash"] == "sha256:" + sha256((root / "extension" / "signed" / be.XPI).read_bytes()).hexdigest()


def test_firefox_gets_the_signed_copy_from_a_place_that_stays(tmp_path, monkeypatch):
    signed, exe, private = tmp_path / be.XPI, tmp_path / "Mozilla Firefox" / "firefox.exe", tmp_path / "private"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    signed.write_bytes(b"signed")
    started = []
    monkeypatch.setattr(be, "PRIVATE_DIR", private)
    monkeypatch.setattr(be, "signed", lambda: signed)
    monkeypatch.setattr(be.subprocess, "Popen", lambda command: started.append(command))
    monkeypatch.setattr(be, "_firefox", lambda: None)
    assert be.open_in_firefox() is False and not started
    monkeypatch.setattr(be, "_firefox", lambda: exe)
    assert be.open_in_firefox() is True
    assert started == [[str(exe), str(private / be.XPI)]] and (private / be.XPI).read_bytes() == b"signed"
    monkeypatch.setattr(be, "signed", lambda: None)
    with pytest.raises(FileNotFoundError):
        be.open_in_firefox()
