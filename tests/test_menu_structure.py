"""The right-click menu stays short: everyday items on top, the rest under
Settings/Activities (UX audit M7). Reads the source, so no Qt widget is built."""
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "nikki" / "ui" / "ui_menu.py"
MAX_TOP_LEVEL = 11


def _top_level_entries():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    func = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_build_menu")
    labels = []
    for node in ast.walk(func):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "menu"
                and node.func.attr in ("addAction", "addMenu")):
            text = next((a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)), None)
            if text is not None:
                labels.append(text)
    return labels


def test_top_level_menu_is_short():
    labels = _top_level_entries()
    assert len(labels) <= MAX_TOP_LEVEL, labels


def test_everyday_groups_exist():
    labels = _top_level_entries()
    for wanted in ("Today", "Activities", "Settings", "Help", "Quit Nikki"):
        assert wanted in labels
