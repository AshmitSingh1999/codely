"""Runs the code you are writing: against the guide's tests, or once, recorded step by step.

It runs as an ordinary program on your own computer (or inside the container), with time and output limits. That is the same trust
as running your file in a terminal; the server only accepts requests from its own pages.
"""
import ast
import atexit
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

from . import catalog, cpptrace, tracer

CPP = Path(__file__).with_name("cpp")
RANDOM_CASES = 60
SLOTS = threading.Semaphore(4)  # typing quickly must not start a pile of compilers


# ---------- comparing answers (also used by pipeline/verify.py) ----------
def norm(v, mode):
    if mode in ("sorted", "sorted2") and isinstance(v, list):
        if mode == "sorted2":
            v = [sorted(x, key=repr) if isinstance(x, list) else x for x in v]
        return sorted(v, key=lambda x: json.dumps(x))
    return v


def close(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 1e-5
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(close, a, b))
    return type(a) is type(b) and a == b


def same(g, args, got, want):
    if g.get("check"):
        ns = {}
        exec(g["check"], ns)
        return ns["check"](args, got, want)
    m = g.get("compare", "exact")
    return close(norm(got, m), norm(want, m))


def matches(g, args, got, want):
    """`same`, but someone else's answer may have any shape at all."""
    try:
        return bool(same(g, args, got, want))
    except Exception:
        return False


# ---------- what the editor starts from ----------
def _py_starter(code, used):
    out = []
    for n in ast.parse(code).body:
        if isinstance(n, ast.FunctionDef) and n.name in used:
            out.append(f"def {n.name}({ast.unparse(n.args)}):\n    pass\n")
        elif isinstance(n, ast.ClassDef):
            ms = [m for m in n.body if isinstance(m, ast.FunctionDef) and (m.name in used or m.name == "__init__")]
            if all(m.name == "__init__" for m in ms):
                out.append(ast.get_source_segment(code, n) + "\n")
            elif n.name in used:
                out.append(f"class {n.name}:\n" + "\n".join(f"    def {m.name}({ast.unparse(m.args)}):\n        pass\n" for m in ms))
    return "\n\n".join(out)


@lru_cache(maxsize=512)
def _starters(qid, _stamp):
    g = catalog.load("dsa", qid)
    if not g or not g["verified"]:
        return {"python": "class Solution:\n    # Paste the method from the question page here.\n    pass\n",
                "cpp": "class Solution {\npublic:\n    // Paste the method from the question page here.\n};\n"}
    a = g["approaches"][0]
    used = {g["entry"], "Solution"} | cpptrace.words(g.get("py_driver")) | cpptrace.words(g.get("cpp_driver"))
    return {"python": _py_starter(a["python"], used), "cpp": cpptrace.starter(a["cpp"], used)}


def _stamp(qid):
    p = catalog.db.CONTENT / "dsa" / f"{qid}.json"
    return p.stat().st_mtime if p.exists() else 0


def starters(qid):
    return _starters(qid, _stamp(qid))


def examples(text):
    """Turns pasted examples ("Input: nums = [2,7], target = 9  Output: [0,1]") into [(args, expected)]."""
    out, dec = [], json.JSONDecoder()

    def values(s):
        got, i = [], 0
        while m := re.compile(r"[\s,;]*(?:[A-Za-z_]\w*\s*=\s*)?").match(s, i):
            if m.end() >= len(s):
                break
            try:
                v, i = dec.raw_decode(s, m.end())
            except ValueError:
                raise Problem(f"Could not read this part of the input: {s[m.end():m.end() + 40].strip()}") from None
            got.append(v)
        return got
    for m in re.finditer(r"Input:?\s*(.*?)\s*Output:?\s*(.*?)(?=\s*(?:Explanation|Example|Constraints|Note|Input|Follow[- ]up)\b|\Z)", text, re.S):
        args, want = values(m[1].replace("\u00a0", " ")), values(m[2].replace("\u00a0", " "))
        if not args or len(want) != 1:
            raise Problem("Each example needs an Input part and one Output value.")
        out.append((args, want[0]))
    if not out:
        raise Problem("No examples found. Copy the text from “Input:” to the end of “Output:” on the question page.")
    return out


