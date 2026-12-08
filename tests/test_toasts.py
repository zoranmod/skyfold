"""Skyfold's own notifications, the Sky family's note: one at a time, timing, hover, swiping, Windows' quiet times, the setting, and
the Windows fallback. Made-up text only."""

from __future__ import annotations

import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import QApplication

from skyfold import config
from skyfold.config import Settings
from skyfold.ui import theme, toast
from skyfold.ui.toast import ToastCard, Toasts


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def still(monkeypatch):
    """No motion (as with Windows' animation effects off): positions and closing happen at once."""
    monkeypatch.setattr(toast, "animations_on", lambda: False)


def pump(cond, timeout=3.0) -> bool:
    app = QApplication.instance()
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def flush(qapp) -> None:
    qapp.processEvents()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


def enter(card: ToastCard) -> None:
    p = QPointF(40, 40)
    QApplication.sendEvent(card, QEnterEvent(p, p, card.mapToGlobal(p)))


def leave(card: ToastCard) -> None:
    QApplication.sendEvent(card, QEvent(QEvent.Leave))


def loud() -> None:
    return None


# the note ----------------------------------------------------------------------------------------
def test_note_never_takes_the_focus_and_tells_screen_readers(qapp):
    card = ToastCard("Photos synced", "Downloaded: 3", theme.DARK, "photo", None, [("Open", lambda: None)])
    try:
        assert card.windowFlags() & Qt.WindowDoesNotAcceptFocus
        assert card.windowFlags() & Qt.WindowStaysOnTopHint
        assert card.windowFlags() & Qt.Tool
        assert card.testAttribute(Qt.WA_ShowWithoutActivating)
        assert card.focusPolicy() == Qt.NoFocus
        assert card.accessibleName() == "Photos synced"
        assert card.accessibleDescription() == "Downloaded: 3"
    finally:
        card.close()


def test_the_note_is_skyshots_size(qapp):
    """52 high, radius 14, a 30 px tile; as wide as its text; one line of detail, at most one button."""
    plain = ToastCard("Copied", "", theme.DARK)
    longer = ToastCard("Copied the text", "A longer second line of detail", theme.DARK)
    button = ToastCard("Copied the text", "A longer second line of detail", theme.DARK, actions=[("Open", lambda: None)])
    two = ToastCard("x", "y", theme.DARK, actions=[("A", lambda: None), ("B", lambda: None)])
    try:
        assert (toast.H, toast.RADIUS, toast.TILE, toast.TILE_RADIUS) == (52, 14, 30, 8)
        assert plain.height() == toast.H + 2 * toast.M and plain.note_rect().height() == 52
        assert plain.width() < longer.width() < button.width()
        assert len(two.actions) == 1
        b = button.button_rect()
        r = button.note_rect()
        assert r.left() + button.text_x() < b.left() and b.right() <= r.right() - 8 and b.height() == 30
        assert r.top() <= b.top() and b.bottom() <= r.bottom()
    finally:
        for c in (plain, longer, button, two):
            c.close()


def test_a_long_path_keeps_its_file_name(qapp):
    font = toast._fonts()[1]
    path = "C:\\Users\\someone\\iCloud Drive\\" + "Very long folder name\\" * 12 + "Report 2026.docx"
    cut = toast.fit(path, font, 360)
    assert cut.startswith("…") and cut.endswith("Report 2026.docx")
    words = toast.fit("Downloaded: 2, Deleted on PC: 1, " * 10, font, 200)
    assert words.endswith("…") and words.startswith("Downloaded")
    note = ToastCard("iCloud Drive synced", path, theme.DARK)
    try:
        assert note.width() <= toast.MAX_DETAIL + 200 + 2 * toast.M
    finally:
        note.close()


@pytest.mark.parametrize("pal", [theme.LIGHT, theme.DARK, theme.OLED, theme.STEALTH], ids=["light", "dark", "oled", "stealth"])
def test_note_paints_in_every_theme(qapp, pal):
    card = ToastCard("iCloud Drive synced", "Uploaded: 2", pal, "folder", None, [("Show in folder", lambda: None)])
    try:
        card.setAttribute(Qt.WA_DontShowOnScreen)
        card.show()
        img = card.grab().toImage()
        assert img.pixelColor(0, 0).alpha() == 0  # the room around the note: only its soft shadow
        assert img.pixelColor(toast.M + 1, toast.M + 1).alpha() < 255  # the round corner
        r = card.note_rect()
        assert img.pixelColor(int(r.center().x()), int(r.bottom() - 4)).alpha() == 255
    finally:
        card.close()


