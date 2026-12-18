"""Sketch <-> Python script: export, import and running code against a document.

Pure Python (no Qt).

* :func:`to_python` writes a readable script that rebuilds a sketch with the
  public API (``add_*`` for elements with only their non-default parameters,
  ``make_*`` + ``add_to_sketch`` for primitives, ``make_group`` blocks for
  plain groups) and ends with ``render(sketch, "<name>.pdf")``.
* :func:`from_python` runs a script and returns the sketch it builds.
* :func:`run_script` runs code against a :class:`SketchDocument`: the code
  edits a working copy (``sketch``, also reachable as ``doc``), and on success
  the result replaces the document content as ONE undo step.

``from_python(to_python(s))`` reproduces ``s`` up to ids (numbers are written
with 12 significant digits; automatic component names follow their parameters).

Security: running a script is ordinary Python ``exec`` of the user's (or the
agent's) own code with full access to the computer - it is NOT a sandbox.
Only run code you would also run from a terminal.

Time limit: :func:`run_script` and :func:`from_python` take ``timeout``
(seconds). A script still running then is stopped with :class:`ScriptTimeout`
raised inside it (it can stop Python code - an endless loop - but not a call
that blocks inside the operating system, e.g. ``time.sleep``) and nothing
changes. The editor runs scripts on its window's thread, so without a limit an
endless loop would freeze the window for good.

Example:
    >>> from MechanicsSketches.document import SketchDocument
    >>> doc = SketchDocument(name="Balken")
    >>> _ = doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": 13.5})
    >>> code = to_python(doc)
    >>> "add_beam(sketch, ax=0, ay=0, bx=300, by=0, scale_factor=13.5)" in code
    True
    >>> from_python(code)["objects"][0]["c_type"]
    'beam'
"""

import contextlib
import copy
import ctypes
import json
import math
import os
import re
import sys
import threading
import traceback

from . import base as _base
from . import registry as _registry

__all__ = ["to_python", "from_python", "run_script", "ScriptError", "ScriptTimeout", "format_value"]


class ScriptError(ValueError):
    """A script failed or did not build a sketch.

    Attributes:
        lineno: Line number in the script (1-based) or None.
        line: The source line or "".
        error: Exception type name of the original error ("" for "no sketch",
            "Timeout" for a script stopped by its time limit).
    """

    def __init__(self, message, lineno=None, line="", error=""):
        self.lineno, self.line, self.error = lineno, line, error
        super().__init__(message)


class ScriptTimeout(BaseException):
    """Raised inside a script that is still running when its time limit is over.

    A BaseException, so that ``except Exception`` in the script does not swallow it
    (it is raised again every half second until the script has ended)."""


def _async_exc_functions():
    """(set, clear) wrappers of the C API PyThreadState_SetAsyncExc (GIL held while called)."""
    api = ("PyThreadState_SetAsyncExc", ctypes.pythonapi)
    set_exc = ctypes.PYFUNCTYPE(ctypes.c_int, ctypes.c_ulong, ctypes.py_object)(api)
    clear_exc = ctypes.PYFUNCTYPE(ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p)(api)
    return set_exc, clear_exc


@contextlib.contextmanager
def _time_limit(seconds):
    """Raise :class:`ScriptTimeout` in this thread if the block runs longer than ``seconds``."""
    if not seconds:
        yield
        return
    set_exc, clear_exc = _async_exc_functions()
    tid = threading.get_ident()
    lock = threading.Lock()
    done = threading.Event()
    state = {"running": True, "fired": False}

    def watchdog():
        if done.wait(seconds):
            return
        while True:
            with lock:
                if not state["running"]:
                    return
                state["fired"] = True
                set_exc(tid, ScriptTimeout)
            if done.wait(0.5):
                return

    thread = threading.Thread(target=watchdog, name="MechanicsSketches script time limit", daemon=True)
    thread.start()
    try:
        yield
    finally:
        with lock:
            state["running"] = False
        done.set()
        if state["fired"]:
            clear_exc(tid, None)      # one set but not raised yet must never hit the caller later


# =============================================================================
# Formatting
# =============================================================================

def _float_text(v):
    if v == 0:
        return "0.0"
    if math.isinf(v) or math.isnan(v):
        return f"float({str(v)!r})"
    s = f"{v:.12g}"
    if "e" not in s and "." not in s:
        s += ".0"
    return s