# ---------- running ----------
class Problem(Exception):
    """The code could not run. `lines` are [{line, message}] for the editor to underline."""
    def __init__(self, why, lines=()):
        super().__init__(why)
        self.lines = list(lines)


MEMORY = 1536  # MB


def _used(pid):
    """MB of memory a process holds now."""
    try:
        if sys.platform == "linux":
            return int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE") >> 20
        return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout or 0) >> 10
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0


def _kill(p):
    try:
        os.killpg(p.pid, 9)
    except (ProcessLookupError, PermissionError):
        pass


def _exec(cmd, stdin, timeout, cwd):
    """Returns (exit code or None on timeout, stdout, stderr). Output goes to files, with a size limit, and memory is watched from outside."""
    with open(Path(cwd) / "out", "w+b") as o, open(Path(cwd) / "err", "w+b") as e:
        p = subprocess.Popen(["/bin/sh", "-c", 'ulimit -c 0; ulimit -f 65536; exec "$0" "$@"', *cmd], stdin=subprocess.PIPE, stdout=o, stderr=e, cwd=cwd, start_new_session=True,
                             env={"PATH": os.environ.get("PATH", ""), "ASAN_OPTIONS": "detect_leaks=0:handle_abort=1", "UBSAN_OPTIONS": "print_stacktrace=1"})
        done, greedy = threading.Event(), threading.Event()

        def watch():
            while not done.wait(0.15):
                if _used(p.pid) > MEMORY:
                    greedy.set()
                    _kill(p)
                    return
        threading.Thread(target=watch, daemon=True).start()
        try:
            p.communicate(stdin.encode(), timeout=timeout)
            code = p.returncode
        except subprocess.TimeoutExpired:
            code = None
        except BrokenPipeError:
            code = p.wait()
        finally:
            done.set()
            _kill(p)
            p.wait()
        o.seek(0), e.seek(0)
        err = e.read(20_000).decode(errors="replace")
        if greedy.is_set():
            code, err = -9, "MemoryError out-of-memory"
        elif code == -signal.SIGXFSZ:
            err = "too much output"
        return code, o.read(8_000_000).decode(errors="replace"), err


def tool(cmd, timeout, cwd=None):
    """Runs a compiler. On a timeout the whole group goes, because clang and g++ do the work in a child."""
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", cwd=cwd, start_new_session=True)
    try:
        err = p.communicate(timeout=timeout)[1]
    except subprocess.TimeoutExpired:
        _kill(p)
        p.communicate()
        raise
    return p.returncode, err


def _py_job(g, code, mode, cases):
    entry = g["entry"] if g else _py_entry(code)
    return {"mode": mode, "code": code, "driver": g.get("py_driver") if g else None, "entry": entry, "user": True,
            "types": g.get("types") if g else _py_types(code, entry), "ret": g.get("ret") if g else None,
            "inplace": g.get("inplace") if g else _py_inplace(code, entry), "cases": cases, "cap": tracer.STEP_CAP, "cpu": 11}


def _py_parse(code):
    try:
        return ast.parse(code)
    except SyntaxError as e:
        raise Problem(f"Line {e.lineno}: {e.msg}", [{"line": e.lineno or 1, "message": e.msg}]) from None
    except (ValueError, RecursionError, MemoryError) as e:
        raise Problem(str(e) or "This code could not be read.") from None


def _py_functions(tree):
    for n in tree.body:
        if isinstance(n, ast.FunctionDef):
            yield n, False
        elif isinstance(n, ast.ClassDef) and n.name == "Solution":
            for m in n.body:
                if isinstance(m, ast.FunctionDef) and not m.name.startswith("__"):
                    yield m, True


def _py_entry(code):
    tree = _py_parse(code)
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree) if isinstance(n, ast.Call)}
    fs = [f.name for f, _ in _py_functions(tree)]
    if not fs:
        raise Problem("Paste the function from the question page first, then write inside it.")
    return next((f for f in reversed(fs) if f not in called), fs[-1])


def _py_types(code, entry):
    """Linked lists and trees are recognised from annotations such as Optional[TreeNode]."""
    f, method = next((f, m) for f, m in _py_functions(_py_parse(code)) if f.name == entry)
    out = []
    for a in f.args.args[1 if method else 0:]:
        t = ast.unparse(a.annotation) if a.annotation else ""
        out.append("tree" if "TreeNode" in t else "" if "ListNode" not in t else "lists" if "List[" in t else "list")
    return out


