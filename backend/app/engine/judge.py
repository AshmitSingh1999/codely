"""Runs the code being written: `test` against every case, `live` once with each step recorded. The two entry points of the engine."""

import json
import random
import tempfile
from functools import lru_cache
from pathlib import Path

from ..core import content, db
from . import cpp_code, cpptrace, python_code, tracer
from .compare import matches
from .sandbox import SLOTS, Problem, execute

RANDOM_CASES = 60


@lru_cache(maxsize=512)
def _starters(qid, _stamp):
    g = content.load("dsa", qid)
    if not g or not g["verified"]:
        return {
            "python": "class Solution:\n    # Paste the method from the question page here.\n    pass\n",
            "cpp": "class Solution {\npublic:\n    // Paste the method from the question page here.\n};\n",
        }
    a = g["approaches"][0]
    used = {g["entry"], "Solution"} | cpptrace.words(g.get("py_driver")) | cpptrace.words(g.get("cpp_driver"))
    return {"python": python_code.starter(a["python"], used), "cpp": cpptrace.starter(a["cpp"], used)}


def _stamp(qid):
    p = db.CONTENT / "dsa" / f"{qid}.json"
    return p.stat().st_mtime if p.exists() else 0


def starters(qid):
    return _starters(qid, _stamp(qid))


def _answers(g, code, lang, cases, tmp):
    """(answers so far, why it stopped or None, line, what it printed). One line of output per finished case."""
    if lang == "python":
        python_code.parse(code)
        exit_code, out, err = python_code.run(python_code.job(g, code, "judge", cases), 5, tmp)
        rows = [json.loads(x) for x in out.splitlines() if x.endswith("}")]
        end = next((r for r in rows if "r" not in r), {})
        why = (
            "Too slow: stopped after 5 seconds."
            if exit_code is None
            else end.get("error")
            or (
                None
                if end
                else "Ran out of memory."
                if "MemoryError" in err
                else err.strip()[-200:] or "Stopped by a resource limit."
            )
        )
        return [r["r"] for r in rows if "r" in r], why, end.get("line"), end.get("printed", "")
    exe = cpp_code.build(
        cpp_code.source(g, code, "ofstream o(v[1]); hz::loop({}, 0, o);"),
        "harness.hpp",
        ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-D_GLIBCXX_ASSERTIONS"],
        tmp,
    )
    res = Path(tmp) / "res"
    exit_code, out, err = execute([str(exe), str(res)], "\n".join(json.dumps(c) for c in cases), 5, tmp)
    got = []
    for x in res.read_text().splitlines() if res.exists() else []:
        try:
            got.append(json.loads(x))
        except ValueError:
            break
    if exit_code == 0 and len(got) == len(cases):
        return got, None, None, out[:4000]
    if exit_code is None:
        return got, "Too slow: stopped after 5 seconds.", None, out[:4000]
    return got, *cpp_code.crash(err, exit_code), out[:4000]


@lru_cache(maxsize=64)
def _cases(qid, _stamp):
    """Hand-written cases with their answers, then random ones answered by the guide's own tested solution."""
    g = content.load("dsa", qid)
    ns = {"random": random}
    exec(g["gen"], ns)
    rng = random.Random(11)
    rnd = [json.loads(json.dumps(ns["gen"](rng))) for _ in range(RANDOM_CASES)]
    return [(a, w) for a, w in g["cases"]] + list(zip(rnd, tracer.run(g, g["approaches"][-1], rnd)))