def _str_text(s):
    if "\\" in s and '"' not in s and not s.endswith("\\") and "\n" not in s and "\r" not in s:
        return f'r"{s}"'
    return json.dumps(s, ensure_ascii=False)


def format_value(v):
    """Python source text for a parameter value (short, stable, valid Python).

    Floats get at most 12 significant digits and always a decimal point or
    exponent (``30.0``, ``0.3``, ``1e-05``); ints stay ints; strings with a
    backslash are written as raw strings (``r"$\\sigma$"``); tuples are
    written as lists except (x, y) point tuples.

    Example:
        >>> format_value(0.1 + 0.2), format_value(30), format_value(r"$\\tau$")
        ('0.3', '30', 'r"$\\\\tau$"')
    """
    if v is None or isinstance(v, bool):
        return repr(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return _float_text(v)
    if isinstance(v, str):
        return _str_text(v)
    if isinstance(v, tuple) and len(v) == 2 and all(isinstance(c, (int, float)) for c in v):
        return f"({format_value(v[0])}, {format_value(v[1])})"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(format_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{format_value(k)}: {format_value(x)}" for k, x in v.items()) + "}"
    raise ValueError(f"cannot write {type(v).__name__} values as Python source: {v!r:.60}")


def _norm(v):
    return json.loads(json.dumps(v))


def _is_default(value, default):
    a, b = _norm(value), _norm(default)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) \
            and not isinstance(b, bool):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    return a == b


def _call(func, args, indent, width=96):
    """``func(arg, arg, ...)`` wrapped to ``width`` columns."""
    one = f"{func}({', '.join(args)})"
    if len(indent) + len(one) <= width:
        return indent + one
    lines, cur = [], indent + func + "("
    pad = " " * len(cur)
    for i, a in enumerate(args):
        piece = a + ("," if i < len(args) - 1 else ")")
        if len(cur) + len(piece) + 1 > width and cur.strip() not in (func + "(",):
            lines.append(cur.rstrip())
            cur = pad
        cur += piece + " "
    lines.append(cur.rstrip())
    return "\n".join(lines)


# =============================================================================
# to_python
# =============================================================================

def _default_name(c_type, params):
    """registry.default_name, cached (see document.cached_default_name)."""
    from .document import cached_default_name
    return cached_default_name(c_type, params)


def _component_code(obj, target, indent):
    spec = _registry.get_spec(obj["c_type"])
    params = _registry.get_params(obj)
    anchors = {n for pair in spec.anchors for n in pair}
    args = [target]
    for p in spec.params:
        v = params[p.name]
        if p.name in anchors or p.required or not _is_default(v, p.default):
            args.append(f"{p.name}={format_value(v)}")
    name = obj.get("name", "")
    if name and name != _default_name(spec.name, params):
        args.append(f"name={format_value(name)}")
    lines = [_call(spec.add_name, args, indent)]
    unknown = [k for k in (obj.get("c_params") or {}) if k not in spec.param_names]
    if unknown:
        lines.insert(0, f"{indent}# parameters unknown to this version were dropped: "
                        f"{', '.join(unknown)}")
    return lines


def _primitive_expr(obj):
    """Expression (not statement) that recreates a primitive dict."""
    t = obj["type"]
    spec = _registry.get_spec(t)
    params = _registry.get_params(obj)
    args = []
    for p in spec.params:
        v = params[p.name]
        arg = p.arg or p.name
        if p.required:
            args.append(format_value(v))
        elif not _is_default(v, p.default):
            args.append(f"{arg}={format_value(v)}")
    expr = f"{spec.make_name}({', '.join(args)})"
    known = set(spec.param_names) | {"type", "id"} | ({"x", "y"} if t == "line" else set())
    extras = {k: v for k, v in obj.items() if k not in known}
    if extras:
        expr = "{**" + expr + ", " + ", ".join(f"{format_value(k)}: {format_value(v)}"
                                                for k, v in extras.items()) + "}"
    return expr


