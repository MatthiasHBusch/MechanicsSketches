"""Serialisable functions of one variable ``t`` (pure Python, no Qt).

Some element parameters describe a *shape along the element* rather than a
single number, e.g. the load profile ``distribution`` of
``add_distributed_load`` or the bending line of ``add_deflected_beam``.
Python code may pass any callable ``f(t)``, but a sketch is stored as JSON and
edited by the GUI and by an LLM agent, so these parameters also accept three
serialisable forms (parameter kind ``"expr"`` in the registry):

* a number ``c``                 -> the constant function ``f(t) = c``
* a list ``[v0, v1, ..., vn]``   -> piecewise linear through the equally spaced
  points ``(k/n, vk)``; ``[a, b]`` is the straight line from ``a`` to ``b``
* a string such as ``"1 - t"`` or ``"0.5*sin(pi*t)"`` -> evaluated by a small
  safe evaluator (see :func:`compile_expr`)

``t`` runs from 0 (start of the element) to 1 (end of the element).

A callable is converted by :func:`to_serialisable`: it is sampled at 101
equally spaced points; a constant becomes a number, a straight line becomes
``[a, b]``, anything else a list of 101 samples (piecewise linear, visually
identical to the callable for any smooth function).

Example:
    >>> f = as_function("0.5*sin(pi*t)")
    >>> round(f(0.5), 3)
    0.5
    >>> to_serialisable(lambda t: 2 * t - 1)
    [-1.0, 1.0]
"""

import ast
import difflib
import math
import operator

__all__ = ["compile_expr", "as_function", "to_serialisable", "validate_expr",
           "EXPR_FUNCTIONS", "EXPR_CONSTANTS", "SAMPLES"]

#: Number of samples used to store an arbitrary callable.
SAMPLES = 101

#: Functions allowed in a string expression.
EXPR_FUNCTIONS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan, "atan2": math.atan2,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh,
    "exp": math.exp, "log": math.log, "log10": math.log10, "sqrt": math.sqrt,
    "abs": abs, "min": min, "max": max, "floor": math.floor, "ceil": math.ceil,
    "sign": lambda x: (x > 0) - (x < 0),
}

#: Named constants allowed in a string expression (besides the variable ``t``).
EXPR_CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}

_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod}
_UNOPS = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_MAX_LENGTH = 500


class Expression:
    """A compiled, safe expression in ``t`` (callable ``f(t) -> float``).

    Created by :func:`compile_expr`; ``str(expr)`` / ``expr.source`` returns
    the original text, which is what gets stored in a sketch file.
    """

    def __init__(self, source, tree):
        self.source = source
        self._tree = tree

    def __call__(self, t):
        return float(_eval(self._tree, float(t)))

    def __repr__(self):
        return f"Expression({self.source!r})"

    def __str__(self):
        return self.source


def _eval(node, t):
    if isinstance(node, ast.Expression):
        return _eval(node.body, t)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return t if node.id == "t" else EXPR_CONSTANTS[node.id]
    if isinstance(node, ast.BinOp):
        value = _BINOPS[type(node.op)](_eval(node.left, t), _eval(node.right, t))
        if isinstance(value, complex):
            raise ValueError("a negative number cannot be raised to a fractional power")
        return value
    if isinstance(node, ast.UnaryOp):
        return _UNOPS[type(node.op)](_eval(node.operand, t))
    if isinstance(node, ast.Call):
        return EXPR_FUNCTIONS[node.func.id](*[_eval(a, t) for a in node.args])
    raise ValueError(f"unsupported syntax: {ast.dump(node)}")  # pragma: no cover


