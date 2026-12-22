"""The palettes come from the Sky family's tokens (skyfold/ui/sky-tokens.json, a copy of sky-design's
tokens.json) through skyfold/ui/tokens.py.

The OLD_* dicts below are Skyfold 1.3.1's palettes as they were written in theme.py and oled.py before
the tokens took over (OLED's hex lower-cased). The tokens must give exactly these, except for the
differences the family decided on purpose (DELIBERATE): D1, Dark's background; D2, a more readable
Stealth and OLED Stealth with a warm warning."""

from __future__ import annotations

import json
import re
from pathlib import Path

from skyfold import oled
from skyfold.ui import tokens

ROOT = Path(__file__).resolve().parent.parent

OLD_LIGHT = {
    "bg": "#f3f4f7", "surface": "#ffffff", "surface2": "#f8f9fb", "hover": "#eaedf1",
    "group": "#ffffff", "tile": "#eef0f4", "border": "#e2e5ea", "border_strong": "#8a93a0",
    "text": "#1a1c21", "muted": "#566070", "muted2": "#5f6773", "disabled": "#959daa",
    "accent": "#0f5cc8", "accent_hover": "#1667d9", "accent_pressed": "#0b4fae", "stop": "#c42b1c",
    "stop_hover": "#d23a2a", "stop_pressed": "#a72417", "stop_text": "#ffffff", "btn": "#0f5cc8",
    "btn_hover": "#1667d9", "btn_pressed": "#0b4fae", "focus": "#0f5cc8", "focus_ring": "#0f5cc8",
    "accent_fg": "#0f5cc8", "accent_text": "#ffffff", "accent_soft": "#e6effc",
    "accent_soft_border": "#c9dbf7", "warn_bg": "#fff4dc", "warn_border": "#f3dfb0",
    "warn_text": "#7a5000", "err_bg": "#fdeeee", "err_border": "#f3c9cc", "err_text": "#b0283a",
    "ok_bg": "#e9f6ee", "ok_text": "#1f7341", "ok": "#1f7341", "warn": "#7a5000", "err": "#b0283a",
    "offline": "#566070", "track": "#e4e7ec", "c_photos": "#cc2f58", "c_drive": "#1767c8",
    "c_other": "#9a6700",
}
OLD_DARK = {
    "bg": "#1f2228", "surface": "#2a2e35", "surface2": "#262a30", "hover": "#31363e",
    "group": "#272b31", "tile": "#30353c", "border": "#33383f", "border_strong": "#7a8492",
    "text": "#f3f5f8", "muted": "#b3bbc6", "muted2": "#959ca6", "disabled": "#6e7682",
    "accent": "#7db0ff", "accent_hover": "#97c0ff", "accent_pressed": "#679ff0", "stop": "#f25f55",
    "stop_hover": "#f5736a", "stop_pressed": "#e2534a", "stop_text": "#250605", "btn": "#4a90ff",
    "btn_hover": "#5c9bff", "btn_pressed": "#3f82ea", "focus": "#97c0ff", "focus_ring": "#97c0ff",
    "accent_fg": "#97c0ff", "accent_text": "#06142b", "accent_soft": "#283a55",
    "accent_soft_border": "#35507a", "warn_bg": "#3a3122", "warn_border": "#4d3f26",
    "warn_text": "#f3c969", "err_bg": "#432a2f", "err_border": "#5a343b", "err_text": "#ff9ba4",
    "ok_bg": "#213429", "ok_text": "#7fd9a4", "ok": "#7fd9a4", "warn": "#f3c969", "err": "#ff9ba4",
    "offline": "#b3bbc6", "track": "#3a3f47", "c_photos": "#f6809e", "c_drive": "#7dacff",
    "c_other": "#f3c969",
}
OLD_OLED = {
    "bg": "#000000", "surface": "#1c1c1e", "surface2": "#2c2c2e", "hover": "#3a3a3c",
    "group": "#1c1c1e", "tile": "#2c2c2e", "border": "#38383a", "border_strong": "#828288",
    "text": "#ffffff", "muted": "#c0c0c6", "muted2": "#a6a6ac", "disabled": "#a6a6ac",
    "accent": "#0a84ff", "accent_hover": "#409cff", "accent_pressed": "#087efa", "stop": "#ff453a",
    "stop_hover": "#ff6961", "stop_pressed": "#e63b31", "stop_text": "#000000", "btn": "#0a84ff",
    "btn_hover": "#409cff", "btn_pressed": "#087efa", "focus": "#64b5ff", "focus_ring": "#64b5ff",
    "accent_fg": "#80c3ff", "accent_text": "#000000", "accent_soft": "#102c49",
    "accent_soft_border": "#244765", "warn_bg": "#35230c", "warn_border": "#584121",
    "warn_text": "#ffb340", "err_bg": "#361b20", "err_border": "#65333c", "err_text": "#ff9190",
    "ok_bg": "#112d1a", "ok_text": "#54db77", "ok": "#30d158", "warn": "#ff9f0a", "err": "#ff807b",
    "offline": "#c0c0c6", "track": "#3a3a3c", "c_photos": "#ff375f", "c_drive": "#0a84ff",
    "c_other": "#ffd60a",
}
OLD_STEALTH = {
    "bg": "#0c0c0d", "surface": "#161618", "surface2": "#121214", "hover": "#232326",
    "group": "#141416", "tile": "#1e1e21", "border": "#26262a", "border_strong": "#6c6e74",
    "text": "#ececee", "muted": "#a3a5aa", "muted2": "#8c8e94", "disabled": "#64666b",
    "accent": "#d9dadd", "accent_hover": "#e8e9eb", "accent_pressed": "#c4c5c9", "stop": "#d9dadd",
    "stop_hover": "#e8e9eb", "stop_pressed": "#c4c5c9", "stop_text": "#111214", "btn": "#d9dadd",
    "btn_hover": "#e8e9eb", "btn_pressed": "#c4c5c9", "focus": "#e8e9eb", "focus_ring": "#c4c5c9",
    "accent_fg": "#e2e3e6", "accent_text": "#111214", "accent_soft": "#2c2d31",
    "accent_soft_border": "#3a3b40", "warn_bg": "#1c1c1f", "warn_border": "#2c2c30",
    "warn_text": "#c9cacd", "err_bg": "#2a1c1d", "err_border": "#3e2a2b", "err_text": "#ef8a8a",
    "ok_bg": "#1c1c1f", "ok_text": "#d9dadd", "ok": "#d9dadd", "warn": "#a3a5aa", "err": "#ef8a8a",
    "offline": "#8c8e94", "track": "#2f3034", "c_photos": "#d0d1d4", "c_drive": "#8f9196",
    "c_other": "#5c5e63", "glass_tint": "rgba(22, 22, 24, 200)",
}
OLD_OLED_STEALTH = {
    "bg": "#000000", "surface": "#121214", "surface2": "#18181a", "hover": "#202023",
    "group": "#0e0e10", "tile": "#1c1c1f", "border": "#232326", "border_strong": "#6c6e74",
    "text": "#ececee", "muted": "#a3a5aa", "muted2": "#8c8e94", "disabled": "#64666b",
    "accent": "#d9dadd", "accent_hover": "#e8e9eb", "accent_pressed": "#c4c5c9", "stop": "#d9dadd",
    "stop_hover": "#e8e9eb", "stop_pressed": "#c4c5c9", "stop_text": "#111214", "btn": "#d9dadd",
    "btn_hover": "#e8e9eb", "btn_pressed": "#c4c5c9", "focus": "#e8e9eb", "focus_ring": "#c4c5c9",
    "accent_fg": "#e2e3e6", "accent_text": "#111214", "accent_soft": "#2c2d31",
    "accent_soft_border": "#3a3b40", "warn_bg": "#1c1c1f", "warn_border": "#2c2c30",
    "warn_text": "#c9cacd", "err_bg": "#2a1c1d", "err_border": "#3e2a2b", "err_text": "#ef8a8a",
    "ok_bg": "#1c1c1f", "ok_text": "#d9dadd", "ok": "#d9dadd", "warn": "#a3a5aa", "err": "#ef8a8a",
    "offline": "#8c8e94", "track": "#2f3034", "c_photos": "#d0d1d4", "c_drive": "#8f9196",
    "c_other": "#5c5e63",
}
OLD_GLASS = {
    "light": {
        "tint": "rgba(243, 244, 247, 185)", "card": "rgba(255, 255, 255, 170)",
        "stroke": "rgba(0, 0, 0, 15)", "shade": "rgba(0, 0, 0, 22)", "stroke2": "rgba(0, 0, 0, 26)",
        "foot": "rgba(255, 255, 255, 70)", "hover": "rgba(0, 0, 0, 10)",
        "control": "rgba(255, 255, 255, 200)",
    },
    "dark": {
        "tint": "rgba(30, 33, 39, 185)", "card": "rgba(255, 255, 255, 13)",
        "stroke": "rgba(255, 255, 255, 20)", "shade": "rgba(0, 0, 0, 70)",
        "stroke2": "rgba(255, 255, 255, 30)", "foot": "rgba(0, 0, 0, 34)",
        "hover": "rgba(255, 255, 255, 20)", "control": "rgba(255, 255, 255, 18)",
    },
    "oled": {
        "tint": "rgba(0, 0, 0, 220)", "card": "rgba(255, 255, 255, 12)",
        "stroke": "rgba(255, 255, 255, 20)", "stroke2": "rgba(255, 255, 255, 30)",
        "shade": "rgba(0, 0, 0, 90)", "foot": "rgba(0, 0, 0, 90)", "hover": "rgba(255, 255, 255, 20)",
        "control": "rgba(255, 255, 255, 16)",
    },
    "stealth": {
        "tint": "rgba(22, 22, 24, 200)", "card": "rgba(255, 255, 255, 13)",
        "stroke": "rgba(255, 255, 255, 20)", "shade": "rgba(0, 0, 0, 70)",
        "stroke2": "rgba(255, 255, 255, 30)", "foot": "rgba(0, 0, 0, 34)",
        "hover": "rgba(255, 255, 255, 20)", "control": "rgba(255, 255, 255, 18)",
    },
}
OLD_SERVICE_COLORS = {
    "light": {"photo": "#cc2f58", "folder": "#1767c8", "note": "#9a6700", "bookmark": "#6247c9"},
    "dark": {"photo": "#f6809e", "folder": "#7dacff", "note": "#f3c969", "bookmark": "#b6a3ff"},
    "oled": {"photo": "#ff6b8a", "folder": "#64b5ff", "note": "#ffd60a", "bookmark": "#bf9fff"},
    "stealth": {"photo": "#9c9ea3", "folder": "#9c9ea3", "note": "#9c9ea3", "bookmark": "#9c9ea3"},
}
OLD_THEMES = {"system": "System", "light": "Light", "dark": "Dark", "oled": "OLED", "stealth": "Stealth",
              "oled_stealth": "OLED Stealth"}