def test_check_for_done_i_for_information(qapp):
    assert toast._mark("photo", None) == "check" and toast._mark("folder", None) == "check"
    assert toast._mark("download", None) == "info" and toast._mark("error", "err") == "info"
    assert toast._mark("trash", "warn") == "info"
    assert toast._tile_colour(theme.DARK, "folder", None).name() == theme.DARK["ok"]
    assert toast._tile_colour(theme.DARK, "error", "err").name() == theme.DARK["err"]


def test_new_photos_take_the_tiles_place(qapp):
    from PySide6.QtGui import QColor, QImage

    card = ToastCard("Photos synced", "Downloaded: 2", theme.DARK, "photo", images=["a.jpg", "b.jpg", "c.jpg"])
    plain = ToastCard("Photos synced", "Downloaded: 2", theme.DARK, "photo")
    try:
        assert card._wanted == ["a.jpg", "b.jpg"]  # two small pictures
        assert card.text_x() > plain.text_x()
        img = QImage(60, 60, QImage.Format_ARGB32)
        img.fill(QColor("#3366cc"))
        before = card.height()
        card._shot_ready("a.jpg", img)
        card._shot_ready("x.jpg", img)  # (not one of its own)
        assert len(card._shots) == 1 and card.height() == before  # the note never grows
    finally:
        card.close()
        plain.close()


def test_theme_change_restyles_the_open_note(qapp, still):
    toasts = Toasts(theme.LIGHT, quiet=loud)
    card = toasts.show("Photos synced", "Downloaded: 1", icon="photo")
    try:
        toasts.apply_palette(theme.DARK)
        assert card.c is theme.DARK
    finally:
        toasts.close_all()
        flush(qapp)


# one at a time, bottom centre ---------------------------------------------------------------------
def test_one_note_at_a_time_bottom_right(qapp, still):
    toasts = Toasts(theme.DARK, quiet=loud)
    try:
        first = toasts.show("One", "Text")
        second = toasts.show("Two", "Text")
        assert pump(lambda: second.isVisible())  # (a moment later: the screen is drawn without the first)
        assert toasts.visible() == [second] and first not in toasts.cards  # a new note replaces the old one
        avail = QApplication.primaryScreen().availableGeometry()
        r = second.note_rect().translated(second.x(), second.y())
        assert round(r.bottom()) == avail.bottom() + 1 - toast.EDGE  # 18 above the taskbar's edge
        assert round(r.right()) == avail.right() + 1 - toast.EDGE  # and from the right edge
    finally:
        toasts.close_all()
        flush(qapp)


def test_the_same_kind_is_counted_into_the_note_showing(qapp, still):
    toasts = Toasts(theme.DARK, quiet=loud)
    try:
        first = toasts.show("Photos synced", "Downloaded: 1")
        again = toasts.show("Photos synced", "Downloaded: 3")
        assert again is first and toasts.visible() == [first] and first.text == "Downloaded: 3"
        avail = QApplication.primaryScreen().availableGeometry()
        assert first.x() + first.width() - toast.M == avail.right() + 1 - toast.EDGE  # still in the corner
    finally:
        toasts.close_all()
        flush(qapp)


# timing, the pointer, swiping ----------------------------------------------------------------------
def test_time_follows_the_text():
    assert toast.hold_ms("") == 2400
    assert toast.hold_ms("x" * 20) == 2400 + 20 * 35
    assert toast.hold_ms("x" * 500) == 2400 + 120 * 35  # at most 120 characters count
    assert toast.hold_ms("x", button=True) == 7000  # time to reach the button


def test_note_goes_after_its_time(qapp, still, monkeypatch):
    monkeypatch.setattr(toast, "hold_ms", lambda detail, button=False: 80)
    toasts = Toasts(theme.DARK, quiet=loud)
    try:
        card = toasts.show("Photos synced", "Downloaded: 2")
        assert card in toasts.visible() and 0 <= card.remaining() <= 80
        assert pump(lambda: card not in toasts.visible(), 2.0)
    finally:
        toasts.close_all()
        flush(qapp)