def _check(node, source):
    """Raise ValueError if the AST contains anything outside the whitelist."""
    allowed_names = ["t"] + sorted(EXPR_CONSTANTS)
    called = {id(sub.func) for sub in ast.walk(node) if isinstance(sub, ast.Call)}
    for sub in ast.walk(node):
        if isinstance(sub, (ast.Expression, ast.Load)) or type(sub) in _BINOPS or type(sub) in _UNOPS:
            continue
        if isinstance(sub, (ast.BinOp, ast.UnaryOp)):
            op = sub.op
            if type(op) not in _BINOPS and type(op) not in _UNOPS:
                raise ValueError(f"expression {source!r}: operator {type(op).__name__} is not "
                                 f"allowed (allowed: + - * / ** % and unary minus)")
            continue
        if isinstance(sub, ast.Constant):
            if isinstance(sub.value, bool) or not isinstance(sub.value, (int, float)):
                raise ValueError(f"expression {source!r}: only numbers are allowed as "
                                 f"constants, not {sub.value!r}")
            continue
        if isinstance(sub, ast.Name):
            if sub.id in EXPR_FUNCTIONS and id(sub) in called:
                continue  # checked at the Call node
            if sub.id in EXPR_FUNCTIONS:
                raise ValueError(f"expression {source!r}: {sub.id!r} is a function; call it, "
                                 f"e.g. {sub.id}(t)")
            if sub.id not in allowed_names:
                close = difflib.get_close_matches(sub.id, allowed_names + sorted(EXPR_FUNCTIONS), 1)
                hint = f" (did you mean {close[0]!r}?)" if close else ""
                raise ValueError(f"expression {source!r}: unknown name {sub.id!r}{hint}; the only "
                                 f"variable is 't', constants: {', '.join(sorted(EXPR_CONSTANTS))}")
            continue
        if isinstance(sub, ast.Call):
            if not isinstance(sub.func, ast.Name) or sub.func.id not in EXPR_FUNCTIONS:
                fname = sub.func.id if isinstance(sub.func, ast.Name) else ast.dump(sub.func)
                close = difflib.get_close_matches(str(fname), sorted(EXPR_FUNCTIONS), 1)
                hint = f" (did you mean {close[0]!r}?)" if close else ""
                raise ValueError(f"expression {source!r}: unknown function {fname!r}{hint}; "
                                 f"allowed: {', '.join(sorted(EXPR_FUNCTIONS))}")
            if sub.keywords:
                raise ValueError(f"expression {source!r}: keyword arguments are not allowed")
            continue
        raise ValueError(f"expression {source!r}: {type(sub).__name__} is not allowed; use "
                         f"numbers, t, + - * / ** and the functions "
                         f"{', '.join(sorted(EXPR_FUNCTIONS))}")


def compile_expr(source):
    """Compile a string expression in ``t`` with a safe whitelist evaluator.

    Allowed: numbers, the variable ``t``, the constants ``pi``, ``e``, ``tau``,
    the operators ``+ - * / ** %``, unary minus, parentheses and the functions
    in :data:`EXPR_FUNCTIONS` (``sin cos tan asin acos atan atan2 sinh cosh
    tanh exp log log10 sqrt abs min max floor ceil sign``). Nothing else
    (no attribute access, no other names or calls, no subscripts) is accepted,
    so the expression cannot run arbitrary code.

    Args:
        source: The expression text, e.g. ``"1 - t"`` or ``"sin(pi*t)"``
            (at most 500 characters).

    Returns:
        An :class:`Expression`, callable as ``f(t) -> float``.

    Raises:
        ValueError: Syntax error or a construct outside the whitelist; the
            message names the offending part and the nearest allowed name.
            The expression is also evaluated at t = 0, 0.5 and 1, so domain
            errors such as ``"log(t)"`` are reported here.

    Example:
        >>> compile_expr("1 - t")(0.25)
        0.75
    """
    if not isinstance(source, str):
        raise ValueError(f"expression must be a string, got {type(source).__name__}")
    text = source.strip()
    if not text:
        raise ValueError("expression is empty")
    if len(text) > _MAX_LENGTH:
        raise ValueError(f"expression is longer than {_MAX_LENGTH} characters")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"expression {text!r}: syntax error at column {exc.offset}: {exc.msg}") from None
    _check(tree, text)
    expr = Expression(text, tree)
    for t in (0.0, 0.5, 1.0):
        try:
            value = expr(t)
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
            raise ValueError(f"expression {text!r} cannot be evaluated at t={t}: {exc}") from None
        if not math.isfinite(value):
            raise ValueError(f"expression {text!r} is not finite at t={t}")
    return expr