# What the family changed on purpose (sky-design DESIGN.md 0.4): D1 and D2.
_STEALTH_D2 = {
    "border_strong": "#7a7c82", "text": "#f0f0f2", "muted": "#b4b6bb", "muted2": "#a0a2a8",
    "disabled": "#77797f", "offline": "#a0a2a8",
    "warn": "#e6d3a8", "warn_text": "#e6d3a8", "warn_bg": "#201e1a", "warn_border": "#3a3529",
}
DELIBERATE = {
    "LIGHT": {},
    "DARK": {"bg": "#1e2127"},
    "OLED": {},
    "STEALTH": {**_STEALTH_D2, "surface": "#232327", "surface2": "#1a1a1d", "hover": "#2c2c31",
                "group": "#202024", "tile": "#29292e", "border": "#36363c"},
    "OLED_STEALTH": {**_STEALTH_D2, "surface": "#1d1d20", "surface2": "#151517", "hover": "#28282c",
                     "group": "#1a1a1d", "tile": "#242428", "border": "#303035"},
}


def test_tokens_copy_is_the_expected_version():
    data = json.loads((ROOT / "skyfold" / "ui" / "sky-tokens.json").read_text(encoding="utf-8"))
    assert data["version"] == tokens.VERSION


def test_palettes_are_skyfold_131s_but_for_the_deliberate_changes():
    for name, old in (("LIGHT", OLD_LIGHT), ("DARK", OLD_DARK), ("OLED", OLD_OLED), ("STEALTH", OLD_STEALTH),
                      ("OLED_STEALTH", OLD_OLED_STEALTH)):
        actions = {"lit", "lit_edge", "lit_ink", "danger", "danger_edge", "danger_ink",
                   "fill", "fill_text", "danger_fill", "fill_text_on_danger"}
        roles = tokens.TOKENS["themes"][name.lower()]
        assert getattr(tokens, name) == {**old, **DELIBERATE[name], **{k: roles[k] for k in actions}}, name


