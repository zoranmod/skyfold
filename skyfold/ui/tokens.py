"""The Sky family's design tokens (sky-tokens.json, a copy of sky-design's tokens.json) as Skyfold's palettes.

The shared values (colours of the six themes, glass layers, service hues, theme names) come only from the
JSON; a change to one goes to sky-design first and arrives here as a new copy of the file. Skyfold adds a
few keys of its own (APP_ONLY): the iCloud storage bar's colours and the focus colour of its own controls.

No Qt here: the offline Notes export (oled.py, notes_engine.py) reads the same palettes.
"""

from __future__ import annotations

import json
from pathlib import Path

VERSION = "0.5.3"  # the tokens version this code was written for (a new copy is a deliberate change)

_FILE = Path(__file__).with_name("sky-tokens.json")


def _strip(d: dict) -> dict:
    """The JSON's own keys without its "$comment"s."""
    return {k: v for k, v in d.items() if not k.startswith("$")}


TOKENS: dict = json.loads(_FILE.read_text(encoding="utf-8"))
_THEMES: dict[str, dict[str, str]] = {k: _strip(v) for k, v in _strip(TOKENS["themes"]).items()}

# Skyfold's service colours (Photos, Drive, Notes, Bookmarks), by palette kind.
HUES: dict[str, dict[str, str]] = {k: _strip(v) for k, v in _strip(TOKENS["hues"]).items()}

QT = TOKENS["qt"]
SIZE = TOKENS["size"]
STROKE = QT["stroke"]
WINDOW = QT["window"]
COMPONENT = QT["component"]
INK = QT["skyfold"]
LAYER = QT["overlays"]
METRIC = QT["metrics"]
PX = {**QT["type_px"], **{key: value["size"] for key, value in _strip(TOKENS["type"]).items()
                          if isinstance(value, dict) and "size" in value}}
PT = QT["type_pt"]
FONT = {key: [face for face in faces if face not in ("system-ui", "sans-serif", "ui-monospace", "monospace")]
        for key, faces in _strip(TOKENS["font"]).items()}
FONT["symbol"] = QT["symbol"]
# Only Skyfold packages these faces. Leave the shared family stacks intact as fallbacks.
UI_FONT = QT["skyfold_ui_font"]
FONT_DIR = _FILE.with_name("fonts")
for _role in ("text", "display"):
    FONT[_role].insert(0, UI_FONT["family"])


def stack(role: str, double: bool = False) -> str:
    quote = '"' if double else "'"
    return ",".join(quote + face + quote for face in FONT[role])


def css_layer(name: str) -> str:
    return "rgba(" + ", ".join(map(str, LAYER[name])) + ")"


# Keys only Skyfold has. c_photos / c_drive / c_other: the three parts of the iCloud storage bar (in
# Light and Dark the service hues; OLED keeps its system colours; Stealth three greys). focus: the
# focus colour of Skyfold's own controls.
APP_ONLY: dict[str, dict[str, str]] = {
    "light": {"c_photos": HUES["light"]["pink"], "c_drive": HUES["light"]["blue"],
              "c_other": HUES["light"]["amber"], "focus": _THEMES["light"]["accent"]},
    "dark": {"c_photos": HUES["dark"]["pink"], "c_drive": HUES["dark"]["blue"],
             "c_other": HUES["dark"]["amber"], "focus": _THEMES["dark"]["focus_ring"]},
    "oled": {"c_photos": INK['oled_photos'], "c_drive": _THEMES["oled"]["accent"], "c_other": HUES["oled"]["amber"],
             "focus": _THEMES["oled"]["focus_ring"]},
    "stealth": {"c_photos": INK['storage_photos'], "c_drive": INK['storage_drive'], "c_other": INK['storage_other'], "focus": INK['mono_focus']},
    "oled_stealth": {"c_photos": INK['storage_photos'], "c_drive": INK['storage_drive'], "c_other": INK['storage_other'], "focus": INK['mono_focus']},
}


def rgba(colour: str) -> str:
    """'#rrggbb' or '#rrggbbaa' (alpha last) as the 'rgba(r, g, b, a)' text Qt style sheets take."""
    h = colour.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    a = int(h[6:8], 16) if len(h) == 8 else 255
    return f"rgba({r}, {g}, {b}, {a})"


def _palette(name: str) -> dict[str, str]:
    return {**_THEMES[name], **APP_ONLY[name]}


LIGHT = _palette("light")
DARK = _palette("dark")
OLED = _palette("oled")
STEALTH = _palette("stealth")
OLED_STEALTH = _palette("oled_stealth")

# The glass layers over the window material (light, dark, stealth, oled), as rgba() text.
GLASS: dict[str, dict[str, str]] = {
    kind: {k: rgba(v) for k, v in _strip(layers).items()}
    for kind, layers in _strip(TOKENS["glass"]).items() if kind in ("light", "dark", "stealth", "oled")
}
STEALTH["glass_tint"] = GLASS["stealth"]["tint"]  # (Dark's tint is a little blue; Stealth's a neutral grey)

# The logo (D6/D15): Skyfold's gradient (three stops, bottom left to top right) and the mono colour.
LOGO_GRADIENT: list[tuple[float, str]] = list(zip(TOKENS["logo"]["gradient_stops"], TOKENS["logo"]["gradients"]["skyfold"]))
LOGO_MONO_COLOUR: str = TOKENS["logo"]["mono"]
TRAY_SIZES = tuple(TOKENS["logo"]["tray_sizes"])
ICON_SIZES = TRAY_SIZES + tuple(TOKENS["logo"]["large_sizes"])

# The tray icon's status badge (D10 B): colours by the taskbar's theme ("dark"/"light"), a shape per state.
TRAY_STATE: dict = _strip(TOKENS["tray_state"])
# corner radii and spacing steps, in logical pixels (radius.card, space.s, …)
RADIUS: dict = _strip(TOKENS["radius"])
SPACE: dict = _strip(TOKENS["space"])

# The Theme setting's choices, in the family's order, with their English names.
THEME_NAMES: dict[str, str] = {k: TOKENS["theme_names"]["labels"][k] for k in TOKENS["theme_names"]["order"]}


def action_colors(c: dict, role: str, *, hot: bool = False, down: bool = False) -> tuple[str, str, str]:
    """Background, label and outline for the app and the browser popup, independent of Qt."""
    actions = QT["actions"]
    tone, label = actions[role]
    tile = TOKENS["hover_tile"]

    def mix(base: str, target: str, amount: int) -> str:
        a, b = bytes.fromhex(base[1:]), bytes.fromhex(target[1:])
        return "#" + bytes(round(x + (y - x) * amount / 255) for x, y in zip(a, b)).hex()

    if role == "secondary":
        fill = c[tone]
        if hot or down:
            amount = actions["press_black" if down else "hover_white"]
            target = bytes([0 if down else 255] * 3)
            fill = mix(fill, "#" + target.hex(), amount)
        return fill, c[label], c["border"]

    light = c["bg"] == LIGHT["bg"]
    ink = c["err" if role == "destructive" else "accent_fg"]
    rest = tile["row"]["fill_alpha"]
    if light:
        rest = round(rest * tile["fill_scale_light"])
    hover = tile["primary_hover_white_alpha"] if light else tile["in_use"]["fill_alpha"]
    alpha = actions["press_black"] if down else hover if hot else rest
    edge = tile["row" if hot or down else "in_use"]["edge_alpha"]
    return mix(c["bg"], c[tone], alpha), ink, mix(c["bg"], ink, edge)
