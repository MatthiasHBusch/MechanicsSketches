# -*- coding: utf-8 -*-
"""Backward compatibility: every existing make_* call draws exactly as in 1.4.0.

The reference primitive lists live in tests/golden/*.json (see make_golden.py);
the calls are defined in golden_cases.py. Floats are compared with a small
tolerance, everything else (keys, types of primitives, colours, layers,
linestyles, texts) exactly. Ids and display names are ignored.
"""
import json
import math
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from golden_cases import CASES, compute  # noqa: E402

GOLDEN_DIR = os.path.join(HERE, "golden")


def _diff(expected, actual, path="$"):
    """Return the first difference as a string, or None."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return None if expected is actual else f"{path}: {expected!r} != {actual!r}"
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-6):
            return None
        return f"{path}: {expected!r} != {actual!r}"
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return f"{path}: keys {sorted(expected)} != {sorted(actual)}"
        for key in expected:
            d = _diff(expected[key], actual[key], f"{path}.{key}")
            if d:
                return d
        return None
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return f"{path}: length {len(expected)} != {len(actual)}"
        for i, (e, a) in enumerate(zip(expected, actual)):
            d = _diff(e, a, f"{path}[{i}]")
            if d:
                return d
        return None
    return None if expected == actual else f"{path}: {expected!r} != {actual!r}"


_PARAMS = [(f, name, kwargs) for f, cases in CASES.items() for name, kwargs in cases]


@pytest.mark.parametrize("func_name,case,kwargs", _PARAMS,
                         ids=[f"{f}-{n}" for f, n, _ in _PARAMS])
def test_golden(func_name, case, kwargs):
    path = os.path.join(GOLDEN_DIR, func_name + ".json")
    with open(path, encoding="utf-8") as f:
        golden = json.load(f)
    assert case in golden, f"no golden output for {func_name}/{case}; run tests/make_golden.py"
    d = _diff(golden[case], compute(func_name, kwargs))
    assert d is None, f"{func_name}/{case} draws differently: {d}"