def _text_as_add_text(obj, target, indent):
    """add_text(...) for text primitives that add_text can produce, else None."""
    if (obj.get("l", 10) != 10 or obj.get("color", "black") != "black" or
            obj.get("ha", "center") != "center" or obj.get("va", "center") != "center" or
            obj.get("render_mode") is not None or
            set(obj) - {"type", "x", "y", "text", "fontsize", "l", "color", "ha", "va", "rotation",
                        "render_mode", "name", "id"}):
        return None
    args = [target, format_value(obj["x"]), format_value(obj["y"]), format_value(obj["text"]),
            f"fontsize={format_value(obj.get('fontsize', 75))}"]
    if obj.get("rotation", 0.0) not in (0, 0.0):
        args.append(f"rotation={format_value(obj['rotation'])}")
    if obj.get("name"):
        args.append(f"name={format_value(obj['name'])}")
    return [_call("add_text", args, indent)]


class _Writer:
    def __init__(self):
        self.lines = []
        self.groups = 0

    def objects(self, objects, target, indent=""):
        for obj in objects:
            self.object(obj, target, indent)

    def object(self, obj, target, indent):
        kind = _registry.object_kind(obj)
        if kind == "component":
            self.lines.extend(_component_code(obj, target, indent))
        elif kind == "primitive":
            text = _text_as_add_text(obj, target, indent) if obj["type"] == "text" else None
            self.lines.extend(text or [_call("add_to_sketch", [target, _primitive_expr(obj)],
                                             indent)])
        elif obj.get("type") == "group":
            self.groups += 1
            var = f"group{self.groups}"
            head = f"make_group([], {format_value(obj.get('name', 'Group'))})"
            extras = {k: v for k, v in obj.items() if k not in ("type", "name", "objects", "id")}
            if extras:
                head = "{**" + head + ", " + ", ".join(
                    f"{format_value(k)}: {format_value(v)}" for k, v in extras.items()) + "}"
            self.lines.append(f"{indent}# group {obj.get('name', '')}")
            self.lines.append(f"{indent}{var} = {head}")
            self.objects(obj.get("objects", []), var, indent)
            self.lines.append(f"{indent}add_to_sketch({target}, {var})")
        else:
            self.lines.append(f"{indent}# skipped an object of unknown type {obj.get('type')!r}")


def _sketch_of(document_or_sketch):
    if hasattr(document_or_sketch, "to_sketch"):
        doc = document_or_sketch       # read only: no deep copy of the whole sketch
        return {"name": doc.name, "parameters": doc.parameters, "objects": doc.objects()}
    if isinstance(document_or_sketch, dict) and isinstance(document_or_sketch.get("objects"), list):
        return document_or_sketch
    raise TypeError("to_python: expected a SketchDocument or a sketch dict")


def _file_stem(name):
    stem = re.sub(r"[^\w\-]+", "_", name.strip(), flags=re.UNICODE).strip("_").lower()
    return stem or "sketch"


def to_python(document_or_sketch, output=None):
    """Write a Python script that rebuilds the sketch with the public API.

    Args:
        document_or_sketch: A SketchDocument or a sketch dict.
        output: File name passed to the final ``render`` call; default
            ``"<sketch name>.pdf"`` (sanitised).

    Returns:
        The script as a string (``from MechanicsSketches import *`` ...
        ``render(sketch, "<name>.pdf")``). Ids are not written.

    Raises:
        TypeError: If the argument is neither a document nor a sketch.
        ValueError: If a value cannot be written as Python source.

    Example:
        >>> s = _base.create_sketch("Test")
        >>> _ = _base.add_to_sketch(s, _base.make_line(0, 0, 10, 0))
        >>> print(to_python(s).splitlines()[-3])
        add_to_sketch(sketch, make_line(0.0, 0.0, 10.0, 0.0))
    """
    sketch = _sketch_of(document_or_sketch)
    name = sketch.get("name", "Sketch")
    output = output or _file_stem(name) + ".pdf"
    from . import __version__
    lines = [f'"""Sketch {name!r} - generated by MechanicsSketches {__version__}."""',
             "from MechanicsSketches import *", ""]
    params = sketch.get("parameters") or {}
    if params:
        lines.append(f"sketch = create_sketch({format_value(name)}, "
                     f"parameters={format_value(params)})")
    else:
        lines.append(f"sketch = create_sketch({format_value(name)})")
    lines.append("")
    w = _Writer()
    w.objects(sketch.get("objects", []), "sketch")
    lines.extend(w.lines)
    lines += ["", f"render(sketch, {format_value(output)})"]
    return "\n".join(lines) + "\n"


# =============================================================================
# Executing scripts
# =============================================================================

_CREATE_SKETCH = _base.create_sketch      # the original (base.create_sketch is patched while running)


