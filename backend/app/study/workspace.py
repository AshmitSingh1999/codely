"""Your own code and tests for each question."""

import json
from datetime import datetime

from ..core import db


class Conflict(Exception):
    """The stored code is newer than what this page started from."""


def drafts(con, qid):
    found = db.rows(con, "SELECT language,code,updated FROM drafts WHERE question_id=?", qid)
    return {r["language"]: {"code": r["code"], "seen": r["updated"]} for r in found}


def save_draft(con, qid, language, code, starter, tab="", seen="", force=False):
    """Stores code, or forgets it if it is the empty starter.

    `updated` holds "<time>|<tab>". A page may write over its own versions and over the one it loaded (`seen`), nothing else.
    """
    old = db.one(con, "SELECT code,updated FROM drafts WHERE question_id=? AND language=?", qid, language)
    if old and tab and not force:
        ours = old["updated"] == seen or old["updated"].partition("|")[2] == tab or old["code"] == code
        if not ours:
            raise Conflict
    if code.strip() in ("", starter.strip()):
        con.execute("DELETE FROM drafts WHERE question_id=? AND language=?", (qid, language))
        return
    con.execute(
        """INSERT INTO drafts VALUES(?,?,?,?) ON CONFLICT(question_id,language)
                   DO UPDATE SET code=excluded.code,updated=excluded.updated""",
        (qid, language, code, f"{datetime.now().isoformat()}|{tab}"),
    )


def tests(con, qid):
    found = db.rows(con, "SELECT * FROM mytests WHERE question_id=? ORDER BY id", qid)
    return [{"id": r["id"], "args": json.loads(r["args"]), "want": json.loads(r["want"])} for r in found]


def cases(con, qid):
    """Your tests as the engine takes them: (arguments, expected answer)."""
    return [(t["args"], t["want"]) for t in tests(con, qid)]


def add_tests(con, qid, found, limit=50):
    """Adds (arguments, answer) pairs that are not there yet."""
    have = cases(con, qid)
    for args, want in found:
        if (args, want) not in have and len(have) < limit:
            con.execute(
                "INSERT INTO mytests(question_id,args,want) VALUES(?,?,?)", (qid, json.dumps(args), json.dumps(want))
            )
            have.append((args, want))


def remove_test(con, qid, tid):
    con.execute("DELETE FROM mytests WHERE id=? AND question_id=?", (tid, qid))