def test(qid, code, lang, mine=()):
    """`mine`: tests you added, as (args, expected answer)."""
    g = content.guide(qid)
    if not g and not mine:
        raise Problem(
            "This question has no tests yet. Paste the examples from the question page under “Your tests” and they become tests."
        )
    built = _cases(qid, _stamp(qid)) if g else []
    split = len(g["cases"]) if g else 0
    cases = built[:split] + list(mine) + built[split:]
    hand = split + len(mine)
    with SLOTS, tempfile.TemporaryDirectory() as tmp:
        got, why, line, printed = _answers(g, code, lang, [c[0] for c in cases], tmp)
    ok = [matches(g or {}, a, w if w == [] and r is None else r, w) for (a, w), r in zip(cases, got)]
    shown = [
        {
            "args": cases[i][0],
            "want": cases[i][1],
            "got": got[i] if i < len(got) else None,
            "ok": i < len(ok) and ok[i],
            "ran": i < len(got),
            "mine": i >= split,
        }
        for i in range(hand)
    ]
    bad = next((i for i, x in enumerate(ok) if not x), None)
    stop = len(got) if why else None
    first = bad if bad is not None else stop
    fail = None
    if first is not None and first < len(cases):
        fail = {
            "args": cases[first][0],
            "want": cases[first][1],
            "got": got[first] if first < len(got) else None,
            "ran": first < len(got),
            "random": first >= hand,
        }
    return {
        "passed": sum(ok),
        "total": len(cases),
        "cases": shown,
        "fail": fail,
        "error": why,
        "line": line,
        "printed": printed,
    }


@lru_cache(maxsize=256)
def _expected(qid, _stamp, args):
    """What the guide's tested solution answers for this input, as [answer], or [] if it cannot take it."""
    g = content.load("dsa", qid)
    if not g or not g["verified"]:
        return []
    try:
        return [tracer.run(g, g["approaches"][-1], [json.loads(args)])[0]]
    except Exception:  # any input can be typed, including ones the question rules out
        return []


def live(qid, code, lang, args):
    """One recorded run. A crash or an endless loop still returns every step up to that point."""
    g = content.guide(qid)
    with SLOTS, tempfile.TemporaryDirectory() as tmp:
        if lang == "python":
            tree = python_code.parse(code)
            exit_code, out, err = python_code.run(python_code.job(g, code, "live", [args]), 5, tmp)
            view = python_code.pointers(tree)
        else:
            wrap = lambda c: cpp_code.source(g, c, "(void)v; hz::run({}, 3);", code)
            try:
                exe = cpp_code.build(
                    wrap(cpptrace.record(code)),
                    "trace.hpp",
                    [
                        "-O0",
                        "-ftrivial-auto-var-init=zero",
                        "-D_GLIBCXX_ASSERTIONS",
                        "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST",
                    ],
                    tmp,
                )
            except Problem:
                cpp_code.build(
                    wrap(code), "trace.hpp", [], tmp, only=True
                )  # the message for the code as written; raises if that is what is wrong
                raise Problem(
                    "This compiles, but the step-by-step view cannot follow it. Run the tests instead."
                ) from None
            exit_code, out, err = cpp_code.run_live(exe, args, tmp)
            view = cpptrace.pointers(code)
    if exit_code is None:
        return {
            "steps": [],
            "result": None,
            "truncated": True,
            "error": "Stopped after 5 seconds.",
            "line": None,
            "printed": "",
            "view": view,
        }
    try:
        t = json.loads(out["steps"] if isinstance(out, dict) else out)
    except ValueError:
        for mark, why in (
            ("MemoryError", "Ran out of memory."),
            ("too much output", "Printed far too much. Look for a print inside an endless loop."),
        ):
            if mark in err:
                raise Problem(why) from None
        if "parse error" in err:
            raise Problem(
                "That input does not match what the function takes. Write one value per line, in order."
            ) from None
        raise Problem((err.strip() or "The program ended early.")[-300:]) from None
    if cpp_code.assertion(err) and t.get("error"):
        t["error"] = cpp_code.assertion(err)
    if "MemoryError" in str(t.get("error")):
        t["error"] = "Ran out of memory."
    printed = out["printed"] if isinstance(out, dict) else t.get("printed", "")
    line = t.get("line") or (t["steps"][-1]["l"] if t.get("error") and t["steps"] else None)
    want = [] if t.get("error") or t.get("truncated") else _expected(qid, _stamp(qid), json.dumps(args))
    verdict = (
        {
            "want": want[0],
            "ok": matches(g, args, want[0] if want[0] == [] and t.get("result") is None else t.get("result"), want[0]),
        }
        if want
        else {}
    )
    return {
        **verdict,
        "steps": t["steps"],
        "result": t.get("result"),
        "truncated": bool(t.get("truncated")),
        "error": t.get("error"),
        "line": line,
        "printed": printed[:4000],
        "view": view,
    }
