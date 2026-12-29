"""Runs programs in their own process group with limits on time, memory and output.

This is protection from mistakes, not from attackers: the code runs with the rights of the app itself. That is the same trust as
running a file in a terminal. The server only accepts requests from its own pages (see main.py).
"""

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

SLOTS = threading.Semaphore(4)  # typing quickly must not start a pile of compilers


MEMORY = 1536  # MB


class Problem(Exception):
    """The code could not run. `lines` are [{line, message}] for the editor to underline."""

    def __init__(self, why, lines=()):
        super().__init__(why)
        self.lines = list(lines)


def used(pid):
    """MB of memory a process holds now."""
    try:
        if sys.platform == "linux":
            return int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE") >> 20
        return (
            int(
                subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
                or 0
            )
            >> 10
        )
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0


def kill(p):
    try:
        os.killpg(p.pid, 9)
    except (ProcessLookupError, PermissionError):
        pass


def execute(cmd, stdin, timeout, cwd):
    """Returns (exit code or None on timeout, stdout, stderr). Output goes to files, with a size limit, and memory is watched from outside."""
    with open(Path(cwd) / "out", "w+b") as o, open(Path(cwd) / "err", "w+b") as e:
        p = subprocess.Popen(
            ["/bin/sh", "-c", 'ulimit -c 0; ulimit -f 65536; exec "$0" "$@"', *cmd],
            stdin=subprocess.PIPE,
            stdout=o,
            stderr=e,
            cwd=cwd,
            start_new_session=True,
            env={
                "PATH": os.environ.get("PATH", ""),
                "ASAN_OPTIONS": "detect_leaks=0:handle_abort=1",
                "UBSAN_OPTIONS": "print_stacktrace=1",
            },
        )
        done, greedy = threading.Event(), threading.Event()

        def watch():
            while not done.wait(0.15):
                if used(p.pid) > MEMORY:
                    greedy.set()
                    kill(p)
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
            kill(p)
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
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        cwd=cwd,
        start_new_session=True,
    )
    try:
        err = p.communicate(timeout=timeout)[1]
    except subprocess.TimeoutExpired:
        kill(p)
        p.communicate()
        raise
    return p.returncode, err