class _Capture:
    """Neutralises render/mpl_render/save_sketch and records the sketches."""

    PATCHES = (("", "render"), ("", "mpl_render"), ("", "save_sketch"), ("", "create_sketch"),
               ("qt_renderer", "render"), ("renderer", "mpl_render"), ("base", "save_sketch"),
               ("base", "create_sketch"))

    def __init__(self):
        self.rendered = []
        self.created = []
        self._saved = []

    def _record(self, *args, **kwargs):
        sk = args[0] if args else kwargs.get("sketch")
        if isinstance(sk, dict):
            self.rendered.append(sk)

    def _create(self, *args, **kwargs):
        sk = _CREATE_SKETCH(*args, **kwargs)
        self.created.append(sk)
        return sk

    def __enter__(self):
        pkg = sys.modules[__package__]
        self._path = list(sys.path)
        self._cwd = os.getcwd()
        for mod_name, attr in self.PATCHES:
            mod = pkg if not mod_name else sys.modules.get(f"{__package__}.{mod_name}")
            if mod is None or not hasattr(mod, attr):
                continue
            self._saved.append((mod, attr, getattr(mod, attr)))
            setattr(mod, attr, self._create if attr == "create_sketch" else self._record)
        return self

    def __exit__(self, *exc):
        for mod, attr, value in reversed(self._saved):
            setattr(mod, attr, value)
        sys.path[:] = self._path
        if os.getcwd() != self._cwd:
            os.chdir(self._cwd)
        return False


def _library_namespace():
    """The names ``from MechanicsSketches import *`` provides."""
    pkg = sys.modules[__package__]
    return {k: v for k, v in vars(pkg).items() if not k.startswith("_")}


def _script_error(exc, filename, code):
    src = code.splitlines()
    if isinstance(exc, SyntaxError) and exc.filename == filename:
        lineno = exc.lineno
        line = (exc.text or "").rstrip("\n")
        return ScriptError(f"{filename}, line {lineno}: SyntaxError: {exc.msg}\n    {line.strip()}",
                           lineno, line, "SyntaxError")
    lineno = None
    for frame, ln in traceback.walk_tb(exc.__traceback__):
        if frame.f_code.co_filename == filename:
            lineno = ln
    line = src[lineno - 1] if lineno and lineno <= len(src) else ""
    where = f"{filename}, line {lineno}" if lineno else filename
    text = f"{where}: {type(exc).__name__}: {exc}"
    if line:
        text += f"\n    {line.strip()}"
    return ScriptError(text, lineno, line, type(exc).__name__)


def _execute(code, namespace, filename, timeout=None):
    try:
        compiled = compile(code, filename, "exec")
    except SyntaxError as exc:
        raise _script_error(exc, filename, code) from None
    try:
        with _time_limit(timeout):
            exec(compiled, namespace)  # noqa: S102 - documented: this is NOT a sandbox
    except ScriptTimeout as exc:
        lineno = None
        for frame, ln in traceback.walk_tb(exc.__traceback__):
            if frame.f_code.co_filename == filename:
                lineno = ln
        src = code.splitlines()
        line = src[lineno - 1] if lineno and lineno <= len(src) else ""
        where = f"{filename}, line {lineno}" if lineno else filename
        raise ScriptError(f"{where}: the script ran longer than {timeout:g} s and was stopped "
                          f"(an endless loop?); nothing was changed", lineno, line,
                          "Timeout") from None
    except SystemExit as exc:
        if exc.code not in (None, 0):
            raise ScriptError(f"{filename}: the script called sys.exit({exc.code!r})",
                              error="SystemExit") from None
    except Exception as exc:  # noqa: BLE001 - reported with the script's line number
        raise _script_error(exc, filename, code) from exc


def _json_ready(sketch, filename):
    try:
        return json.loads(json.dumps(sketch))
    except (TypeError, ValueError) as exc:
        raise ScriptError(f"{filename}: the sketch contains values that cannot be stored "
                          f"(e.g. a function inside a plain dict): {exc}") from None


