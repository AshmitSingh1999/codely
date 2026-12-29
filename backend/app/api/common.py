"""Small helpers the endpoint modules share."""

from typing import Literal

from fastapi import HTTPException

from ..core import db
from ..study import catalog

Lang = Literal["python", "cpp"]


def missing(what):
    raise HTTPException(404, f"{what} not found")


def known(qid):
    """The question, or a 404."""
    with db.session() as con:
        return catalog.question(con, qid) or missing("Question")


def note_body(con, kind, ref):
    r = db.one(con, "SELECT body FROM notes WHERE kind=? AND ref=?", kind, ref)
    return r["body"] if r else ""
