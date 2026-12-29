"""Decides whether two answers count as the same. The pipeline uses it too, so the app and the checks always agree."""

import json


def norm(v, mode):
    if mode in ("sorted", "sorted2") and isinstance(v, list):
        if mode == "sorted2":
            v = [sorted(x, key=repr) if isinstance(x, list) else x for x in v]
        return sorted(v, key=lambda x: json.dumps(x))
    return v


def close(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 1e-5
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(close, a, b))
    return type(a) is type(b) and a == b


def same(g, args, got, want):
    if g.get("check"):
        ns = {}
        exec(g["check"], ns)
        return ns["check"](args, got, want)
    m = g.get("compare", "exact")
    return close(norm(got, m), norm(want, m))


def matches(g, args, got, want):
    """`same`, but someone else's answer may have any shape at all."""
    try:
        return bool(same(g, args, got, want))
    except Exception:
        return False