def test_theme_and_oled_use_the_tokens():
    from skyfold.ui import theme

    for name in ("LIGHT", "DARK", "OLED", "STEALTH", "OLED_STEALTH"):
        assert getattr(theme, name) is getattr(tokens, name)
    assert oled.OLED is tokens.OLED
    assert theme.THEMES == OLD_THEMES and list(theme.THEMES) == list(OLD_THEMES)
    assert theme.SERVICE_COLORS == OLD_SERVICE_COLORS


def test_glass_layers_are_unchanged():
    from skyfold.ui import theme
    from skyfold.ui.backdrop import glass_colours

    assert glass_colours(theme.LIGHT, False) == OLD_GLASS["light"]
    assert glass_colours(theme.DARK, True) == OLD_GLASS["dark"]
    assert glass_colours(theme.OLED, True) == OLD_GLASS["oled"]
    assert glass_colours(theme.OLED_STEALTH, True) == OLD_GLASS["oled"]  # black glass, as OLED's
    assert glass_colours(theme.STEALTH, True) == OLD_GLASS["stealth"]


def test_every_theme_has_the_same_shared_keys():
    shared = [set(v) - {"$comment"} for v in tokens.TOKENS["themes"].values() if isinstance(v, dict)]
    assert len(shared) == 5 and all(s == shared[0] for s in shared)


def test_every_palette_has_every_key_the_app_reads():
    used: set[str] = set()
    for path in (ROOT / "skyfold").rglob("*.py"):
        used |= set(re.findall(r'\bc\["(\w+)"\]', path.read_text(encoding="utf-8")))
    assert used
    for name in ("LIGHT", "DARK", "OLED", "STEALTH", "OLED_STEALTH"):
        assert used <= set(getattr(tokens, name)), (name, used - set(getattr(tokens, name)))


def test_no_qt_in_the_token_loader():
    """The offline Notes export reads the palettes without Qt."""
    source = (ROOT / "skyfold" / "ui" / "tokens.py").read_text(encoding="utf-8")
    assert "PySide6" not in source


def test_the_packaged_app_carries_the_tokens():
    build = (ROOT / "build.ps1").read_text(encoding="utf-8")
    assert r'--add-data "$PSScriptRoot\skyfold\ui\sky-tokens.json;skyfold\ui"' in build
