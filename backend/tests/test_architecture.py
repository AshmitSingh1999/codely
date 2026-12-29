"""Keeps the layers described in ARCHITECTURE.md true."""

import ast
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
# Each package may import only these (and itself). main.py puts everything together.
MAY_USE = {
    "core": set(),
    "engine": {"core"},
    "study": {"core"},
    "ai": {"core"},
    "api": {"core", "engine", "study", "ai"},
}


def packages_used(path):
    """The app packages a module imports. `from ..core import db` is core; `from . import x` is its own package."""
    for n in ast.walk(ast.parse(path.read_text())):
        if isinstance(n, ast.ImportFrom) and n.level == 2:
            yield from [n.module.split(".")[0]] if n.module else [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and (n.module or "").startswith("app."):
            yield n.module.split(".")[1]


@pytest.mark.parametrize("package", MAY_USE)
def test_packages_only_import_what_is_below_them(package):
    for path in (APP / package).glob("*.py"):
        extra = set(packages_used(path)) - MAY_USE[package]
        assert not extra, f"{path.relative_to(APP)} may not import {', '.join(extra)}"


def test_every_package_and_module_says_what_it_is_for():
    assert {p.name for p in APP.iterdir() if (p / "__init__.py").exists()} == set(MAY_USE)
    for path in APP.rglob("*.py"):
        if path.read_text().strip():
            assert ast.get_docstring(ast.parse(path.read_text())), f"{path.relative_to(APP)} has no description"


def test_only_one_module_starts_claude_and_only_the_sandbox_and_tracer_run_code():
    starts = {
        str(p.relative_to(APP))
        for p in APP.rglob("*.py")
        if "subprocess.Popen" in p.read_text() or "subprocess.run" in p.read_text()
    }
    assert starts == {"ai/claude.py", "engine/sandbox.py", "engine/tracer.py"}


def test_every_endpoint_is_documented():
    from app import main

    real = {f"{m.upper()} {path}" for path, ways in main.app.openapi()["paths"].items() for m in ways}
    text = (APP.parents[1] / "docs" / "API.md").read_text()
    written = set(re.findall(r"^\| `((?:GET|PUT|POST|DELETE) /\S+)`", text, re.M))
    assert written == real


def test_files_named_in_the_documents_exist():
    root = APP.parents[1]
    for doc in ("ARCHITECTURE.md", "CONTRIBUTING.md", "README.md"):
        text = (root / doc).read_text()
        for name in re.findall(r"\]\((?!http|#)([^)#]+)\)", text) + re.findall(
            r"`((?:backend|frontend|pipeline|docs|content)/[\w./-]+)`", text
        ):
            assert (root / name).exists(), f"{doc} names {name}"
