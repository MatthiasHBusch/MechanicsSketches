# -*- coding: utf-8 -*-
"""The EditorHost contract of HeadlessHost and of the window: state(), files,
selection, view, marks, notes, pictures; ValueError for every user error;
MainThreadInvoker for the bridge's threads."""
import os
import threading

import pytest
from MechanicsSketches.gui.qt import QColor, QImage

from gui_helpers import close_window, gui_guard, make_window  # noqa: F401

from MechanicsSketches.document import SketchDocument
from MechanicsSketches.gui.headless import HeadlessHost, MainThreadInvoker

STATE_KEYS = {"file", "name", "dirty", "revision", "n_objects", "selection", "view", "tool",
              "marks", "undo", "redo"}


def beam_doc():
    doc = SketchDocument(name="Balken")
    doc.add("beam", {"ax": 0, "ay": 0, "bx": 200, "by": 0, "scale_factor": 13.5})
    doc.add("force", {"cx": 100, "cy": 0, "scale_factor": 13.5})
    doc.add("pinned_support", {"cx": 0, "cy": 0, "scale_factor": 13.5})
    return doc


@pytest.fixture(params=["headless", "window"])
def host(request):
    if request.param == "headless":
        h = HeadlessHost(beam_doc(), viewport=(1000, 600))
        yield h
        h.close()
    else:
        w = make_window(beam_doc())
        yield w
        close_window(w)


def test_state(host):
    st = host.state()
    assert set(st) == STATE_KEYS
    assert st["name"] == "Balken" and st["n_objects"] == 3 and st["tool"] == "select"
    assert st["undo"] == "Add Pinned support" and st["redo"] is None   # display name, as in the editor
    v = st["view"]
    assert v["x0"] < 0 < 200 < v["x1"] and v["pixels_per_unit"] > 0
    host.document.undo()
    assert host.state()["redo"] == "Add Pinned support"


def test_window_tool_names():
    w = make_window(beam_doc())
    try:
        assert w.state()["tool"] == "select"
        w.set_tool("place:force")
        assert w.state()["tool"] == "place:force"
        w.library.elementChosen.emit("beam")
        assert w.state()["tool"] == "place:beam"
        w.set_tool("select")
        assert w.state()["tool"] == "select"
    finally:
        close_window(w)


def test_files(host, tmp_path):
    with pytest.raises(ValueError, match="never saved"):
        host.save()
    with pytest.raises(ValueError, match="not a sketch file"):
        host.save(str(tmp_path / "x.pdf"))
    with pytest.raises(ValueError, match="does not exist"):
        host.save(str(tmp_path / "nope" / "x.msketch"))
    with pytest.raises(ValueError, match="unsaved changes"):
        host.new_sketch("neu")
    with pytest.raises(ValueError, match="unsaved changes"):
        host.open_file(str(tmp_path / "x.msketch"))
    p = host.save(str(tmp_path / "x.msketch"))
    assert host.state()["file"] == p and not host.state()["dirty"]
    assert host.save() == p
    host.new_sketch("neu")
    assert host.state()["name"] == "neu" and host.state()["n_objects"] == 0
    with pytest.raises(ValueError, match="no such file"):
        host.open_file(str(tmp_path / "fehlt.msketch"))
    bad = tmp_path / "bad.msketch"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot open"):
        host.open_file(str(bad))
    host.open_file(p)
    assert host.state()["n_objects"] == 3 and host.document.ids() == ["e1", "e2", "e3"]
    for ext in (".pdf", ".svg", ".png", ".jpg"):
        out = host.export(str(tmp_path / ("e" + ext)), dpi=72)
        assert os.path.getsize(out) > 200
    with pytest.raises(ValueError):
        host.export(str(tmp_path / "e.bmp"))
    with pytest.raises(ValueError):
        host.export(str(tmp_path / "nope" / "e.pdf"))


def test_selection_and_view(host):
    host.set_selection(["e2"])
    assert host.state()["selection"] == ["e2"]
    host.set_selection("e1")
    assert host.state()["selection"] == ["e1"]
    with pytest.raises(ValueError, match="e99"):
        host.set_selection(["e1", "e99"])
    assert host.state()["selection"] == ["e1"]
    v = host.set_view(ids=["e2"])
    r = host.core.object_rect("e2")
    assert v["x0"] <= r.left() and v["x1"] >= r.right() and v["y0"] <= r.top() and v["y1"] >= r.bottom()
    assert v == host.state()["view"]
    v = host.set_view(rect=(0, 0, 100, 50), margin=0)
    assert v["x0"] <= 0 and v["x1"] >= 100 and v["y0"] <= 0 and v["y1"] >= 50
    assert min(v["x1"] - v["x0"] - 100, v["y1"] - v["y0"] - 50) == pytest.approx(0, abs=1e-6 * 100 + 1)
    v = host.set_view()
    assert v["x0"] < 0 and v["x1"] > 200
    for bad in ({"rect": (0, 0, float("nan"), 1)}, {"rect": (0, 0, 1)}, {"rect": "x"},
                {"ids": ["e9"]}, {"margin": -1}, {"margin": True}):
        with pytest.raises(ValueError):
            host.set_view(**bad)
    # swapped corners and a zero width are normalised (documented), not refused
    v = host.set_view(rect=(100, 50, 0, 0), margin=0)
    assert v["x0"] <= 0 and v["x1"] >= 100
    v = host.set_view(rect=(10, 0, 10, 40), margin=0)
    assert v["x1"] - v["x0"] >= 40 - 1e-6