def _piecewise_linear(values):
    vals = [float(v) for v in values]
    n = len(vals) - 1

    def f(t):
        if n == 0:
            return vals[0]
        x = min(max(float(t), 0.0), 1.0) * n
        k = min(int(x), n - 1)
        return vals[k] + (vals[k + 1] - vals[k]) * (x - k)

    f.values = vals
    return f


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_expr(value, name="distribution", allow_none=True):
    """Check that ``value`` is a valid serialisable function of ``t``.

    Args:
        value: A number, a list of at least one number, a string expression,
            a callable, or None (if ``allow_none``).
        name: Parameter name used in the error message.
        allow_none: Whether None is acceptable (it means "element default").

    Returns:
        None if the value is valid.

    Raises:
        ValueError: Describes what is wrong and which forms are accepted.

    Example:
        >>> validate_expr([0, 1, 0.5])
    """
    if value is None:
        if allow_none:
            return
        raise ValueError(f"{name}: None is not allowed")
    if callable(value) or _is_number(value):
        if _is_number(value) and not math.isfinite(value):
            raise ValueError(f"{name}: {value!r} is not a finite number")
        return
    if isinstance(value, (list, tuple)):
        if not value:
            raise ValueError(f"{name}: the list of sample values is empty")
        bad = [v for v in value if not _is_number(v) or not math.isfinite(v)]
        if bad:
            raise ValueError(f"{name}: list entries must be finite numbers, got {bad[0]!r}")
        return
    if isinstance(value, str):
        compile_expr(value)
        return
    raise ValueError(f"{name}: expected a number, a list of numbers (piecewise linear over "
                     f"t in [0, 1]), an expression string in t such as '1 - t', or a "
                     f"callable; got {type(value).__name__}")


def as_function(value, default=None):
    """Turn a number / list / expression string / callable into ``f(t)``.

    Args:
        value: See the module docstring. None returns ``default``.
        default: Callable returned for None (default None).

    Returns:
        A callable ``f(t) -> float`` (the callable itself if one was given).

    Raises:
        ValueError: If the value has none of the accepted forms.

    Example:
        >>> as_function([0, 2])(0.25)
        0.5
    """
    if value is None:
        return default
    if callable(value):
        return value
    validate_expr(value, allow_none=False)
    if _is_number(value):
        c = float(value)
        return lambda t: c
    if isinstance(value, (list, tuple)):
        return _piecewise_linear(value)
    return compile_expr(value)


def _short(x):
    return float(f"{x:.12g}")


def to_serialisable(value, samples=SAMPLES):
    """Return the JSON-serialisable form of a function-of-t parameter.

    Numbers, lists and strings are returned unchanged (tuples become lists,
    strings are validated); an :class:`Expression` returns its source text.
    Any other callable is sampled at ``samples`` equally spaced points of
    t in [0, 1]: a constant function becomes a number, a straight line a
    two-element list ``[f(0), f(1)]``, anything else the full list of samples
    (piecewise linear between them). The sampled form reproduces the drawing
    of every element (deviation about 1e-4 of the amplitude for smooth
    functions such as sin(pi*t), i.e. invisible), but the Python source of a
    lambda is not kept.

    Args:
        value: None, a number, list, string or callable.
        samples: Number of samples for a general callable (default 101).

    Returns:
        None, float, list of floats, or str.

    Raises:
        ValueError: If the value is not a valid function-of-t parameter, or
            the callable raises / returns a non-finite value.

    Example:
        >>> to_serialisable(lambda t: 0.5)
        0.5
    """
    if value is None:
        return None
    if isinstance(value, str):
        compile_expr(value)
        return value
    if isinstance(value, Expression):
        return value.source
    if _is_number(value):
        return value
    if isinstance(value, (list, tuple)):
        validate_expr(value)
        return list(value)
    if hasattr(value, "values") and callable(value):  # our own piecewise-linear function
        return list(value.values)
    if not callable(value):
        validate_expr(value)
    try:
        ys = [float(value(k / (samples - 1))) for k in range(samples)]
    except Exception as exc:  # noqa: BLE001 - report any failure of user code
        raise ValueError(f"the function could not be sampled on t in [0, 1]: {exc}") from exc
    if not all(math.isfinite(y) for y in ys):
        raise ValueError("the function returns non-finite values on t in [0, 1]")
    scale = max(1.0, max(abs(y) for y in ys))
    tol = 1e-9 * scale
    if all(abs(y - ys[0]) <= tol for y in ys):
        return _short(ys[0])
    a, b = ys[0], ys[-1]
    if all(abs(y - (a + (b - a) * k / (samples - 1))) <= tol for k, y in enumerate(ys)):
        return [_short(a), _short(b)]
    return [_short(y) for y in ys]
