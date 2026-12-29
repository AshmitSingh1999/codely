"""Setup and settings."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..core import db
from ..study import planner
from ..study.progress import MISTAKES

router = APIRouter()


class Settings(BaseModel):
    language: Literal["python", "cpp"] | None = None
    hours: float | None = Field(None, ge=1, le=14)
    start: date | None = None
    end: date | None = None


@router.get("/api/settings")
def settings():
    with db.session() as con:
        s, e = planner.dates(con)
        return {
            "language": db.get_setting(con, "language"),
            "hours": float(db.get_setting(con, "hours", planner.DEFAULT_HOURS)),
            "start": s.isoformat(),
            "end": e.isoformat(),
            "mistakes": MISTAKES,
        }


@router.put("/api/settings")
def save_settings(s: Settings):
    with db.session() as con:
        if s.start or s.end:
            a, b = planner.dates(con)
            a, b = s.start or a, s.end or b
            if not 6 <= (b - a).days <= 365:
                raise HTTPException(400, "The plan must be between 7 days and a year long.")
            planner.set_dates(con, a, b)
        for k, v in s.model_dump(exclude_none=True, exclude={"start", "end"}).items():
            db.set_setting(con, k, v)
    return settings()