def test_note_stays_while_the_mouse_is_on_it(qapp, still, monkeypatch):
    monkeypatch.setattr(toast, "LINGER_MS", 100)
    monkeypatch.setattr(toast, "hold_ms", lambda detail, button=False: 120)
    toasts = Toasts(theme.DARK, quiet=loud)
    try:
        card = toasts.show("Photos synced", "Downloaded: 2")
        enter(card)
        assert card.hovered and card.remaining() == -1
        assert not pump(lambda: card not in toasts.visible(), 0.5)  # well past its time: still there
        leave(card)
        assert not card.hovered and 0 <= card.remaining() <= 120  # (the rest of its time, at least the linger)
        assert pump(lambda: card not in toasts.visible(), 2.0)
    finally:
        toasts.close_all()
        flush(qapp)


def _mouse(card, kind, x, y):
    from PySide6.QtGui import QMouseEvent

    local = QPointF(x, y)
    ev = QMouseEvent(kind, local, card.mapToGlobal(local), Qt.LeftButton,
                     Qt.LeftButton if kind != QEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier)
    QApplication.sendEvent(card, ev)


def test_click_and_button_act_and_close_the_note(qapp, still):
    toasts = Toasts(theme.DARK, quiet=loud)
    seen = []
    try:
        # two actions: the click does the first (the obvious thing), the button the second
        card = toasts.show("Photos synced", "x", actions=[("Open", lambda: seen.append("open")),
                                                          ("Show in folder", lambda: seen.append("folder"))],
                           on_click=lambda: seen.append("click"))
        assert [label for label, _fn in card.actions] == ["Show in folder"]
        b = card.button_rect().center()
        _mouse(card, QEvent.MouseButtonPress, b.x(), b.y())
        _mouse(card, QEvent.MouseButtonRelease, b.x(), b.y())
        assert card not in toasts.visible() and pump(lambda: seen == ["folder"])  # (the note goes first)
        card = toasts.show("Photos synced", "x", actions=[("Open", lambda: seen.append("open")),
                                                          ("Show in folder", lambda: seen.append("folder"))])
        middle = card.note_rect().center()
        _mouse(card, QEvent.MouseButtonPress, card.note_rect().left() + 20, middle.y())
        _mouse(card, QEvent.MouseButtonRelease, card.note_rect().left() + 20, middle.y())
        assert card not in toasts.visible() and pump(lambda: seen == ["folder", "open"])
        # one action ("Sign in"): the button and the click both do it
        card = toasts.show("Sign-in required", "x", actions=[("Sign in", lambda: seen.append("sign in"))])
        card.clicked.emit()
        assert pump(lambda: seen[-1] == "sign in")
        # no action: the click does what the caller asked
        card = toasts.show("Update available", "x", on_click=lambda: seen.append("click"))
        card.clicked.emit()
        assert card not in toasts.visible() and pump(lambda: seen[-1] == "click")
    finally:
        toasts.close_all()
        flush(qapp)


def test_swipe_right_dismisses(qapp, still):
    toasts = Toasts(theme.DARK, quiet=loud)
    seen = []
    try:
        card = toasts.show("Copied", "x", on_click=lambda: seen.append("click"))
        y = card.note_rect().center().y()
        x = card.note_rect().left() + 20
        _mouse(card, QEvent.MouseButtonPress, x, y)
        _mouse(card, QEvent.MouseMove, x + 20, y)  # not far enough: back in place, no click either
        _mouse(card, QEvent.MouseButtonRelease, x + 20, y)
        assert card in toasts.visible() and card._dragged == 0 and not seen
        _mouse(card, QEvent.MouseButtonPress, x, y)
        _mouse(card, QEvent.MouseMove, x - 30, y)  # (to the left: nothing)
        assert card._dragged == 0
        _mouse(card, QEvent.MouseMove, x + toast.SWIPE + 5, y)
        _mouse(card, QEvent.MouseButtonRelease, x + toast.SWIPE + 5, y)
        assert card not in toasts.visible() and not seen
    finally:
        toasts.close_all()
        flush(qapp)


def test_a_failing_action_never_takes_the_app_down(qapp, still):
    toasts = Toasts(theme.DARK, quiet=loud)
    try:
        card = toasts.show("x", "y", actions=[("Open", lambda: 1 / 0)])
        card.actions[0][1]()
        assert card not in toasts.visible()
    finally:
        toasts.close_all()
        flush(qapp)


