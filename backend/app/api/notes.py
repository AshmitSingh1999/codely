"""Notes and editable maps."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..core import db
from ..core.clock import stamp
from ..study import maps
from .common import missing

router = APIRouter()


class Body(BaseModel):
    body: str = Field(max_length=200_000)


@router.get("/api/notes/{kind}")
def notes(kind: str):
    with db.session() as con:
        return {r["ref"]: r["body"] for r in db.rows(con, "SELECT ref,body FROM notes WHERE kind=?", kind)}


@router.put("/api/notes/{kind}/{ref:path}")
def save_note(kind: Literal["question", "pattern"], ref: str, b: Body):
    with db.session() as con:
        con.execute(
            """INSERT INTO notes VALUES(?,?,?,?) ON CONFLICT(kind,ref) DO UPDATE SET body=excluded.body,updated=excluded.updated""",
            (kind, ref, b.body, stamp()),
        )
    return {"ok": True}


@router.get("/api/canvas/{scope}/{ref}")
def canvas(scope: Literal["pattern", "topic"], ref: str):
    with db.session() as con:
        title, gen = maps.build(con, scope, ref)
        if title is None:
            missing(scope.title())
        r = db.one(con, "SELECT data FROM canvases WHERE id=?", f"{scope}/{ref}")
        return {"title": title, "groups": gen, "saved": json.loads(r["data"]) if r else None}


class Canvas(BaseModel):
    data: dict


@router.put("/api/canvas/{scope}/{ref}")
def save_canvas(scope: Literal["pattern", "topic"], ref: str, c: Canvas):
    blob = json.dumps(c.data)
    if len(blob) > 3_000_000:
        raise HTTPException(400, "This canvas is too large to save.")
    with db.session() as con:
        con.execute(
            "INSERT INTO canvases VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated=excluded.updated",
            (f"{scope}/{ref}", blob, stamp()),
        )
    return {"ok": True}


@router.delete("/api/canvas/{scope}/{ref}")
def reset_canvas(scope: Literal["pattern", "topic"], ref: str):
    with db.session() as con:
        con.execute("DELETE FROM canvases WHERE id=?", (f"{scope}/{ref}",))
    return {"ok": True}