def _py_inplace(code, entry):
    """A function that never returns a value answers by changing its first argument."""
    f = next(f for f, _ in _py_functions(_py_parse(code)) if f.name == entry)
    return None if any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(f)) else 0


def _py_run(job, timeout, tmp):
    return _exec([sys.executable, "-I", str(tracer.RUNNER)], json.dumps(job), timeout, tmp)


def _compiler():
    exe = shutil.which("clang++") or shutil.which("g++")
    if not exe:
        raise Problem("No C++ compiler was found. Install one (Xcode Command Line Tools on a Mac, g++ on Linux), or use the Docker version.")
    return exe


_ready, _building = {}, threading.Lock()


def ready_header(header, flags):
    """The folder with this header already compiled for these flags. Reading the standard library is most of the time a compile takes."""
    key = (header, *flags)
    with _building:
        if key not in _ready:
            d = Path(tempfile.mkdtemp(prefix="codely-"))
            atexit.register(shutil.rmtree, d, True)
            for f in CPP.glob("*.hpp"):
                shutil.copy(f, d)
            exe = _compiler()
            done = d / f"{header}.gch"  # both compilers look for this name
            try:
                if tool([exe, "-std=c++20", "-w", *flags, *_extra(), "-x", "c++-header", str(d / header), "-o", str(done)], 120)[0]:
                    done.unlink(missing_ok=True)
            except subprocess.TimeoutExpired:
                done.unlink(missing_ok=True)
            _ready[key] = d
        return _ready[key]


def _extra():
    return ["-I", str(CPP / "compat")] if sys.platform == "darwin" else []


def _compile(source, header, flags, tmp, only=False):
    src, exe = Path(tmp) / "main.cpp", Path(tmp) / "a"
    src.write_text(source)
    try:
        failed, err = tool([_compiler(), "-std=c++20", "-w", *flags, *_extra(), "-include", str(ready_header(header, tuple(flags)) / header), *(["-fsyntax-only"] if only else ["-o", str(exe)]), str(src)], 60)
    except subprocess.TimeoutExpired:
        raise Problem("Compiling took more than a minute, so it was stopped.") from None
    if not failed:
        return exe
    lines = [{"line": int(m[1]), "message": m[2]} for m in re.finditer(r"^solution\.cpp:(\d+):\d+: (?:fatal )?error: (.+)$", err, re.M)]
    if lines:
        raise Problem(f"Line {lines[0]['line']}: {lines[0]['message']}", lines[:8])
    first = next((x for x in err.splitlines() if "error" in x), "")
    if "Solution" in first or "no member" in first or "undeclared" in first:
        raise Problem("The tests could not find what they call. Keep the class and method names from the starting code. " + first.split("error: ")[-1])
    raise Problem("This does not compile together with the tests. " + first.split("error: ")[-1])


def _cpp_source(g, code, call, written=None):
    """`written`: the code before recorder calls were added, if they were."""
    entry = g.get("cpp_entry", f"Solution::{g['entry']}") if g else None
    if not entry:
        name = cpptrace.entry(written or code)
        if not name:
            raise Problem("Paste the class Solution from the question page first, then write inside its method.")
        entry = f"Solution::{name}"
    driver = (g.get("cpp_driver") or "") if g else ""
    return f'#line 1 "solution.cpp"\n{code}\n#line 1 "tests.cpp"\n{driver}\nint main(int, char** v) {{ {call.format("&" + entry)} }}\n'


OUTSIDE = "Used an index outside the array, or read from an empty container."


def _assertion(err):
    """A failed check: the library's own, or an assert() in the code."""
    m = re.search(r"^.*Assertion.*$", err, re.M)
    return m and ("Your assert() failed." if "solution.cpp" in m[0] else OUTSIDE)


