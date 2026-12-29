"""Reads the JSON files under content/ that the pipeline has checked."""

import json

from . import db


def load(kind, ref):
    """One content file, or None. `kind` is a folder: dsa, patterns or cards."""
    p = (db.CONTENT / kind / f"{ref}.json").resolve()
    if p.parent != (db.CONTENT / kind).resolve() or not p.exists():
        return None
    return json.loads(p.read_text())


def guide(qid):
    """A question's guide, only if it passed every check."""
    g = load("dsa", qid)
    return g if g and g["verified"] else None
