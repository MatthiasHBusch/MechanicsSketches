# -*- coding: utf-8 -*-
"""The editor's renderer draws exactly as before.

``golden_gui/cases.json`` holds 120 sketches (every element with sample and
varied parameters, primitives in several variants, nested groups);
``golden_gui/fingerprints.json`` the geometry fingerprints of their Qt items
(see render_fingerprints.py). The stored fingerprints were made with this
renderer and checked against the original editor of release 1.1: all cases
are equal except "primitives", whose rotated elliptical arcs the original
drew unrotated (it ignored ``angle``; an intentional fix).

After an intentional change of the drawing: look at the pictures, then run
``python tests/render_fingerprints.py --write``.
"""
import json

import pytest
from PyQt5.QtCore import QRectF
from PyQt5.QtGui import QColor, QImage, QPainter

from gui_helpers import gui_guard  # noqa: F401

import render_fingerprints as rf

CASES = json.load(open(rf.CASES, encoding="utf-8"))
STORED = json.load(open(rf.PRINTS, encoding="utf-8"))


def test_cases_and_fingerprints_match():
    assert set(CASES) == set(STORED) and len(CASES) == 120


@pytest.mark.parametrize("name", sorted(CASES))
def test_fingerprint(name):
    got = rf.digest(rf.fingerprint(rf.scene_of(CASES[name])))
    assert got == STORED[name], (f"{name}: the renderer draws differently ({got['items']} items, "
                                 f"stored {STORED[name]['items']}); see render_fingerprints.py")


def test_scene_renders_ink():
    """A coarse pixel check beside the fingerprints: the beam case leaves black ink."""
    sc = rf.scene_of(CASES["beam:sample"])
    r = sc.itemsBoundingRect()
    img = QImage(400, 200, QImage.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    sc.render(p, QRectF(0, 0, 400, 200), r)
    p.end()
    ink = sum(1 for x in range(400) for y in range(200) if QColor(img.pixel(x, y)).lightness() < 245)
    assert ink > 200, (r, ink)
