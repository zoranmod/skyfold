"""The pairing page, the worker and the receiver on entirely made-up data."""
import json
import secrets

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from skyfold import favorites_sender, organizer
from skyfold.ui import bookmarks_window, theme
from skyfold.worker import SyncWorker
from skyfold.config import Settings


def wait(window):
    for _ in range(200):
        QApplication.processEvents()
        if not window._reading and not window._writing:
            return
        QTest.qWait(5)
    pytest.fail("Background operation did not finish")


def test_page_keeps_profile_navigation_and_clears_code(monkeypatch):
    app = QApplication.instance() or QApplication([])
    calls = []
    class Fake:
        def snapshot(self):
            return dict(profiles=[dict(id="edge", browser="Edge", label="Demo", scope="Test",
                                       folders={"a": "Test"}, items=[], updated=1, root="a")],
                        history=[], smart=[])

        def favorites(self, op, *params):
            calls.append((op, params))
            return dict(enabled=op == "connect", count=2, profile="Edge · Default")

    window = bookmarks_window.BookmarksWindow(organizer=Fake(), palette=theme.DARK)
    window.show()
    try:
        wait(window)
        window.nav.setCurrentRow(6)
        assert window.profile == "edge"
        window.nav.setCurrentRow(window.nav.count()-1)
        wait(window)
        assert window.pages.currentWidget() == window.favorites_page
        assert window.nav.currentItem().data(Qt.UserRole)[0] == "favorites"
        assert window.pair_code.echoMode() == QLineEdit.Password
        assert not window.pair_start.isEnabled()
        code = secrets.token_urlsafe(32)
        window.pair_code.setText(code)
        window.pc_profile.setText("../Default")
        assert not window.pair_start.isEnabled()
        window.pc_profile.setText("Default")
        window.pair_start.click()
        wait(window)
        assert not window.pair_code.text()
        assert calls == [("status", ()), ("connect", ("Edge", "Default", code))]
        assert window.pair_stop.isVisible() and not window.pair_form.isVisible()
        window.pair_stop.click()
        wait(window)
        assert calls[-1] == ("disconnect", ())
        window.pair_code.setText("Y" * 43)
        QTest.keyClick(window, Qt.Key_Escape)
        assert window.pages.currentWidget() == window.home
        assert window.profile == "edge" and window.nav.currentRow() == 6
        assert not window.pair_code.text()
    finally:
        window.clear()
        app.processEvents()


def test_pairing_warnings_and_compact_navigation(monkeypatch):
    from PySide6.QtCore import QRect
    from tests.test_bookmarks_window import Demo

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(type(app.primaryScreen()), "availableGeometry", lambda _: QRect(0, 0, 1400, 940))
    api = Demo()
    api.favorites = lambda op: dict(enabled=False)
    w = bookmarks_window.BookmarksWindow(organizer=api, palette=theme.DARK)
    try:
        w.resize(1120, 720)
        w.show()
        wait(w)
        assert w.split.sizes()[0]
        w.resize(760, 500)
        app.processEvents()
        assert w._compact and not w.split.sizes()[0]
        w.resize(683, 336)
        w._toggle_nav()
        w.nav.setCurrentRow(w.nav.count() - 1)
        wait(w)
        for _ in range(4):
            app.processEvents()
        assert not w.split.sizes()[0]
        assert not w.pc_browser.visibleRegion().isEmpty()
        assert not w.pair_code.visibleRegion().isEmpty()
        w.pair_help.click()
        assert w.pair_steps.isVisible()
        w.pair_help.click()
        assert w.pair_steps.isHidden()
        code = secrets.token_urlsafe(32)
        w.pair_code.setText(code[:-1])
        assert w.pair_error.isVisible() and not w.pair_start.isEnabled()
        w.pair_code.setText("X" * 43)
        assert not w.pair_start.isEnabled() and w.pair_code.text() not in w.pair_error.text()
        w.pair_code.setText(code)
        w.pc_profile.setText("Profile 0")
        assert w.pc_profile.accessibleDescription() and not w.pair_start.isEnabled()
        w.pc_profile.setText("Profile 2")
        assert w.pair_start.isEnabled() and w.pair_error.isHidden()
        w._back()
        w.resize(1120, 720)
        app.processEvents()
        assert w.split.sizes()[0] and not w._compact
        assert not w.pair_code.text()
    finally:
        w.clear()
        app.processEvents()


