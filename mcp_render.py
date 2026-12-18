"""Child process of the MCP server's ``ms_render``: draw a sketch without an editor window.

    python -m MechanicsSketches.mcp_render JOB.json

JOB.json (written by ``mcp_server``)::

    {"script": "<python>" | "file": "<path>",
     "outputs": [{"path": "<abs path .pdf/.svg/.png/.jpg>", "dpi": 300}],
     "picture": {"path": "<png to write>", "width": 1000} | null,
     "result": "<json file for the result>"}

The result file gets ``{"ok": true, "objects", "bounds", "outputs": [{"path",
"bytes"}], "picture": {"width", "height"}, "load_report"}`` or ``{"ok": false,
"error", "kind", "lineno"}``. It runs in its own process because it loads Qt
(offscreen) and executes the script; the MCP server itself never does either.
Labels are typeset as the editor typesets them (with its fallback when no LaTeX
is installed); nothing here needs LaTeX.
"""

import json
import os
import sys
import traceback


def _picture(sketch, bounds, path, width):
    """Render a PNG about ``width`` pixels wide; returns (width, height)."""
    from .qt_renderer import render
    span = (bounds[2] - bounds[0]) if bounds else 0
    dpi = 72.0 * width / (span * 1.1) if span > 0 else 150.0
    dpi = max(5.0, min(2400.0, dpi))
    render(sketch, path, dpi=dpi)
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QImage
    img = QImage(path)
    if img.width() > width:
        img = img.scaledToWidth(width, Qt.SmoothTransformation)
        img.save(path, "PNG")
    return img.width(), img.height()


def run(job):
    """Carry out a job dict; returns the result dict."""
    result = {"ok": False, "outputs": []}
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from . import codegen
    from .document import SketchDocument
    try:
        if job.get("file"):
            doc = SketchDocument.load(job["file"])
            sketch = doc.to_sketch()
            result["load_report"] = list(getattr(doc, "load_report", None) or [])[:50]
        else:
            sketch = codegen.from_python(job["script"], filename="<agent script>")
            doc = SketchDocument(sketch)
        if not doc.objects():
            raise ValueError("the sketch is empty: nothing to draw")
        bounds = doc.bounds()
        result["objects"] = len(doc.objects())
        result["name"] = doc.name
        result["bounds"] = [round(v, 2) for v in bounds] if bounds else None
        from .qt_renderer import render
        for out in job.get("outputs") or []:
            render(sketch, out["path"], dpi=int(out.get("dpi", 300)))
            result["outputs"].append({"path": out["path"], "bytes": os.path.getsize(out["path"])})
        pic = job.get("picture")
        if pic:
            w, h = _picture(sketch, bounds, pic["path"], int(pic.get("width", 1000)))
            result["picture"] = {"width": w, "height": h}
        result["ok"] = True
    except codegen.ScriptError as exc:
        result.update(error=str(exc), kind="script", lineno=exc.lineno)
    except Exception as exc:  # noqa: BLE001 - reported to the agent
        result.update(error=f"{type(exc).__name__}: {exc}", kind="render",
                      trace=traceback.format_exc()[-1500:])
    return result


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m MechanicsSketches.mcp_render JOB.json", file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as f:
        job = json.load(f)
    result = run(job)
    with open(job["result"], "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