def from_python(code, filename="<sketch script>", timeout=None):
    """Run a sketch script and return the sketch it builds.

    The script runs with ``__name__ == "__main__"`` and ``__file__`` set to
    ``filename``. Calls of ``render``, ``mpl_render`` and ``save_sketch``
    (also through ``import MechanicsSketches as ms`` or
    ``from MechanicsSketches.qt_renderer import render``) are neutralised -
    no file is written. ``sys.path`` and the working directory are restored
    afterwards. The result is the sketch passed to the last ``render`` call,
    else the variable ``sketch``, else the only sketch the script created.

    This is ordinary ``exec`` of trusted code, NOT a sandbox.

    Args:
        code: Python source.
        filename: Name used in error messages and as ``__file__``.
        timeout: Seconds after which a still running script is stopped
            (ScriptError, error "Timeout"); None: no limit.

    Returns:
        The sketch dict (JSON-normalised: tuples become lists).

    Raises:
        ScriptError: With the script's line number for errors raised by the
            script, or if no sketch can be identified.

    Example:
        >>> from_python("from MechanicsSketches import *\\nsketch = create_sketch('A')\\n"
        ...             "add_hinge(sketch, 1, 2)")["objects"][0]["c_params"]["cx"]
        1
    """
    with _Capture() as cap:
        # the library API is pre-imported (snippets without an import line work too)
        ns = _library_namespace()
        ns.update(__name__="__main__", __file__=filename, __builtins__=__builtins__)
        _execute(code, ns, filename, timeout)
    candidates = []
    if cap.rendered:
        candidates = [cap.rendered[-1]]
    elif isinstance(ns.get("sketch"), dict) and isinstance(ns["sketch"].get("objects"), list):
        candidates = [ns["sketch"]]
    elif len(cap.created) == 1:
        candidates = cap.created
    if not candidates:
        raise ScriptError(f"{filename}: no sketch found - the script created {len(cap.created)} "
                          f"sketch(es) and rendered none; call render(sketch, ...) or name the "
                          f"sketch variable 'sketch'")
    return _json_ready(candidates[0], filename)


def _signature(obj):
    """What must agree for an id to be carried over: component type, group, primitive type."""
    if not isinstance(obj, dict):
        return None
    kind = _registry.object_kind(obj)
    if kind in ("component", "unknown_component"):
        return ("component", obj.get("c_type"))
    if obj.get("type") == "group":
        return ("group",)
    return ("primitive", obj.get("type"))


def _carry_ids(new_objects, old_objects):
    """Give id-less new objects the ids of the old objects they line up with.

    The type sequences of both lists are aligned (difflib); objects in equal
    runs inherit the old id, plain groups recursively. Objects that already
    have an id are left alone. Works in place.
    """
    import difflib
    a = [_signature(o) for o in old_objects]
    b = [_signature(o) for o in new_objects]
    used = {o.get("id") for o in new_objects if isinstance(o, dict) and "id" in o}
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            continue
        for k in range(i2 - i1):
            old, new = old_objects[i1 + k], new_objects[j1 + k]
            oid = old.get("id")
            if "id" in new or not oid or oid in used:
                continue
            new["id"] = oid
            used.add(oid)
            if new.get("type") == "group" and _registry.object_kind(new) != "component":
                _carry_ids(new.get("objects", []), old.get("objects", []))


