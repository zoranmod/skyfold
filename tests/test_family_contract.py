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
                "addSpacing", "setHandleWidth", "QColor"}
    for path in Path(tokens.__file__).parent.rglob("*.py"):
        src = path.read_text("utf-8")
        for number, line in enumerate(src.splitlines(), 1):
            if units.search(line):
                violations.append((path.name, number))
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] in geometry:
                if any(isinstance(a, ast.Constant) and type(a.value) in (int, float) and a.value for a in node.args):
                    violations.append((path.name, node.lineno))
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute):
                owner = node.value
                if isinstance(owner.value, ast.Name) and owner.value.id == "D" and isinstance(node.slice, ast.Constant):
                    assert node.slice.value in getattr(tokens, owner.attr), (path.name, node.lineno)
    assert not violations
