"""Action colours are shared across painted controls, glass dialogs and the offline popup."""
import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QPushButton

from extension.build import popup_tokens
from skyfold.ui import theme, tokens
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.mark.parametrize("c", [tokens.LIGHT, tokens.DARK, tokens.OLED, tokens.STEALTH, tokens.OLED_STEALTH])
@pytest.mark.parametrize("role,name,key", [("primary", "Primary", "accent_fg"),
                                           ("destructive", "Destructive", "err")])
def test_glass_action_has_the_tray_colour_and_disabled_state(qapp, c, role, name, key):  # noqa: F811
    b = QPushButton("Pair Mac" if role == "primary" else "Delete")
    b.setObjectName(name)
    b.setStyleSheet(theme.stylesheet(c) + theme.action_style(c, "QPushButton#" + name, role)
                    + theme.focus_rules(c))
    b.resize(140, 40)
    try:
        image = b.grab().toImage()
        fill, ink = theme.action_pair(c, role)
        assert image.pixelColor(image.width() // 2, image.height() // 5) == QColor(fill)
        assert b.palette().buttonText().color() == QColor(ink) == QColor(c[key])
        assert fill not in (c["fill"], c["danger_fill"], c["bg"])
        b.setDisabled(True)
        image = b.grab().toImage()
        assert image.pixelColor(image.width() // 2, image.height() // 5) == QColor(c["track"])
        assert b.palette().buttonText().color() == QColor(c["disabled"])
    finally:
        b.close()


def test_browser_popup_matches_each_action_state():
    light, dark = popup_tokens().splitlines()
    for c, css in ((tokens.LIGHT, light), (tokens.DARK, dark)):
        for role in ("primary", "destructive"):
            for state in ("rest", "hover", "pressed"):
                fill, ink, edge = tokens.action_colors(c, role, hot=state == "hover", down=state == "pressed")
                assert f"--{role}-{state}:{fill};" in css
                assert f"--{role}-edge-{state}:{edge};" in css
                assert f"--{role}-ink:{ink};" in css
