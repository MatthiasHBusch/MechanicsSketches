# -*- coding: utf-8 -*-
"""Write the golden primitive lists of all cases in golden_cases.py.

Run ONLY to record the reference output of a known-good library version:

    python tests/make_golden.py

It (over)writes tests/golden/<function>.json. The files of version 1.4.0 were
written before the 1.2 parametrisation audit; regenerating them would hide
regressions, so add new cases instead (the script then only writes the files of
functions whose golden file does not exist yet, unless --force is given).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from golden_cases import CASES, compute  # noqa: E402


def _round(value):
    if isinstance(value, float):
        return float(f"{value:.12g}")
    if isinstance(value, list):
        return [_round(v) for v in value]
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    return value


def main(force=False):
    out_dir = os.path.join(HERE, "golden")
    os.makedirs(out_dir, exist_ok=True)
    for func_name, cases in CASES.items():
        path = os.path.join(out_dir, func_name + ".json")
        if os.path.exists(path) and not force:
            with open(path, encoding="utf-8") as f:
                stored = json.load(f)
            missing = [name for name, _ in cases if name not in stored]
            if not missing:
                continue
            for name, kwargs in cases:
                if name in missing:
                    stored[name] = _round(compute(func_name, kwargs))
            data = stored
        else:
            data = {name: _round(compute(func_name, kwargs)) for name, kwargs in cases}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=0, sort_keys=True)
            f.write("\n")
        print("wrote", path)


if __name__ == "__main__":
    main(force="--force" in sys.argv)
