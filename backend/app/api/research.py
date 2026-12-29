"""Web research digests and adding what they found to the plan."""

import json
import re
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..ai import research
from ..core import db
from ..core.clock import today
from ..study import importer
from .common import missing

router = APIRouter()


class Research(BaseModel):
    mode: Literal["dsa", "experiences", "company"]
    company: str = Field("", max_length=80)


def _job(r):
    return {**r, "result": json.loads(r["result"]) if r["result"] else None}


@router.get("/api/research")
def digests():
    with db.session() as con:
        js = [
            _job(j)
            for j in db.rows(
                con,
                "SELECT * FROM jobs WHERE kind LIKE 'research:%' AND kind!='research:design' ORDER BY id DESC LIMIT 30",
            )
        ]
        added = {
            r["ref"]
            for r in db.rows(
                con, "SELECT ref FROM queue WHERE kind IN ('found','question') AND priority!=4 AND status!='dropped'"
            )
        }
        for j in js:
            for i, f in enumerate((j["result"] or {}).get("findings", [])):
                f["added"] = found_ref(con, j["id"], i, f)[1] in added
        return js


@router.post("/api/research")
def run_research(r: Research):
    if r.mode == "company" and not r.company.strip():
        raise HTTPException(400, "Type a company name first.")
    with db.session() as con:
        if db.one(con, "SELECT 1 x FROM jobs WHERE status='running' AND kind LIKE 'research:%'"):
            raise HTTPException(409, "A research run is already in progress.")
    return {"id": research.research(r.mode, r.company.strip(), today().isoformat())}


def found_ref(con, job, i, f):
    m = re.search(r"leetcode\.com/problems/([^/?#]+)", f.get("leetcode_url") or "")
    if m and db.one(con, "SELECT 1 x FROM questions WHERE id=?", m.group(1)):
        return "question", m.group(1)
    return "found", f"{job}-{i}"


class Add(BaseModel):
    job: int
    index: int = Field(ge=0)


@router.post("/api/research/add")
def add_finding(a: Add):
    with db.session() as con:
        j = db.one(con, "SELECT * FROM jobs WHERE id=? AND status='done'", a.job) or missing("Digest")
        fs = json.loads(j["result"]).get("findings", [])
        f = fs[a.index] if a.index < len(fs) else missing("Finding")
        kind, ref = found_ref(con, a.job, a.index, f)
        q = db.one(con, "SELECT * FROM questions WHERE id=?", ref) if kind == "question" else None
        seq = db.one(con, "SELECT MIN(seq) s FROM queue WHERE status='todo'")["s"] or 1
        # Goes to the front, and survives queue rebuilds (priority 9 is skipped by them).
        con.execute(
            """INSERT INTO queue(track,kind,ref,title,minutes,priority,seq) VALUES(?,?,?,?,?,9,?)
                       ON CONFLICT(kind,ref) DO UPDATE SET status=CASE status WHEN 'done' THEN 'done' ELSE 'todo' END, seq=excluded.seq, priority=9""",
            (
                "dsa",
                kind,
                ref,
                q["title"] if q else f["title"],
                importer.MINUTES[q["difficulty"]] if q else 30,
                seq - 1,
            ),
        )
        return {"kind": kind, "ref": ref}


@router.get("/api/found/{ref}")
def found(ref: str):
    job, _, i = ref.partition("-")
    with db.session() as con:
        j = db.one(con, "SELECT * FROM jobs WHERE id=?", int(job) if job.isdigit() else 0)
        fs = json.loads(j["result"])["findings"] if j and j["result"] else []
        if not i.isdigit() or int(i) >= len(fs):
            missing("Finding")
        return fs[int(i)]
