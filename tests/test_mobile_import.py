"""No real browser data or network. The Drive folder, browser and Safari cache are fixtures."""
import json
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from skyfold import bookmark_store, bookmarks, mobile_import, organizer
from skyfold.ui import bookmarks_window, theme
from PySide6.QtCore import QEventLoop
from PySide6.QtTest import QTest
from time import monotonic
from tests.test_favorites_sender import pc, write  # noqa: F401


def wait(window):
    # Real DPAPI and SQLite work needs the GIL between event-loop iterations.
    end = monotonic() + 15
    while window._reading or window._writing:
        assert monotonic() < end
        QApplication.processEvents(QEventLoop.AllEvents, 20)
        QTest.qWait(10)


@pytest.fixture
def trial(pc, monkeypatch):
    api = organizer.Organizer(expected_account=pc.account)
    clock = SimpleNamespace(now=1_800_000_000)
    monkeypatch.setattr(mobile_import, "time", SimpleNamespace(time=lambda: clock.now))
    def read(*links):
        from datetime import datetime, timezone
        from skyfold import native_host
        cache = native_host.cache_file()
        nodes = [bookmarks.Item(str(i), False, title, url) for i, (title, url) in enumerate(links)]
        bookmarks.save_cache(nodes, apple_id=pc.account)
        data = json.loads(cache.read_text("utf8"))
        data["updated"] = datetime.fromtimestamp(clock.now, timezone.utc).isoformat()
        cache.write_text(json.dumps(data), encoding="utf8")

    read(("Already saved", "https://one.example.invalid"))
    return SimpleNamespace(api=api, run=api.mobile_import, clock=clock, read=read)


def choice(preview):
    return dict(drive=preview["drive"], profile=preview["profile"], item=preview["items"][0])


@pytest.mark.parametrize("browser", ["Edge", "Chrome"])
def test_mobile_round_trip(pc, trial, browser):
    path = mobile_import._source(browser, "Profile 2")
    write(path, 'Quote <Title> & "text"')
    before = path.read_bytes()
    args = browser, "Profile 2"
    preview = trial.run("preview", *args)
    assert len(preview["items"]) == 1 and not list(pc.drive.iterdir())
    selected = choice(preview)
    sent = trial.run("send", *args, selected)
    file = pc.drive / sent["file"]
    assert sent["present"] and sent["observed"] == "waiting"
    page = file.read_text("utf8")
    assert page.count("<A HREF=") == 1 and "two.example.invalid" in page and "one.example.invalid" not in page
    assert "Quote &lt;Title&gt; &amp; &quot;text&quot;" in page
    assert trial.run("send", *args, selected) == sent and list(pc.drive.iterdir()) == [file]
    assert organizer.Organizer().mobile_import("status") == sent
    assert path.read_bytes() == before
    trial.clock.now += 2
    title, url = sent["title"], sent["url"]
    trial.read(("Other title", url))
    assert trial.run("status")["observed"] == "different"
    trial.read((title, url), (title, url))
    assert trial.run("status")["observed"] == "duplicate"
    with pytest.raises(ValueError):
        trial.run("finish", choice=sent["file"])
    file.unlink()
    with pytest.raises(ValueError):
        trial.run("finish", choice=sent["file"])
    trial.read((title, url))
    assert trial.run("status")["observed"] == "match"
    with pytest.raises(ValueError):
        trial.run("finish", choice="other.html")
    assert trial.run("finish", choice=sent["file"])["state"] == "finished"
    assert trial.run("status")["state"] == "off"


@pytest.mark.parametrize("reason", ["stale", "changed", "account", "safari", "scope", "disabled", "paired"])
def test_mobile_no_write_from_stale_review(pc, trial, reason):
    args = "Edge", "Profile 2"
    selected = choice(trial.run("preview", *args))
    if reason == "stale":
        trial.clock.now += 901
    elif reason == "changed":
        write(pc.profile, "Changed")
    elif reason == "safari":
        trial.read(("New in Safari", selected["item"]["url"]))
    elif reason == "paired":
        pc.connect()
    else:
        if reason == "account":
            pc.settings.apple_id = "another@example.invalid"
        if reason == "scope":
            pc.settings.drive_folders = []
        if reason == "disabled":
            pc.settings.bookmarks_enabled = False
        pc.settings.save()
    if reason == "stale":
        assert trial.run("send", *args, selected)["state"] == "stale"
    else:
        with pytest.raises((ValueError, PermissionError)):
            trial.run("send", *args, selected)
    assert not list(pc.drive.glob("*.html"))


