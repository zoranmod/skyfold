"""Qt implementation rules for the shared Sky family design."""
import ast
import re
from pathlib import Path

from skyfold.ui import tokens


def test_ui_literals_and_references():
    violations = []
    units = re.compile(r"\d(?:px|pt)\b|#[\da-fA-F]{6}(?:[\da-fA-F]{2})?\b|\brgba?\(\s*\d+,")
    geometry = {"setFixedSize", "setFixedWidth", "setFixedHeight", "setContentsMargins", "setSpacing",
                "setMinimumWidth", "setMinimumHeight", "setPointSizeF", "setPixelSize", "setFontPointSize",
                "addSpacing", "setHandleWidth", "QColor", "resize", "_fit_screen"}
    for path in Path(tokens.__file__).parent.rglob("*.py"):
        src = path.read_text("utf-8")
        for number, line in enumerate(src.splitlines(), 1):
            if units.search(line):
                violations.append((path.name, number))
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] in geometry:
                if any(isinstance(a, ast.Constant) and type(a.value) in (int, float) and a.value for a in node.args):
                    violations.append((path.name, node.lineno))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "QPen":
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and node.args[1].value:
                    violations.append((path.name, node.lineno))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "css_layer":
                assert node.args[0].value in tokens.LAYER
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute):
                owner = node.value
                if isinstance(owner.value, ast.Name) and owner.value.id == "D" and isinstance(node.slice, ast.Constant):
                    assert node.slice.value in getattr(tokens, owner.attr), (path.name, node.lineno)
    assert not violations


def test_hover_shared_across_surfaces():
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    from skyfold.ui.glow import paint_hover

    def render(surface, level):
        image = QImage(32, 32, QImage.Format_ARGB32_Premultiplied)
        image.fill(0)
        with QPainter(image) as painter:
            paint_hover(painter, QRectF(image.rect()), QColor(tokens.DARK["lit"]), False, surface, level)
        return image

    expected = render("service", 1)
    for surface in ("service", "settings", "menu"):
        assert render(surface, 0).pixelColor(16, 16).alpha() == 0
        assert render(surface, 1) == expected
    assert expected.pixelColor(16, 16).alpha() == tokens.TOKENS["hover_tile"]["row"]["fill_alpha"]


def test_action_contrast_for_all_themes_and_press_states():
    from PySide6.QtGui import QColor

    from skyfold.ui.theme import action_pair

    def lum(value):
        channels = QColor(value).getRgbF()[:3]
        return sum(k * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
                   for k, v in zip((.2126, .7152, .0722), channels))

    for c in (tokens.LIGHT, tokens.DARK, tokens.OLED, tokens.STEALTH, tokens.OLED_STEALTH):
        for role in ("primary", "destructive", "secondary"):
            for flags in ({}, {"hot": True}, {"down": True}):
                low, high = sorted(map(lum, action_pair(c, role, **flags)))
                assert (high + .05) / (low + .05) >= 4.5, (role, flags)


def test_settings_follow_active_tab_within_work_area():
    from types import SimpleNamespace

    from skyfold.ui.dialogs import SettingsDialog

    rule = tokens.QT["settings_height"]
    assert rule["policy"] == "active_tab"
    assert (rule["preferred_width"], rule["max_height"]) == (700, 720)
    for height in (336, 720, 1032, 2048):
        screen = SimpleNamespace(availableGeometry=lambda: SimpleNamespace(height=lambda: height))
        fake = SimpleNamespace(screen=lambda: screen, _inset=SettingsDialog._inset)
        assert SettingsDialog._limit(fake) == height - 2 * tokens.SPACE["s"]
        fake._limit = lambda: SettingsDialog._limit(fake)
        assert SettingsDialog._height_cap(fake) == min(rule["max_height"], height - 2 * tokens.SPACE["s"])
