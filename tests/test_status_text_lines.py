"""The status card keeps one height: its text shows at most the lines it has room for, the last one
ending in "…", the whole text in the tooltip. (With one line the text wrapped on, and the card showed
two lines cut in half by its edges: seen with long error messages.) Made-up text only."""
from __future__ import annotations

import pytest

from skyfold.ui.panel_parts import TwoLineLabel
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401

LONG = ("iCloud can't be reached over the web. On your iPhone check: Settings → [your name] → iCloud → "
        "'Access iCloud Data on the Web' must be on.")


@pytest.mark.parametrize("lines", [1, 2])
def test_a_long_text_keeps_to_its_lines_and_ends_in_an_ellipsis(qapp, lines):  # noqa: F811
    lbl = TwoLineLabel("", lines=lines)
    lbl.resize(240, 60)
    lbl.setText(LONG)
    shown = super(TwoLineLabel, lbl).text()
    assert len(shown.split("\n")) == lines
    assert shown.endswith("…")
    assert lbl.text() == LONG and "must be on" in lbl.toolTip()  # (the whole text, as a plain tooltip)
    for line in shown.split("\n"):
        assert lbl.fontMetrics().horizontalAdvance(line) <= 240


def test_a_short_text_is_shown_whole(qapp):  # noqa: F811
    lbl = TwoLineLabel("", lines=1)
    lbl.resize(240, 30)
    lbl.setText("Syncing is paused.")
    assert super(TwoLineLabel, lbl).text() == "Syncing is paused."