def test_skip_duplicates_and_refuse_unsafe_profile(pc, trial):
    data = json.loads(pc.profile.read_bytes())
    rows = data["roots"]["bookmark_bar"]["children"]
    rows.append(dict(rows[1]["children"][0], id="second"))
    pc.profile.write_text(json.dumps(data), encoding="utf8")
    assert trial.run("preview", "Edge", "Profile 2")["items"] == []
    with pytest.raises(ValueError):
        trial.run("preview", "Chrome", "../Default")


def test_recovery_never_replaces_or_repeats(pc, trial, monkeypatch):
    monkeypatch.setattr(mobile_import.secrets, "token_hex", lambda n: "a" * (2 * n))
    path = pc.drive / "Skyfold-aaaaaaaaaaaa.html"
    path.write_bytes(b"mine")
    selected = choice(trial.run("preview", "Edge", "Profile 2"))
    with pytest.raises(FileExistsError):
        trial.run("send", "Edge", "Profile 2", selected)
    assert path.read_bytes() == b"mine"
    assert trial.run("status")["observed"] == "foreign"
    with pytest.raises(ValueError):
        trial.api.favorites("connect", "Edge", "Profile 2", pc.code)
    bookmark_store.retire()
    assert path.read_bytes() == b"mine"
    with pytest.raises(PermissionError):
        trial.run("status")


def test_mobile_review_and_confirmation_ui(pc, trial):
    app = QApplication.instance() or QApplication([])
    window = bookmarks_window.BookmarksWindow(organizer=trial.api, palette=theme.DARK)
    window.show()
    try:
        wait(window)
        window.nav.setCurrentRow(window.nav.count()-2)
        wait(window)
        assert window.pages.currentWidget() == window.mobile_page
        window.mobile_profile.setText("Profile 2")
        window.mobile_go.click()
        wait(window)
        assert not window.mobile_go.isEnabled() and window.mobile_list.count() == 1
        assert window.mobile_warning.isVisible() and not window.mobile_scroll.isAncestorOf(window.mobile_warning)
        window.mobile_list.setCurrentRow(0)
        assert "two.example.invalid" in window.mobile_address.text() and window.mobile_go.isEnabled()
        window.mobile_search.setText("missing")
        assert not window.mobile_go.isEnabled()
        window.mobile_search.clear()
        window.mobile_list.setCurrentRow(0)
        window.mobile_go.click()
        wait(window)
        state = window._transfer
        assert state["state"] == "pending" and window.mobile_devices[0].isHidden()
        trial.clock.now += 2
        trial.read((state["title"], state["url"]))
        window.mobile_go.click()
        wait(window)
        assert "Do not import" in window.mobile_note.text()
        assert window.mobile_devices[0].isHidden()
        (pc.drive / state["file"]).unlink()
        window.mobile_go.click()
        wait(window)
        first, second = window.mobile_devices
        first.click()
        assert window.mobile_go.text() != "Finish"
        second.click()
        assert window.mobile_go.text() == "Finish"
        window.mobile_go.click()
        wait(window)
        assert window._transfer["state"] == "finished"
        window.mobile_back.click()
        assert window.pages.currentWidget() == window.home and not window._transfer
        assert not window.mobile_detail.text() and window.mobile_list.count() == 0
    finally:
        window.clear()
        app.processEvents()


@pytest.mark.parametrize("mode", ["light", "dark", "oled", "stealth", "oled_stealth"])
def test_selected_item_is_tinted_not_opaque(mode):
    color = theme.selection_tint(theme.palette(mode))
    assert 0 < color.alpha() < 100
    if "stealth" in mode:
        assert max(color.getRgb()[:3]) - min(color.getRgb()[:3]) <= 5
