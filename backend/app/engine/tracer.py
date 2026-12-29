"""Runs stored solutions in a separate process with CPU, wall-clock and step limits."""

import json
import subprocess
import sys
from pathlib import Path

RUNNER = Path(__file__).with_name("runner.py")
STEP_CAP = 1500


class RunError(Exception):
    pass


def _go(job, timeout):
    job["cpu"] = int(timeout) + 1
    try:
        p = subprocess.run(
            [sys.executable, "-I", str(RUNNER)],
            input=json.dumps(job),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={},
        )
    except subprocess.TimeoutExpired:
        raise RunError(f"Stopped after {timeout} seconds. Try a smaller input.") from None
    if p.returncode or not p.stdout:
        raise RunError((p.stderr or "The run was stopped by a resource limit.").strip()[-300:])
    r = json.loads(p.stdout)
    if isinstance(r, dict) and "error" in r:
        raise RunError(r["error"] + (f" (line {r['line']})" if r.get("line") else ""))
    return r


def _job(guide, approach, mode, cases):
    return {
        "mode": mode,
        "code": approach["python"],
        "driver": guide.get("py_driver"),
        "entry": guide["entry"],
        "types": guide.get("types"),
        "ret": guide.get("ret"),
        "inplace": guide.get("inplace"),
        "cases": cases,
        "cap": STEP_CAP,
    }


def run(guide, approach, cases, timeout=30):
    return _go(_job(guide, approach, "run", cases), timeout)


def trace(guide, approach, args, timeout=5):
    return _go(_job(guide, approach, "trace", [args]), timeout)
