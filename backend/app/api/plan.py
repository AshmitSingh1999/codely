"""The daily check-in, today's list and the month's plan."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..core import db
from ..core.clock import today
from ..study import planner

router = APIRouter()


class CheckIn(BaseModel):
    hours: float = Field(ge=0.5, le=14)


class Ids(BaseModel):
    ids: list[int]


class Item(BaseModel):
    kind: str
    ref: str
    done: bool = True


@router.get("/api/today")
def get_today():
    with db.session() as con:
        d = today()
        start, _ = planner.dates(con)
        first = max(d, start)
        out = planner.get_day(con, first)
        for i in out["items"]:
            if i["kind"] == "question" or i["kind"] == "review":
                q = db.one(con, "SELECT difficulty,topic,url FROM questions WHERE id=?", i["ref"])
                i.update(q or {})
        out.update(
            starts_in=max(0, (start - d).days),
            pace=planner.pace(con, d),
            due=len(planner._due(con, first)),
            proposal=planner.drop_proposal(con, first),
        )
        if out["hours"] is None:
            cal = planner.forecast(con, first)
            out["preview"] = next((x["items"] for x in cal["calendar"] + cal["later"]), [])
        return out


@router.post("/api/today/check-in")
def check_in(c: CheckIn):
    with db.session() as con:
        start, _ = planner.dates(con)
        planner.check_in(con, max(today(), start), c.hours)
    return get_today()


@router.post("/api/items/complete")
def complete(i: Item):
    if i.kind in ("question", "review"):
        raise HTTPException(400, "Log an attempt to complete this.")
    with db.session() as con:
        start, _ = planner.dates(con)
        (planner.complete if i.done else planner.uncomplete)(con, i.kind, i.ref, max(today(), start))
    return {"ok": True}


@router.get("/api/plan")
def plan():
    with db.session() as con:
        start, _ = planner.dates(con)
        d = max(today(), start)
        f = planner.forecast(con, d)
        return {
            **f,
            "today": d.isoformat(),
            "proposal": planner.drop_proposal(con, d),
            "pace": planner.pace(con, today()),
            "dropped": db.rows(con, "SELECT * FROM queue WHERE status='dropped' ORDER BY seq"),
        }


@router.post("/api/plan/drop")
def drop(x: Ids):
    with db.session() as con:
        planner.drop(con, x.ids)
    return plan()


@router.post("/api/plan/restore")
def restore(x: Ids):
    with db.session() as con:
        planner.restore(con, x.ids)
    return plan()
