# -*- coding: utf-8 -*-
"""Every public function has a standalone docstring; module doctests pass."""
import doctest
import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import base, codegen, document, elements, expressions, registry  # noqa: E402

MODULES = [base, elements, registry, document, codegen, expressions]


def public_callables(module):
    for name, obj in vars(module).items():
        if name.startswith("_") or getattr(obj, "__module__", None) != module.__name__:
            continue
        if inspect.isfunction(obj) or inspect.isclass(obj):
            yield name, obj


@pytest.mark.parametrize("module", MODULES, ids=lambda m: m.__name__)
def test_public_functions_have_docstrings(module):
    missing = [n for n, o in public_callables(module) if not (o.__doc__ or "").strip()]
    assert not missing, f"{module.__name__}: no docstring for {missing}"


def test_element_docstrings_document_every_parameter():
    problems = []
    for name, func in public_callables(elements):
        if not (name.startswith("make_") or name.startswith("add_")) or not inspect.isfunction(func):
            continue
        doc = func.__doc__
        for p in inspect.signature(func).parameters:
            if p not in doc:
                problems.append(f"{name}: parameter {p!r} undocumented")
        for section in ("Args:", "Returns:"):
            if section not in doc:
                problems.append(f"{name}: no {section} section")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("module", [registry, document, codegen, expressions],
                         ids=lambda m: m.__name__)
def test_doctests(module):
    result = doctest.testmod(module, optionflags=doctest.ELLIPSIS)
    assert result.failed == 0