def run_script(document, code, author="script", label="Run script", filename="<script>",
               expect_revision=None, timeout=None):
    """Run code against a document; on success its result replaces the content (one undo step).

    The code sees the library API (as after ``from MechanicsSketches import
    *``), ``math``, ``registry``, ``sketch`` - a working copy of the current
    sketch dict with ids - and ``doc`` - a SketchDocument wrapping that same
    working copy (so ``doc.find(type="force")``, ``doc.update("e7", {...})``
    and ``add_force(sketch, ...)`` can be mixed; after a ``doc`` operation
    re-read ``sketch["objects"]`` instead of keeping an old list reference).
    ``render``/``save_sketch`` calls are neutralised. If the script rebinds
    ``sketch`` to another sketch dict, that one is used; its objects without
    ids take over the ids of the current objects they line up with (same
    sequence of types), so running an edited :func:`to_python` script keeps
    the ids of the objects it did not change.

    Ids of objects that survive (the dict carrying the id is still in the
    result) are preserved, unchanged objects keep their identity, components
    whose ``c_params`` were edited directly are regenerated, new objects get
    new ids. Components the script created or changed must have valid
    parameters (``registry.validate_params``), as for ``update`` operations.
    On any error nothing changes.

    This is ordinary ``exec`` of trusted code, NOT a sandbox.

    Args:
        document: The SketchDocument to change.
        code: Python source.
        author: "script" (default), "agent" or "user".
        label: Undo label (default "Run script").
        filename: Name used in error messages.
        expect_revision: Optional optimistic-concurrency check (checked
            before and after running).
        timeout: Seconds after which a still running script is stopped
            (ScriptError, error "Timeout"; nothing changes); None: no limit.

    Returns:
        The :class:`~MechanicsSketches.document.ApplyResult` of the replace
        (``revision``, ``event`` with added/removed/changed ids).

    Raises:
        ScriptError: The script failed (message with line number) or left no
            valid sketch.
        ConflictError: The document changed (expect_revision mismatch).

    Example:
        >>> from MechanicsSketches.document import SketchDocument
        >>> doc = SketchDocument(); f = doc.add("force", {"cx": 10})
        >>> r = run_script(doc, "doc.update('e1', {'angle_deg': 90})\\n"
        ...                     "add_hinge(sketch, 0, 0)", author="agent")
        >>> doc.get(f)["c_params"]["angle_deg"], doc.ids()
        (90, ['e1', 'e2'])
    """
    from .document import SketchDocument, ConflictError
    if expect_revision is not None and expect_revision != document.revision:
        raise ConflictError(document.revision, expect_revision)
    working = document.to_sketch()
    temp = SketchDocument(working)
    temp._adopt_untracked = True       # objects appended by add_*(sketch, ...) are visible to doc.* at once
    with _Capture():
        ns = _library_namespace()          # inside: render & co. are the neutralised versions
        ns.update(__name__="__main__", __file__=filename, __builtins__=__builtins__, math=math,
                  registry=_registry, sketch=temp.sketch, doc=temp)
        _execute(code, ns, filename, timeout)
    result = ns.get("sketch")
    if not (isinstance(result, dict) and isinstance(result.get("objects"), list)):
        raise ScriptError(f"{filename}: after the script 'sketch' is not a sketch dict any more "
                          f"(got {type(result).__name__})")
    result = _json_ready(result, filename)
    if ns.get("sketch") is not temp.sketch:
        # The script built a new sketch (e.g. an edited to_python() script, which
        # starts with create_sketch): its objects carry no ids. Objects that
        # line up with the current ones (same order of types) take over their
        # ids, so unchanged objects stay unchanged and selections survive.
        _carry_ids(result["objects"], document.objects())
    _check_components(result["objects"], document, filename, code)
    return document.apply([{"op": "replace", "sketch": result}], label=label, author=author,
                          expect_revision=expect_revision)


def _check_components(objects, document, filename, code=""):
    """Raise ScriptError if a component the script created or whose c_params it
    changed has invalid parameters (as an ``update`` operation would refuse
    them, e.g. a negative scale_factor). Components the script left as they
    were are not checked: an old file may hold values the checks would refuse.
    The error names the first source line that calls the element's add_/make_
    function with the offending parameter, if there is one."""
    problems = []

    def walk(objs):
        for o in objs:
            if not isinstance(o, dict):
                continue
            if _registry.object_kind(o) == "component":
                oid = o.get("id")
                old = document.get(oid) if oid and document.has(oid) else None
                if (old is None or old.get("c_type") != o.get("c_type")
                        or old.get("c_params") != o.get("c_params")):
                    try:
                        _registry.validate_params(o["c_type"], o.get("c_params") or {}, partial=True)
                    except ValueError as exc:
                        problems.append((o, str(exc)))
            elif o.get("type") == "group":
                walk(o.get("objects") or [])

    walk(objects)
    if not problems:
        return
    obj, first = problems[0]
    lineno, line = None, ""
    try:
        spec = _registry.get_spec(obj["c_type"])
        names = [n for n in (spec.add_name, spec.make_name) if n]
        bad = [p.name for p in spec.params if re.search(rf"\b{re.escape(p.name)}\b", first)]
        for k, text in enumerate(code.splitlines(), 1):
            if any(f"{n}(" in text for n in names) and any(f"{b}=" in text for b in bad):
                lineno, line = k, text.strip()
                break
    except KeyError:
        pass
    texts = [f"{o.get('name') or o['c_type']}: {msg}" for o, msg in problems[:3]]
    more = f"\n(and {len(problems) - 3} more)" if len(problems) > 3 else ""
    where = f", line {lineno}" if lineno else ""
    raise ScriptError(f"{filename}{where}: invalid parameters, nothing was changed:\n"
                      + "\n".join(texts) + more, lineno=lineno, line=line, error="ValueError")