def test_notes_fade_in_and_out_when_windows_animates(qapp, monkeypatch):
    monkeypatch.setattr(toast, "animations_on", lambda: True)
    toasts = Toasts(theme.DARK, quiet=loud)
    try:
        first = toasts.show("One", "Text")
        assert first.windowOpacity() < 1.0  # starts faded, in its place
        place = first.pos()
        assert pump(lambda: first.windowOpacity() > 0.99) and first.pos() == place
        second = toasts.show("Two", "Text")
        assert first.leaving and first not in toasts.cards  # gone at once: never in the new note's glass
        assert not first.isVisible()
        assert pump(lambda: second.windowOpacity() > 0.99)
    finally:
        toasts.close_all()
        flush(qapp)


# Windows' quiet times ----------------------------------------------------------------------------
@pytest.mark.parametrize("state", [toast.QUNS_BUSY, toast.QUNS_RUNNING_D3D_FULL_SCREEN,
                                   toast.QUNS_PRESENTATION_MODE, toast.QUNS_QUIET_TIME, toast.QUNS_NOT_PRESENT])
def test_no_card_while_windows_asks_for_quiet(qapp, still, monkeypatch, state):
    monkeypatch.setattr(toast, "notification_state", lambda: state)
    monkeypatch.setattr(toast, "do_not_disturb", lambda: False)
    monkeypatch.setattr(toast, "fullscreen_app", lambda: False)
    toasts = Toasts(theme.DARK)
    assert toasts.show("Photos synced", "x") is None
    assert toasts.cards == []


def test_no_card_during_do_not_disturb_or_a_full_screen_program(qapp, still, monkeypatch):
    monkeypatch.setattr(toast, "notification_state", lambda: toast.QUNS_ACCEPTS_NOTIFICATIONS)
    monkeypatch.setattr(toast, "do_not_disturb", lambda: True)
    monkeypatch.setattr(toast, "fullscreen_app", lambda: False)
    assert Toasts(theme.DARK).show("x", "y") is None
    monkeypatch.setattr(toast, "do_not_disturb", lambda: False)
    monkeypatch.setattr(toast, "fullscreen_app", lambda: True)
    assert Toasts(theme.DARK).show("x", "y") is None


def test_card_shows_when_windows_accepts_notifications(qapp, still, monkeypatch):
    monkeypatch.setattr(toast, "notification_state", lambda: toast.QUNS_ACCEPTS_NOTIFICATIONS)
    monkeypatch.setattr(toast, "do_not_disturb", lambda: False)
    monkeypatch.setattr(toast, "fullscreen_app", lambda: False)
    toasts = Toasts(theme.DARK)
    try:
        assert toasts.show("x", "y") is not None
    finally:
        toasts.close_all()
        flush(qapp)


def test_windows_queries_never_raise():
    # real calls on this PC: each answers or says "don't know", never fails
    assert toast.notification_state() is None or isinstance(toast.notification_state(), int)
    assert isinstance(toast.do_not_disturb(), bool)
    assert isinstance(toast.fullscreen_app(), bool)


# the setting -------------------------------------------------------------------------------------
def _load(tmp_path, monkeypatch, raw: dict) -> Settings:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    (tmp_path / "settings.json").write_text(json.dumps(raw), encoding="utf-8")
    return Settings.load()


def test_old_settings_keep_loading(tmp_path, monkeypatch):
    s = _load(tmp_path, monkeypatch, {"notifications": False})
    assert s.notifications is False and s.notification_style == "skyfold"  # off stays off
    s = _load(tmp_path, monkeypatch, {"notifications": True})
    assert s.notifications is True and s.notification_style == "skyfold"  # the new default
    s = _load(tmp_path, monkeypatch, {"notification_style": "windows"})
    assert s.notification_style == "windows"
    s = _load(tmp_path, monkeypatch, {"notification_style": "balloon"})  # hand-edited nonsense
    assert s.notification_style == "skyfold"


@pytest.mark.parametrize("settings, shown", [
    (Settings(), "skyfold"),
    (Settings(notification_style="windows"), "windows"),
    (Settings(notifications=False), "off"),
    (Settings(notifications=False, notification_style="windows"), "off"),
])
def test_settings_shows_the_choice(qapp, settings, shown):
    from skyfold.ui.dialogs import SettingsDialog

    dlg = SettingsDialog(settings, theme.LIGHT)
    try:
        assert dlg.notif.currentData() == shown
        assert [dlg.notif.itemData(i) for i in range(dlg.notif.count())] == ["skyfold", "windows", "off"]
    finally:
        dlg.close()


