"""Private packaged UI fonts, without relying on system-wide installation."""
from PySide6.QtGui import QFontDatabase, QTextLayout
from PySide6.QtWidgets import QLabel, QPushButton

from skyfold.ui import theme, tokens, typography
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


def test_inter_is_local_and_idempotent(qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(QFontDatabase, "addApplicationFont", lambda *_: (_ for _ in ()).throw(AssertionError()))
    assert typography.install(qapp)
    assert tokens.FONT["text"][0] == tokens.FONT["display"][0] == "Inter"
    assert tokens.FONT["mono"][0] == "Cascadia Mono"
    assert (tokens.FONT_DIR / tokens.UI_FONT["license"]).is_file()


def test_real_widgets_resolve_both_faces(qapp):  # noqa: F811
    for name, weight in (("SetSub", 400), ("PanelTitle", 600), ("RowTitle", 600),
                         ("SetTitle", 600), ("Primary", 600)):
        w = QPushButton("Sync now") if name == "Primary" else QLabel("Photos")
        w.setObjectName(name)
        w.setStyleSheet(theme.stylesheet(theme.DARK))
        w.ensurePolished()
        lay = QTextLayout("Synchronisieren \u00c4\u00d6\u00dc\u00df", w.font())
        lay.beginLayout()
        lay.createLine()
        lay.endLayout()
        runs = lay.glyphRuns()
        assert runs
        for run in runs:
            raw = run.rawFont()
            assert (raw.familyName(), raw.weight()) == ("Inter", weight), name
        w.close()


def test_registration_failure_removes_only_its_own_partial_family(qapp, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QObject

    ids = iter([42, -1])
    removed = []
    monkeypatch.setattr(QFontDatabase, "addApplicationFont", lambda *_: next(ids))
    monkeypatch.setattr(QFontDatabase, "applicationFontFamilies", lambda *_: ["Inter"])
    monkeypatch.setattr(QFontDatabase, "removeApplicationFont", removed.append)
    assert not typography.install(QObject())
    assert removed == [42]
    assert tokens.FONT["text"][1] == "Segoe UI Variable Text"


def test_bold_words_in_release_notes_use_the_semibold_face(qapp):  # noqa: F811
    from PySide6.QtGui import QTextDocument

    doc = QTextDocument()
    doc.setMarkdown("**Skyfold.** Plain and **bold** words\n\n- **Item.** More")
    typography.semibold(doc)
    seen = {}
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            seen[it.fragment().text().strip()] = it.fragment().charFormat().fontWeight()
            it += 1
        block = block.next()
    assert seen["Skyfold."] == seen["bold"] == seen["Item."] == 600 and seen["words"] <= 400