def test_profile_choice_is_limited_to_browser_bar(monkeypatch, tmp_path):
    api = object.__new__(organizer.Organizer)
    api.owner = "fake"
    calls = []
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(favorites_sender, "configure", lambda *a: calls.append(a))
    monkeypatch.setattr(favorites_sender, "status", lambda _: {})
    for bad in ("../Default", "Other", "Profile 1/..", "Profile 0"):
        with pytest.raises(ValueError):
            api.favorites("connect", "Edge", bad, "fake")
    api.favorites("connect", "Chrome", "Profile 2", "fake")
    assert calls == [("fake", tmp_path / "Google/Chrome/User Data/Profile 2/Bookmarks", "fake")]


def test_regular_pass_publishes_only_when_enabled(monkeypatch):
    w = SyncWorker(Settings(photos_dir_confirmed=True, bookmarks_enabled=True, drive_enabled=True,
                            apple_id="example@invalid.test"))
    w.api = w.drive = object()
    w._run_photos = lambda *_: True
    w._run_bookmarks = lambda *_: True
    w._refresh_storage = w._kick_drive = lambda **kw: None
    w._refresh_avatar = w._ensure_watchers = w._emit_stats = lambda: None
    calls = []
    monkeypatch.setattr(favorites_sender, "publish", lambda who, stopped: calls.append((who, stopped())))
    w._cycle(False, False)
    w.settings.bookmarks_enabled = False
    w._cycle(False, False)
    w.settings.bookmarks_enabled = True
    w.settings.drive_enabled = False
    w._cycle(False, False)
    assert calls == [("example@invalid.test", False)]


def test_pc_to_mac_with_encrypted_drive_and_fake_safari(tmp_path, monkeypatch):
    from experiments.bookmarks import favorites_companion, mac_receiver
    from skyfold import auth, favorites_wire
    from skyfold.bookmark_store import retire

    monkeypatch.setattr(auth, "signed_out", lambda: False)
    local, drive, mac = (tmp_path / name for name in ("Local", "Drive", "Mac"))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    drive.mkdir()
    mac.mkdir()
    account = "paired@example.invalid"
    Settings(apple_id=account, drive_enabled=True, drive_dir=str(drive), bookmarks_enabled=True).save()
    api = organizer.Organizer(expected_account=account)
    path = local / "Microsoft/Edge/User Data/Default/Bookmarks"
    path.parent.mkdir(parents=True)
    code = secrets.token_urlsafe(32)
    (mac / "key").write_bytes(favorites_wire.pairing_key(code))
    def write(n):
        rows = [dict(type="url", id=str(i + 2), name="Same", url=f"https://example.invalid/{i}")
                for i in range(n)]
        root = dict(type="folder", id="1", children=rows)
        path.write_text(json.dumps(dict(version=1, roots=dict(bookmark_bar=root))), encoding="utf-8")
    write(2)
    safari = [dict(title="Same", url=f"https://example.invalid/{i}") for i in range(2)]
    monkeypatch.setattr(mac_receiver, "read_favorites", lambda: safari.copy())
    def drag(change, previous):
        assert previous == safari and change.position == 3
        safari.append(dict(title=change.title, url=change.address))
        return True
    monkeypatch.setattr(mac_receiver, "_offer_drag", drag)
    assert api.favorites("connect", "Edge", "Default", code)["count"] == 2
    assert favorites_companion.sync_once(mac, drive, mac_receiver, assist=True) == "matched"
    write(3)
    favorites_sender.publish(account, lambda: False)
    assert favorites_companion.sync_once(mac, drive, mac_receiver, assist=True) == "applied"
    assert favorites_companion.sync_once(mac, drive, mac_receiver, assist=True) == "matched"
    assert len(safari) == 3
    retire()
    write(4)
    favorites_sender.publish(account, lambda: False)
    assert favorites_companion.sync_once(mac, drive, mac_receiver, assist=True) == "matched"
    assert len(safari) == 3