@pytest.mark.parametrize("choice, notifications, style", [
    ("skyfold", True, "skyfold"), ("windows", True, "windows"), ("off", False, "windows")])
def test_settings_saves_the_choice(qapp, tmp_path, choice, notifications, style):
    from skyfold.ui.dialogs import SettingsDialog

    photos = tmp_path / "Photos"
    photos.mkdir()
    dlg = SettingsDialog(Settings(photos_dir=str(photos), photos_dir_confirmed=True, notification_style="windows"),
                         theme.LIGHT)
    try:
        dlg.notif.setCurrentIndex(dlg.notif.findData(choice))
        dlg._save()
        s = dlg.result_settings()
        assert (s.notifications, s.notification_style) == (notifications, style)  # off keeps the style
    finally:
        dlg.close()


# the app: own cards or Windows' ------------------------------------------------------------------
@pytest.fixture
def controller(qapp, tmp_path, monkeypatch):
    from skyfold import app as app_mod

    made: dict = {}

    def load(cls):
        return made.setdefault("s", Settings(apple_id="t@example.com", photos_dir=str(tmp_path / "S"),
                                             photos_dir_confirmed=True))

    monkeypatch.setattr(app_mod.Settings, "load", classmethod(load))
    monkeypatch.setattr(app_mod.SyncWorker, "start", lambda self: None)
    ctl = app_mod.Controller(qapp)
    calls: dict[str, list] = {"windows": [], "own": []}
    monkeypatch.setattr(ctl.tray, "showMessage", lambda *a: calls["windows"].append(a))
    monkeypatch.setattr(ctl.toasts, "show", lambda *a, **k: calls["own"].append((a, k)))
    try:
        yield ctl, calls
    finally:
        ctl.toasts.close_all()
        ctl.thread.quit()
        ctl.thread.wait(2000)
        ctl.tray.hide()
        ctl.flyout.close()
        for obj in (ctl.flyout, ctl.tray, ctl.worker):
            obj.deleteLater()
        qapp.processEvents()


def test_own_cards_by_default(controller):
    from skyfold.i18n import t

    ctl, calls = controller
    ctl._notify(t("Photos synced"), "Downloaded: 2")
    assert not calls["windows"]
    (args, kw), = calls["own"]
    assert args == (t("Photos synced"), "Downloaded: 2")
    assert kw["icon"] == "photo" and [a[0] for a in kw["actions"]] == [t("Open"), t("Show in folder")]
    assert kw["on_click"] == ctl._on_message_clicked


def test_windows_style_still_uses_windows_balloons(controller):
    from skyfold.i18n import t

    ctl, calls = controller
    ctl.settings.notification_style = "windows"
    ctl._notify(t("iCloud Drive synced"), "Uploaded: 1")
    assert not calls["own"]
    (title, text, _icon, ms), = calls["windows"]
    assert (title, text, ms) == (t("iCloud Drive synced"), "Uploaded: 1", 6000)
    assert ctl._last_msg is None


def test_off_shows_only_what_needs_the_user(controller):
    from skyfold.i18n import t

    ctl, calls = controller
    ctl.settings.notifications = False
    ctl._notify(t("Photos synced"), "Downloaded: 2")
    assert not calls["own"] and not calls["windows"]
    ctl._notify(t("Confirmation needed"), "3 items")
    (args, kw), = calls["own"]
    assert kw["tone"] == "warn" and kw["actions"][0][1] == ctl.open_pending


def test_update_notice_in_both_styles(controller, monkeypatch):
    from types import SimpleNamespace

    from skyfold import updater
    from skyfold.ui import dialogs

    ctl, calls = controller
    rel = SimpleNamespace(version="99.0.0")
    monkeypatch.setattr(updater, "is_newer", lambda v: True)
    monkeypatch.setattr(ctl.settings, "save", lambda: None)
    monkeypatch.setattr(dialogs, "run_async", lambda fn, done, fail: done(rel))
    ctl.check_updates(False)
    (args, kw), = calls["own"]
    assert kw["on_click"] == ctl.open_update and kw["actions"][0][1] == ctl.open_update
    ctl.settings.update_told = ""
    ctl.settings.notification_style = "windows"
    ctl.check_updates(False)
    assert len(calls["windows"]) == 1 and ctl._last_msg == "update"


