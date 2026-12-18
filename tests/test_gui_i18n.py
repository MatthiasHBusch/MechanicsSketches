# -*- coding: utf-8 -*-
"""Every interface text of the editor has a German translation."""
import ast
import os

from gui_helpers import gui_guard  # noqa: F401

from MechanicsSketches import registry
from MechanicsSketches.gui.i18n import GERMAN

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gui")


def _texts():
    """String literals passed to tr(), to the action helper A() and to dock()."""
    for fn in sorted(os.listdir(GUI)):
        if not fn.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(GUI, fn), encoding="utf-8").read())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("tr", "A", "dock")
                    and node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                yield fn, node.args[0].value


def test_every_text_is_translated():
    texts = list(_texts())
    assert len(texts) > 150
    missing = sorted({(fn, t) for fn, t in texts if t not in GERMAN})
    assert not missing, missing


def test_categories_and_placeholders():
    for c in registry.CATEGORIES:
        assert c in GERMAN
    for en, de in GERMAN.items():
        assert en.count("%s") == de.count("%s") and en.count("%d") == de.count("%d"), en
        assert de.count("&") == en.count("&"), en          # menu accelerators kept
