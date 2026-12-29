"""Builds the app: startup, the localhost-only rule, and the endpoint modules. Listens on 127.0.0.1 only (see start.sh and docker/run.sh)."""

import re
from contextlib import asynccontextmanager
from datetime import date, timedelta

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .ai import research
from .api import editor, notes, patterns, plan, progress, questions, settings
from .api import research as digests
from .core import clock, db
from .study import importer, planner


@asynccontextmanager
async def lifespan(_):
    with db.session() as con:
        con.executescript(db.SCHEMA)
        if not db.one(con, "SELECT 1 x FROM questions LIMIT 1"):
            importer.run(con, db.CONTENT / "tracker.xlsx")
            if date.today() > planner.START:  # installed later: a 30-day plan from today
                planner.set_dates(con, date.today(), date.today() + timedelta(days=29))
        planner.retire_other_tracks(con)
        importer.build_dsa_queue(con)  # picks up queue changes from newer versions; keeps progress
    research.recover()
    yield


app = FastAPI(title="Codely", lifespan=lifespan)


@app.middleware("http")
async def local_only(req: Request, call_next):
    """Refuse other sites' pages talking to this server through the browser."""
    host = (req.headers.get("host") or "").split(":")[0]
    origin = req.headers.get("origin")
    if host not in ("127.0.0.1", "localhost", "testserver") or (
        origin and not re.fullmatch(r"http://(127\.0\.0\.1|localhost)(:\d+)?", origin)
    ):
        return JSONResponse({"detail": "This app only answers its own pages."}, 403)
    clock.use(req.headers.get("x-timezone"))
    return await call_next(req)


for module in (settings, plan, patterns, questions, editor, notes, progress, digests):
    app.include_router(module.router)
