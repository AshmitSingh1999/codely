#!/bin/bash
# Everything a change must pass. Options: --fix (format first), --content (also run every stored solution).
set -e
cd "$(dirname "$0")"
py=backend/.venv/bin/python
[ -x $py ] && [ -d frontend/node_modules ] || { echo "Run ./start.sh once first; it installs what this needs."; exit 1; }
$py -m ruff --version >/dev/null 2>&1 || $py -m pip install -q -r backend/requirements-dev.txt
for a in "$@"; do case $a in --fix) fix=1 ;; --content) content=1 ;; *) echo "Unknown option $a"; exit 1 ;; esac; done
if [ -n "$fix" ]; then
  $py -m ruff check -q --fix backend pipeline || true
  $py -m ruff format -q backend pipeline
  (cd frontend && npm run -s format >/dev/null)
fi
echo "Python: lint, format, tests"
$py -m ruff check -q backend pipeline
$py -m ruff format -q --check backend pipeline
(cd backend && .venv/bin/python -m pytest -q)
echo "Interface: types, lint, format"
(cd frontend && npm run -s typecheck && npm run -s lint && npm run -s format:check)
if [ -n "$content" ]; then
  echo "Content: every stored solution, lesson and card"
  $py pipeline/verify.py
  $py pipeline/verify_lessons.py
  $py pipeline/verify_cards.py
fi
echo "All good."
