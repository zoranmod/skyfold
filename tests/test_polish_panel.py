"""The panel keeps both sides of a deletion, sign-in prompts and file extensions visible."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from skyfold import i18n
from skyfold.i18n import t
from skyfold.ui import flyout, theme
from skyfold.ui_text import count_text
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture(params=["en", "de"])
def panel(qapp, request):  # noqa: F811
    previous = i18n.language()
    i18n.set_language(request.param)
    try:
        p = flyout.Flyout(theme.DARK)
        p.setStyleSheet(theme.stylesheet(theme.DARK))
        p.show()
        qapp.processEvents()
        try:
            yield p
        finally:
            p.close()
            p.deleteLater()
    finally:
        i18n.set_language(previous)


def test_deletion_counts_keep_both_sources_and_full_explanation(qapp, panel):  # noqa: F811
    panel.set_state("idle", t("Everything is in sync."))
    panel.set_pending(SimpleNamespace(to_pc=[1], to_cloud=[2], files_to_pc=301, files_to_cloud=1247))
    qapp.processEvents()
    assert QLabel.text(panel.status_text) == f"iCloud 301 · PC {count_text(1247)}"
    for part in (t("{n} deleted in iCloud", n=301), t("{n} deleted on this PC", n=1247)):
        assert part in panel.review_btn.accessibleDescription()
        assert part in panel.status_text.toolTip()
    panel.set_pending(SimpleNamespace(to_pc=[], to_cloud=[1, 2]))
    qapp.processEvents()
    assert QLabel.text(panel.status_text) == t("{n} deleted on this PC", n=2)
    panel.set_pending(None)
    assert not panel.review_btn.accessibleDescription()


def test_known_setup_and_sign_in_prompts_fit_without_hiding_other_errors(qapp, panel):  # noqa: F811
    for state, message in (
        ("setup", t("Choose where your photos should be kept before the first sync.")),
        ("auth", t("Sign in with your Apple ID to start syncing.")),
        ("auth", t("You are signed out. Sign in to continue.")),
        ("auth", t("Your session has expired. Please sign in again.")),
    ):
        panel.set_state(state, message)
        qapp.processEvents()
        shown = QLabel.text(panel.status_text)
        assert shown and shown == panel.status_text.text() and "…" not in shown
        assert panel.state_text == message and message in panel.status_text.toolTip()
    panel.set_state("auth", "Specific failure")
    assert panel.status_text.text() == "Specific failure"


def test_activity_fits_the_real_column_even_when_only_the_date_changes(qapp):  # noqa: F811
    name = "Projects/Presentation documents/" + "quarterly report " * 6 + "final.xlsx"
    row = flyout.ActivityRow("2026-09-25T10:01:00Z", "download",
                             t("Drive: downloaded: {name}", name=name), theme.LIGHT)
    row.setStyleSheet(theme.stylesheet(theme.LIGHT))
    row.resize(330, row.height())
    row.show()
    try:
        for stamp in ("25. Sept.", "", "25. Sept."):
            row.when.setText(stamp)
            qapp.processEvents()
            for label, full in ((row.text, row.title_text), (row.detail, row.detail_text)):
                width = label.contentsRect().width()
                assert label.text() == label.fontMetrics().elidedText(full, Qt.ElideMiddle, width)
            assert row.text.text().endswith(".xlsx")
    finally:
        row.close()
        row.deleteLater()