# the notifications list (the panel's bell) -------------------------------------------------------
def test_notice_log_keeps_the_newest_thirty_and_counts_new_ones():
    from skyfold.ui.notices import LIMIT, Notice, NoticeLog

    log = NoticeLog()
    seen = []
    log.on_change(lambda: seen.append(log.unseen))
    for i in range(LIMIT + 5):
        log.add(Notice(f"Note {i}", "x"))
    assert len(log.items) == LIMIT and log.items[0].title == f"Note {LIMIT + 4}"  # newest first
    assert log.unseen == LIMIT and seen
    log.mark_seen()
    assert log.unseen == 0
    log.add(Notice("One more", "x"))
    assert log.unseen == 1
    log.clear()
    assert log.items == [] and log.unseen == 0


def _panel(qapp, actions=None):
    from skyfold.ui.flyout import Flyout
    from skyfold.ui.notices import Notice, NoticeLog

    ran = []
    table = actions or {"folder_photos": ("Show in folder", lambda: ran.append("folder"), True),
                        "review": ("Review", lambda: ran.append("review"), False)}
    log = NoticeLog()
    f = Flyout(theme.DARK)
    f.setAttribute(Qt.WA_DontShowOnScreen)
    f.attach_notices(log, table.get)
    log.add(Notice("Confirmation needed", "7 items", "trash", "warn", ("review",)))
    log.add(Notice("Photos synced", "Downloaded: 2", "photo", None, ("folder_photos", "gone")))
    return f, log, ran


def test_bell_badge_counts_until_the_list_is_opened(qapp):
    f, log, _ran = _panel(qapp)
    try:
        assert f.bell.isVisibleTo(f) and f.bell.badge_text() == "2"
        assert "2" in f.bell.accessibleName()
        f.show_at(None)
        qapp.processEvents()
        size = f.size()
        f.show_notices()
        qapp.processEvents()
        assert f.notices_page.isVisible() and not f._scroll.isVisible() and not f._bottom.isVisible()
        assert f.size() == size  # the panel keeps its size
        assert log.unseen == 0 and f.bell.badge_text() == ""
        for i in range(12):
            log.add(toast_notice(i))
        assert f.bell.badge_text() == "9+"
    finally:
        f.close()


def toast_notice(i):
    from skyfold.ui.notices import Notice

    return Notice(f"N{i}", "x")


def test_list_shows_newest_first_with_the_buttons_that_still_apply(qapp):
    f, log, ran = _panel(qapp)
    try:
        f.show_at(None)
        f.show_notices()
        qapp.processEvents()
        rows = f.notices_page.rows()
        assert [r.notice.title for r in rows] == ["Photos synced", "Confirmation needed"]
        assert [b.text() for b in rows[0].buttons] == ["Show in folder"]  # an unknown key is left out
        assert rows[1].buttons == []  # the deletions were reviewed meanwhile: no Review button
        assert rows[0].tile.color.name() == theme.SERVICE_COLORS["dark"]["photo"]
        rows[0].buttons[0].click()
        assert ran == ["folder"]
        assert not f.notices_page.isVisible() and f._scroll.isVisible()  # back to the panel
    finally:
        f.close()


