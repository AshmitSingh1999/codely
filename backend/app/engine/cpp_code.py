"""Everything specific to C++: compiling with precompiled headers, wrapping code in a test program, and explaining crashes."""

import atexit
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from . import cpptrace
from .sandbox import Problem, execute, tool

CPP = Path(__file__).with_name("cpp")


def compiler():
    exe = shutil.which("clang++") or shutil.which("g++")
    if not exe:
        raise Problem(
            "No C++ compiler was found. Install one (Xcode Command Line Tools on a Mac, g++ on Linux), or use the Docker version."
        )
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
            exe = compiler()
            done = d / f"{header}.gch"  # both compilers look for this name
            try:
                if tool(
                    [exe, "-std=c++20", "-w", *flags, *extra(), "-x", "c++-header", str(d / header), "-o", str(done)],
                    120,
                )[0]:
                    done.unlink(missing_ok=True)
            except subprocess.TimeoutExpired:
                done.unlink(missing_ok=True)
            _ready[key] = d
        return _ready[key]


def extra():
    return ["-I", str(CPP / "compat")] if sys.platform == "darwin" else []


def build(source, header, flags, tmp, only=False):
    src, exe = Path(tmp) / "main.cpp", Path(tmp) / "a"
    src.write_text(source)
    try:
        failed, err = tool(
            [
                compiler(),
                "-std=c++20",
                "-w",
                *flags,
                *extra(),
                "-include",
                str(ready_header(header, tuple(flags)) / header),
                *(["-fsyntax-only"] if only else ["-o", str(exe)]),
                str(src),
            ],
            60,
        )
    except subprocess.TimeoutExpired:
        raise Problem("Compiling took more than a minute, so it was stopped.") from None
    if not failed:
        return exe
    lines = [
        {"line": int(m[1]), "message": m[2]}
        for m in re.finditer(r"^solution\.cpp:(\d+):\d+: (?:fatal )?error: (.+)$", err, re.M)
    ]
    if lines:
        raise Problem(f"Line {lines[0]['line']}: {lines[0]['message']}", lines[:8])
    first = next((x for x in err.splitlines() if "error" in x), "")
    if "Solution" in first or "no member" in first or "undeclared" in first:
        raise Problem(
            "The tests could not find what they call. Keep the class and method names from the starting code. "
            + first.split("error: ")[-1]
        )
    raise Problem("This does not compile together with the tests. " + first.split("error: ")[-1])


def source(g, code, call, written=None):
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


def assertion(err):
    """A failed check: the library's own, or an assert() in the code."""
    m = re.search(r"^.*Assertion.*$", err, re.M)
    return m and ("Your assert() failed." if "solution.cpp" in m[0] else OUTSIDE)


def crash(err, exit_code):
    """The one useful line of a sanitizer report, and where it happened."""
    line = re.search(r"solution\.cpp:(\d+)", err)
    line = int(line[1]) if line else None
    for pat, why in (
        (r"Assertion", assertion(err)),
        (r"too much output", "Printed far too much. Look for a print inside an endless loop."),
        (r"stack-overflow", "The recursion never stopped (stack overflow)."),
        (
            r"heap-buffer-overflow|container-overflow|stack-buffer-overflow|global-buffer-overflow",
            "Read or wrote outside an array.",
        ),
        (r"heap-use-after-free", "Used memory after it was deleted, or an iterator after its container changed."),
        (r"rss limit|out-of-memory|allocation-size-too-big|bad_alloc", "Ran out of memory."),
        (r"null pointer", "Used a null pointer."),
        (
            r"reached the end of a value-returning function|end of a value",
            "The function ended without returning a value.",
        ),
    ):
        if re.search(pat, err):
            return why, line
    m = re.search(r"runtime error: (.+)", err) or re.search(r"what\(\):\s*(.+)", err)
    if m:
        return m[1][:200], line
    if "SEGV" in err:
        return "Used a null or invalid pointer.", line
    return (err.strip().splitlines() or [f"The program stopped with code {exit_code}."])[0][:200], line


def run_live(exe, args, tmp):
    """The recorder writes to its own file, so whatever the code prints stays separate."""
    code, out, err = execute(["/bin/sh", "-c", 'exec "$0" 3>steps', str(exe)], json.dumps(args), 5, tmp)
    return code, {"steps": (Path(tmp) / "steps").read_text(errors="replace"), "printed": out}, err
