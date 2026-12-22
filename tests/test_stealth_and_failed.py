"""Stealth, the theme without colour, and the panel saying when photos couldn't be downloaded (instead
of "Everything is in sync", as in issue #1). Made-up data only."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor

from skyfold.ui import icons, theme
from tests.test_engine import env  # noqa: F401
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def _saturation(colour: str) -> float:
    """How far a colour is from grey: its chroma (largest channel minus smallest), 0..1."""
    q = QColor(colour)
    rgb = (q.red(), q.green(), q.blue())
    return (max(rgb) - min(rgb)) / 255


def test_stealth_is_a_theme_of_its_own():
    c = theme.palette("stealth")
    assert c is theme.STEALTH and theme.theme_kind(c) == "stealth" and theme.monochrome(c)
    assert "stealth" in theme.THEMES
    assert not theme.monochrome(theme.DARK) and not theme.monochrome(theme.OLED)


def test_stealth_has_no_colour_but_errors():
    c = theme.STEALTH
    for key, value in c.items():
        if key.startswith(("err", "warn", "danger")) or not value.startswith("#"):
            continue
        assert _saturation(value) < 0.04, (key, value)  # greys only
    assert _saturation(c["danger"]) > 0.2 and _saturation(c["err"]) > 0.2  # errors stay red: never missed
    # Sky family D2: a warning is a warm off-white, so it is not the grey of a plain hint (but no real colour).
    assert c["warn"] not in (c["muted"], c["muted2"]) and _saturation(c["warn"]) < 0.3
    assert QColor(c["warn"]).red() > QColor(c["warn"]).blue() and QColor(c["warn"]).lightness() > 180
    for name in ("photo", "folder", "note", "bookmark"):
        assert _saturation(theme.service_color(c, name)) < 0.04


def test_the_logo_and_initial_go_grey_only_in_stealth(qapp):  # noqa: F811
    theme.use_app_theme(theme.STEALTH)  # (the app's theme decides; a window's own theme never does)
    assert icons.LOGO_MONO
    theme.use_app_theme(theme.DARK)
    assert not icons.LOGO_MONO


@pytest.mark.parametrize("name", ["flyout", "menu"])
def test_the_panel_and_menu_draw_in_stealth(qapp, name):  # noqa: F811
    from skyfold.ui import flyout, menus

    c = theme.palette("stealth")
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.stylesheet(c))
    try:
        w = flyout.Flyout(c) if name == "flyout" else menus.Menu(c, tray=True)
        if name == "menu":
            w.add("pin", "Find My devices…")
            look = w.item_look(w.actions()[0])
            assert _saturation(look["icon"].name()) < 0.04  # (Find My's green is grey here)
        w.grab()
        w.deleteLater()
    finally:
        theme.stylesheet(theme.DARK)
        qapp.setStyleSheet(before)


def test_settings_offers_stealth(qapp):  # noqa: F811
    from skyfold.config import Settings
    from skyfold.ui import dialogs

    d = dialogs.SettingsDialog(Settings(), theme.palette("dark"))
    names = [d.theme.itemText(i) for i in range(d.theme.count())]
    assert "Stealth" in names
    d.deleteLater()


# --- failed downloads -----------------------------------------------------------------------------

def test_failed_photos_are_counted_once_each():
    from skyfold.worker import SyncWorker

    marks = {"failed:A1#original": "t", "failed:A1#original_video": "t", "failed:A2#original": "t",
             "failed:note-7": "t"}  # (a note's mark: not a photo)
    fake = SimpleNamespace(state=SimpleNamespace(items=lambda p: [(k, v) for k, v in marks.items() if k.startswith(p)]))
    assert SyncWorker._failed_photos(fake) == 2


def test_a_broken_count_is_never_an_error():
    from skyfold.worker import SyncWorker

    def boom(_prefix):
        raise RuntimeError("database is locked")

    assert SyncWorker._failed_photos(SimpleNamespace(state=SimpleNamespace(items=boom))) == 0


def test_the_panel_says_photos_could_not_be_downloaded(qapp):  # noqa: F811
    from skyfold.ui import flyout

    c = theme.palette("dark")
    f = flyout.Flyout(c)
    f.set_state("idle", "3 photos couldn't be downloaded. Retried daily, or now with Full library check.")
    assert f._idle_note_lines()[0] == "3 photos couldn't be downloaded"
    f.deleteLater()


def test_a_failed_mark_of_a_photo_gone_from_icloud_is_dropped_at_a_full_read(env):  # noqa: F811
    s, r, root, _ = env
    r.add("A1", "IMG_1.JPG", b"one")
    s.state.set("failed:GONE#original", "2026-12-01T00:00:00+00:00")  # deleted in iCloud since
    s.state.set("failed:A1#original", "2026-12-01T00:00:00+00:00")  # still there: tried again
    s.run(force_full=True)
    assert s.state.get("failed:GONE#original") is None
    assert s.state.get("failed:A1#original") is None  # downloaded this time: its mark is cleared
    assert (root / "IMG_1.JPG").exists() or any(root.rglob("IMG_1.JPG"))


def test_oled_stealth_is_stealth_on_true_black():
    c = theme.palette("oled_stealth")
    assert c is theme.OLED_STEALTH and c["bg"] == "#000000"
    assert theme.monochrome(c) and theme.theme_kind(c) == "stealth"
    for key, value in c.items():
        if not key.startswith(("err", "warn", "danger")) and value.startswith("#"):  # (warn: D2's warm off-white)
            assert _saturation(value) < 0.04, (key, value)


def test_stealth_glass_is_a_neutral_grey():
    from skyfold.ui.backdrop import glass_colours

    assert glass_colours(theme.STEALTH, True)["tint"] == "rgba(22, 22, 24, 200)"
    assert glass_colours(theme.OLED_STEALTH, True)["tint"] == glass_colours(theme.OLED, True)["tint"]


@pytest.mark.parametrize("mode, grey", [("dark", False), ("stealth", True), ("oled_stealth", True)])
def test_activity_photos_are_grey_in_stealth(qapp, mode, grey):  # noqa: F811
    from PySide6.QtGui import QImage

    from skyfold.ui import flyout

    c = theme.palette(mode)
    f = flyout.Flyout(c)
    f.add_activity("2026-12-01T08:00:00+00:00", "download", "Downloaded: 2026/12/IMG_0001.HEIC", "C:/x/IMG_0001.HEIC")
    row = next(r for r in f.findChildren(flyout.ActivityRow))
    img = QImage(64, 64, QImage.Format_RGB32)
    img.fill(QColor("#e0306a"))  # a strongly coloured "photo"
    row.set_thumb(img)
    shown = row.icon.pixmap().toImage()
    px = shown.pixelColor(shown.width() // 2, shown.height() // 2)
    assert (abs(px.red() - px.green()) < 6 and abs(px.green() - px.blue()) < 6) == grey
    f.deleteLater()


@pytest.mark.parametrize("mode", ["dark", "stealth"])
def test_a_drive_entry_keeps_its_arrow_in_stealth(qapp, mode):  # noqa: F811
    """Every service has the same grey in Stealth: a Drive download is still an arrow, not a note."""
    from skyfold.ui import flyout

    f = flyout.Flyout(theme.palette(mode))
    f.add_activity("2026-12-01T08:00:00+00:00", "download", "Drive: downloaded: Projects/Budget.xlsx", "C:/x/Budget.xlsx")
    row = next(r for r in f.findChildren(flyout.ActivityRow))
    assert row._service_key() == "folder"
    f.deleteLater()