def test_marks_and_notes(host):
    stored = host.set_marks([{"target": "e2", "text": "F"}, {"point": [10, 0]},
                             {"rect": [0, 0, 20, 10], "color": "#00f"}])
    assert [m["id"] for m in stored] == ["m1", "m2", "m3"]
    assert host.state()["marks"] == stored
    # what state() returns is accepted unchanged (the MCP server appends to it)
    again = host.set_marks(host.state()["marks"] + [{"point": [5, 5], "text": "neu"}])
    assert [m["id"] for m in again] == ["m1", "m2", "m3", "m4"] and again[:3] == stored
    for bad in ([{"target": "e99"}], [{"point": [1]}], [{"text": "nowhere"}],
                [{"target": "e1", "point": [0, 0]}], [{"target": "e1", "size": 3}], "x"):
        with pytest.raises(ValueError):
            host.set_marks(bad)
    assert len(host.state()["marks"]) == 4
    host.core.dismiss_mark("m2")
    assert [m["id"] for m in host.state()["marks"]] == ["m1", "m3", "m4"]
    # a removed target removes its mark
    host.document.remove(["e2"])
    assert [m["id"] for m in host.state()["marks"]] == ["m3", "m4"]
    assert host.set_marks([]) == []
    host.show_note("Hallo")
    assert host.core.notes[-1]["text"] == "Hallo"
    with pytest.raises(ValueError):
        host.show_note("")


def _png(pic):
    img = QImage.fromData(pic["png"], "PNG")
    assert not img.isNull() and (img.width(), img.height()) == (pic["width"], pic["height"])
    return img


def test_pictures(host):
    pic = host.picture()
    _png(pic)
    st = host.state()["view"]
    r = pic["rect"]
    assert (r["x0"], r["x1"]) == pytest.approx((st["x0"], st["x1"]))
    pic = host.picture(what="sketch", width=800, show_ids=True, show_grid=True)
    img = _png(pic)
    assert pic["width"] == 800
    r = pic["rect"]
    # pixel <-> sketch mapping is exact: the height follows the rect's aspect ratio
    assert (r["y1"] - r["y0"]) / (r["x1"] - r["x0"]) == pytest.approx(pic["height"] / pic["width"])
    # the beam's lower edge (y = -scale/... ) is drawn where the mapping says: check a dark pixel
    # on the beam's axis line between the supports
    px = int(round((100 - 60 - r["x0"]) / (r["x1"] - r["x0"]) * pic["width"]))
    dark = [y for y in range(img.height()) if QColor(img.pixel(px, y)).lightness() < 80]
    assert dark, "beam not drawn"
    pic = host.picture(what="rect", rect=(0, -50, 100, 50), width=200)
    assert (pic["width"], pic["height"]) == (200, 200)
    assert host.picture(what="rect", rect=(0, 0, 10, 10), width=50)["width"] == 200
    tall = host.picture(what="rect", rect=(0, 0, 10, 1000), width=1000)
    assert tall["height"] <= 3000 and tall["width"] < 1000
    for bad in ({"what": "all"}, {"what": "rect"}, {"what": "rect", "rect": (1, 1, 0, float("inf"))}):
        with pytest.raises(ValueError):
            host.picture(**bad)


def test_empty_sketch_picture():
    """The same area as a new sketch in the window: room for a beam at scale factor 30."""
    h = HeadlessHost()
    try:
        pic = h.picture(what="sketch")
        assert pic["rect"] == {"x0": -200.0, "y0": -150.0, "x1": 600.0, "y1": 450.0}
        _png(pic)
        assert h.state()["n_objects"] == 0
    finally:
        h.close()


def test_main_thread_invoker():
    inv = MainThreadInvoker()
    here = threading.get_ident()
    seen, results = [], []

    def worker():
        results.append(inv(lambda: seen.append(threading.get_ident()) or 42))
        try:
            inv(lambda: 1 / 0)
        except ZeroDivisionError:
            results.append("raised")

    t = threading.Thread(target=worker)
    t.start()
    while t.is_alive():
        inv.process(timeout=0.05)
    t.join()
    assert seen == [here] and results == [42, "raised"]
    assert inv(lambda: threading.get_ident()) == here       # same thread: direct
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    inv.serve(stop, poll=0.02)                               # returns when stop is set


def test_picture_with_ids_of_a_large_sketch_is_quick(monkeypatch):
    """show_ids compared every tag with every placed tag (quadratic): 5 s with the window frozen for
    3000 objects. Count the box comparisons: they must grow linearly."""
    from MechanicsSketches.gui.qt import QRectF
    from MechanicsSketches.document import SketchDocument
    from MechanicsSketches.gui import overlay
    calls = [0]

    class CountingRect(QRectF):
        def intersects(self, other):
            calls[0] += 1
            return QRectF.intersects(self, other)
    monkeypatch.setattr(overlay, "QRectF", CountingRect)
    n = 1500
    doc = SketchDocument()
    doc.apply([{"op": "add", "type": "hinge", "params": {"cx": (i % 50) * 40.0, "cy": (i // 50) * 40.0}}
               for i in range(n)])
    h = HeadlessHost(doc)
    pic = h.picture(what="sketch", width=3000, show_ids=True)
    assert pic["width"] == 3000 and len(pic["png"]) > 1000
    assert calls[0] < 40 * n, calls[0]