def test_clear_all_back_and_escape(qapp):
    from PySide6.QtGui import QKeyEvent

    f, log, _ran = _panel(qapp)
    try:
        f.show_at(None)
        f.show_notices()
        qapp.processEvents()
        f.notices_page.clear_button.click()
        qapp.processEvents()
        assert log.items == [] and f.notices_page.rows() == []
        assert f.notices_page.empty.isVisible() and not f.notices_page.clear_button.isEnabled()
        f.notices_page.back_button.click()
        assert not f.notices_page.isVisible() and f._bottom.isVisible()
        f.show_notices()
        QApplication.sendEvent(f, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        assert not f.notices_page.isVisible() and f.isVisible()  # Escape goes back first
        f.show_notices()
        f.hide()
        assert not f.notices_page.isVisible() and f._scroll.isVisibleTo(f)  # opens on the panel again
    finally:
        f.close()


def test_list_text_is_never_read_as_markup(qapp):
    from skyfold.ui.notices import Notice, NoticeRow

    row = NoticeRow(Notice("<b>x</b>", "<img src=x> a.jpg"), theme.LIGHT, lambda key: None)
    assert row.title.textFormat() == Qt.PlainText and row.text.textFormat() == Qt.PlainText
    assert "a.jpg" in row.accessibleName()


def test_every_shown_notification_lands_in_the_list(controller):
    from skyfold.i18n import t

    ctl, calls = controller
    ctl._notify(t("Photos synced"), "Downloaded: 2")  # Skyfold's own card
    ctl.settings.notification_style = "windows"
    ctl._notify(t("iCloud Drive synced"), "Uploaded: 1")  # Windows' balloon
    titles = [n.title for n in ctl.notices.items]
    assert titles == [t("iCloud Drive synced"), t("Photos synced")]
    assert ctl.notices.items[1].actions == ("open_photos", "folder_photos")
    assert ctl.flyout.bell.badge_text() == "2"


def test_off_collects_only_what_is_still_shown(controller):
    from skyfold.i18n import t

    ctl, _calls = controller
    ctl.settings.notifications = False
    ctl._notify(t("Photos synced"), "Downloaded: 2")
    assert ctl.notices.items == []
    ctl._notify(t("Sign-in required"), "Expired")  # shown even when Off, so kept too
    assert [n.title for n in ctl.notices.items] == [t("Sign-in required")]


def test_a_card_held_back_by_do_not_disturb_is_still_in_the_list(controller, monkeypatch):
    from skyfold.i18n import t

    ctl, _calls = controller
    monkeypatch.setattr(ctl.toasts, "show", Toasts.show.__get__(ctl.toasts))  # the real cards again
    ctl.toasts._quiet = lambda: "Do Not Disturb"
    ctl._notify(t("Photos synced"), "Downloaded: 2")
    assert ctl.toasts.cards == []  # no card…
    assert [n.title for n in ctl.notices.items] == [t("Photos synced")]  # …but nothing is missed


def test_list_buttons_apply_only_while_they_make_sense(controller):
    from types import SimpleNamespace

    ctl, _calls = controller
    applies = lambda key: ctl._notice_action(key)[2]  # noqa: E731
    assert applies("open_photos") and applies("folder_photos")
    assert not applies("review") and not applies("sign_in") and not applies("update")
    assert not applies("folder_drive")
    assert ctl._notice_action("nonsense") is None
    ctl._pending = object()
    ctl.state = "auth"
    ctl._release = SimpleNamespace(version="99.0.0")
    ctl.settings.drive_enabled = True
    assert applies("review") and applies("sign_in") and applies("update") and applies("folder_drive")


def test_photo_card_shows_this_syncs_photos_and_their_folder(controller, tmp_path, monkeypatch):
    """A card about downloaded photos shows those photos, and Show in folder selects the newest one in
    its own folder; a card about deletions shows no photo and has no Show in folder (the file is gone)."""
    from skyfold.i18n import t
    from skyfold.ui import flyout

    ctl, calls = controller
    folder = tmp_path / "S" / "2026" / "11"
    folder.mkdir(parents=True)
    photo = folder / "IMG_0001.JPG"
    photo.write_bytes(b"made-up")
    ctl.flyout.add_activity("2026-11-28T09:00:00+00:00", "trash", "IMG_0002.JPG", str(folder / "IMG_0002.JPG"))
    ctl.flyout.add_activity("2026-11-28T09:01:00+00:00", "download", "Downloaded 1 new file", str(photo))
    revealed, opened = [], []
    monkeypatch.setattr(flyout, "reveal", lambda target: revealed.append(target))
    monkeypatch.setattr(ctl, "open_folder", lambda which="photos": opened.append(which))

    ctl._notify(t("Photos synced"), t("Downloaded: {n}", n=1))
    (_args, kw), = calls["own"]
    assert kw["images"] == [str(photo)]
    dict(kw["actions"])[t("Show in folder")]()
    assert revealed == [str(photo)] and not opened

    calls["own"].clear()
    ctl._notify(t("Photos synced"), t("Deleted on PC: {n}", n=1))
    (_args, kw), = calls["own"]
    assert kw["images"] == []
    assert [label for label, _fn in kw["actions"]] == [t("Open")]
    assert not revealed[1:] and not opened


def _synced(parts: dict) -> str:
    """The text of a "… synced" notification, put together as the worker does."""
    from skyfold.i18n import t

    return ", ".join(t(part, n=n) for part, n in parts.items())


@pytest.mark.parametrize("service, parts, folder", [
    ("photos", {"Downloaded: {n}": 2}, True),
    ("photos", {"Deleted on PC: {n}": 1}, False),
    ("photos", {"Deleted in iCloud: {n}": 3}, False),
    ("photos", {"Deleted on PC: {n}": 1, "Deleted in iCloud: {n}": 3}, False),
    ("photos", {"Downloaded: {n}": 2, "Deleted on PC: {n}": 1}, True),
    ("drive", {"Downloaded: {n}": 2}, True),
    ("drive", {"Uploaded: {n}": 1}, True),  # (the file is still in the folder)
    ("drive", {"Deleted on PC: {n}": 1}, False),
    ("drive", {"Deleted on PC: {n}": 1, "Deleted in iCloud: {n}": 3}, False),
    ("drive", {"Uploaded: {n}": 1, "Deleted in iCloud: {n}": 3}, True),
])
def test_show_in_folder_only_when_a_file_came(controller, qapp, service, parts, folder):
    """A sync that only deleted leaves nothing to show in a folder: neither the card nor the bell's
    list offers it. Open stays for Photos."""
    from skyfold import i18n
    from skyfold.i18n import t
    from skyfold.ui.notices import NoticeRow

    ctl, calls = controller
    ctl.settings.drive_enabled = True
    try:
        title = t("Photos synced") if service == "photos" else t("iCloud Drive synced")
        ctl._notify(title, _synced(parts))
        (_args, kw), = calls["own"]
        want = ([t("Open")] if service == "photos" else []) + ([t("Show in folder")] if folder else [])
        assert [label for label, _fn in kw["actions"]] == want
        row = NoticeRow(ctl.notices.items[0], theme.DARK, ctl._notice_action)  # the same notice under the bell
        assert [b.text() for b in row.buttons] == want
        row.deleteLater()
    finally:
        i18n.set_language("en")


def test_first_sync_notices_keep_show_in_folder(controller):
    """ "Your photos are on this PC" and "iCloud Drive is ready" are about files that came."""
    from skyfold.i18n import t

    ctl, calls = controller
    ctl._notify(t("Your photos are on this PC"), "The first download is done: 12 files.")
    ctl._notify(t("iCloud Drive is ready"), "The first sync is done.")
    photos, drive = (kw for _args, kw in calls["own"])
    assert [label for label, _fn in photos["actions"]] == [t("Open"), t("Show in folder")]
    assert [label for label, _fn in drive["actions"]] == [t("Show in folder")]


def test_tray_menu_says_why_a_pass_ended(controller):
    from skyfold.i18n import t

    ctl, _calls = controller
    ctl._on_state("idle", t("Sync stopped."))
    assert ctl.m_status.text() == t("Sync stopped.").rstrip(".")
    ctl._on_state("idle", t("Everything is in sync."))
    assert ctl.m_status.text() == t("Everything is in sync")


def test_the_bell_keeps_its_notifications_across_a_restart(tmp_path):
    """An update restarts Skyfold: the bell's list must still be there afterwards (the owner noticed it
    empty after updating). Clear empties it for good; a broken file only means an empty list."""
    from skyfold.ui.notices import Notice, NoticeLog

    path = tmp_path / "notifications.json"
    first = NoticeLog(path)
    first.add(Notice("Photos synced", "Downloaded: 2", "photo", None, ("open_photos",)))
    first.add(Notice("Sign-in required", "Apple wants your password again.", "error", "err", ("sign_in",)))
    again = NoticeLog(path)  # (the next start)
    assert [n.title for n in again.items] == ["Sign-in required", "Photos synced"]
    assert again.items[0].tone == "err" and again.items[1].actions == ("open_photos",) and again.unseen == 2
    again.mark_seen()
    assert NoticeLog(path).unseen == 0
    again.clear()
    assert NoticeLog(path).items == []
    path.write_text("{not json", encoding="utf-8")
    assert NoticeLog(path).items == []


def test_signing_out_empties_the_bell(controller):
    from skyfold.ui.notices import Notice

    ctl, _calls = controller
    ctl.notices.add(Notice("Photos synced", "Downloaded: 1"))
    ctl.sign_out()
    assert ctl.notices.items == []