def _crash(err, exit_code):
    """The one useful line of a sanitizer report, and where it happened."""
    line = re.search(r"solution\.cpp:(\d+)", err)
    line = int(line[1]) if line else None
    for pat, why in ((r"Assertion", _assertion(err)), (r"too much output", "Printed far too much. Look for a print inside an endless loop."), (r"stack-overflow", "The recursion never stopped (stack overflow)."), (r"heap-buffer-overflow|container-overflow|stack-buffer-overflow|global-buffer-overflow", "Read or wrote outside an array."),
                     (r"heap-use-after-free", "Used memory after it was deleted, or an iterator after its container changed."),
                     (r"rss limit|out-of-memory|allocation-size-too-big|bad_alloc", "Ran out of memory."),
                     (r"null pointer", "Used a null pointer."), (r"reached the end of a value-returning function|end of a value", "The function ended without returning a value.")):
        if re.search(pat, err):
            return why, line
    m = re.search(r"runtime error: (.+)", err) or re.search(r"what\(\):\s*(.+)", err)
    if m:
        return m[1][:200], line
    if "SEGV" in err:
        return "Used a null or invalid pointer.", line
    return (err.strip().splitlines() or [f"The program stopped with code {exit_code}."])[0][:200], line


def _answers(g, code, lang, cases, tmp):
    """(answers so far, why it stopped or None, line, what it printed). One line of output per finished case."""
    if lang == "python":
        _py_parse(code)
        exit_code, out, err = _py_run(_py_job(g, code, "judge", cases), 5, tmp)
        rows = [json.loads(x) for x in out.splitlines() if x.endswith("}")]
        end = next((r for r in rows if "r" not in r), {})
        why = "Too slow: stopped after 5 seconds." if exit_code is None else end.get("error") or (None if end else "Ran out of memory." if "MemoryError" in err else err.strip()[-200:] or "Stopped by a resource limit.")
        return [r["r"] for r in rows if "r" in r], why, end.get("line"), end.get("printed", "")
    exe = _compile(_cpp_source(g, code, "ofstream o(v[1]); hz::loop({}, 0, o);"), "harness.hpp", ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-D_GLIBCXX_ASSERTIONS"], tmp)
    res = Path(tmp) / "res"
    exit_code, out, err = _exec([str(exe), str(res)], "\n".join(json.dumps(c) for c in cases), 5, tmp)
    got = []
    for x in (res.read_text().splitlines() if res.exists() else []):
        try:
            got.append(json.loads(x))
        except ValueError:
            break
    if exit_code == 0 and len(got) == len(cases):
        return got, None, None, out[:4000]
    if exit_code is None:
        return got, "Too slow: stopped after 5 seconds.", None, out[:4000]
    return got, *_crash(err, exit_code), out[:4000]


@lru_cache(maxsize=64)
def _cases(qid, _stamp):
    """Hand-written cases with their answers, then random ones answered by the guide's own tested solution."""
    g = catalog.load("dsa", qid)
    ns = {"random": random}
    exec(g["gen"], ns)
    rng = random.Random(11)
    rnd = [json.loads(json.dumps(ns["gen"](rng))) for _ in range(RANDOM_CASES)]
    return [(a, w) for a, w in g["cases"]] + list(zip(rnd, tracer.run(g, g["approaches"][-1], rnd)))


def test(qid, code, lang, mine=()):
    """`mine`: tests you added, as (args, expected answer)."""
    g = catalog.load("dsa", qid)
    g = g if g and g["verified"] else None
    if not g and not mine:
        raise Problem("This question has no tests yet. Paste the examples from the question page under “Your tests” and they become tests.")
    built = _cases(qid, _stamp(qid)) if g else []
    split = len(g["cases"]) if g else 0
    cases = built[:split] + list(mine) + built[split:]
    hand = split + len(mine)
    with SLOTS, tempfile.TemporaryDirectory() as tmp:
        got, why, line, printed = _answers(g, code, lang, [c[0] for c in cases], tmp)
    ok = [matches(g or {}, a, w if w == [] and r is None else r, w) for (a, w), r in zip(cases, got)]
    shown = [{"args": cases[i][0], "want": cases[i][1], "got": got[i] if i < len(got) else None, "ok": i < len(ok) and ok[i], "ran": i < len(got), "mine": i >= split} for i in range(hand)]
    bad = next((i for i, x in enumerate(ok) if not x), None)
    stop = len(got) if why else None
    first = bad if bad is not None else stop
    fail = None
    if first is not None and first < len(cases):
        fail = {"args": cases[first][0], "want": cases[first][1], "got": got[first] if first < len(got) else None, "ran": first < len(got), "random": first >= hand}
    return {"passed": sum(ok), "total": len(cases), "cases": shown, "fail": fail, "error": why, "line": line, "printed": printed}


@lru_cache(maxsize=256)
def _expected(qid, _stamp, args):
    """What the guide's tested solution answers for this input, as [answer], or [] if it cannot take it."""
    g = catalog.load("dsa", qid)
    if not g or not g["verified"]:
        return []
    try:
        return [tracer.run(g, g["approaches"][-1], [json.loads(args)])[0]]
    except Exception:  # any input can be typed, including ones the question rules out
        return []


def live(qid, code, lang, args):
    """One recorded run. A crash or an endless loop still returns every step up to that point."""
    g = catalog.load("dsa", qid)
    g = g if g and g["verified"] else None
    with SLOTS, tempfile.TemporaryDirectory() as tmp:
        if lang == "python":
            tree = _py_parse(code)
            exit_code, out, err = _py_run(_py_job(g, code, "live", [args]), 5, tmp)
            view = _py_pointers(tree)
        else:
            source = lambda c: _cpp_source(g, c, "(void)v; hz::run({}, 3);", code)
            try:
                exe = _compile(source(cpptrace.record(code)), "trace.hpp", ["-O0", "-ftrivial-auto-var-init=zero", "-D_GLIBCXX_ASSERTIONS", "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST"], tmp)
            except Problem:
                _compile(source(code), "trace.hpp", [], tmp, only=True)  # the message for the code as written; raises if that is what is wrong
                raise Problem("This compiles, but the step-by-step view cannot follow it. Run the tests instead.") from None
            exit_code, out, err = _cpp_live(exe, args, tmp)
            view = cpptrace.pointers(code)
    if exit_code is None:
        return {"steps": [], "result": None, "truncated": True, "error": "Stopped after 5 seconds.", "line": None, "printed": "", "view": view}
    try:
        t = json.loads(out["steps"] if isinstance(out, dict) else out)
    except ValueError:
        for mark, why in (("MemoryError", "Ran out of memory."), ("too much output", "Printed far too much. Look for a print inside an endless loop.")):
            if mark in err:
                raise Problem(why) from None
        if "parse error" in err:
            raise Problem("That input does not match what the function takes. Write one value per line, in order.") from None
        raise Problem((err.strip() or "The program ended early.")[-300:]) from None
    if _assertion(err) and t.get("error"):
        t["error"] = _assertion(err)
    if "MemoryError" in str(t.get("error")):
        t["error"] = "Ran out of memory."
    printed = out["printed"] if isinstance(out, dict) else t.get("printed", "")
    line = t.get("line") or (t["steps"][-1]["l"] if t.get("error") and t["steps"] else None)
    want = [] if t.get("error") or t.get("truncated") else _expected(qid, _stamp(qid), json.dumps(args))
    verdict = {"want": want[0], "ok": matches(g, args, want[0] if want[0] == [] and t.get("result") is None else t.get("result"), want[0])} if want else {}
    return {**verdict, "steps": t["steps"], "result": t.get("result"), "truncated": bool(t.get("truncated")), "error": t.get("error"), "line": line,
            "printed": printed[:4000], "view": view}


def _cpp_live(exe, args, tmp):
    """The recorder writes to its own file, so whatever the code prints stays separate."""
    code, out, err = _exec(["/bin/sh", "-c", 'exec "$0" 3>steps', str(exe)], json.dumps(args), 5, tmp)
    return code, {"steps": (Path(tmp) / "steps").read_text(errors="replace"), "printed": out}, err


def _py_pointers(tree):
    out = {}
    ident = lambda n: n.id if isinstance(n, ast.Name) else None
    for n in ast.walk(tree):
        if not isinstance(n, ast.Subscript):
            continue
        a, i = n.value, ident(n.slice)
        name, hint = (ident(a), i) if isinstance(a, ast.Name) else (ident(a.value), [ident(a.slice), i]) if isinstance(a, ast.Subscript) else (None, None)
        if name and hint and (isinstance(hint, str) or all(hint)) and hint not in out.setdefault(name, []) and len(out[name]) < 6:
            out[name].append(hint)
    return out
