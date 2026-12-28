# Prep Forge

A local web app that plans each study day toward a senior (SDE-3+) interview loop, teaches DSA by pattern with step-by-step dry runs,
covers system design, and researches what is being asked now.

## Run it

```
./start.sh
```

Opens http://localhost:3210. Needs Python 3.12+ and Node 20.9+. The first run asks for your language (Python or C++) and daily hours.
Research and mock feedback use the `claude` command, so that must be installed and logged in.

Your progress is in `data/prep.db`. It is not committed; copy that file to back it up, or use Export to Excel.

## What is where

| Path | What |
|---|---|
| `brainstorming/` | Original brief, every design decision, tracker inventory, research on common prep problems |
| `backend/app/` | FastAPI: importer, planner, reviews, tracer, Claude CLI wrapper |
| `frontend/` | Next.js interface |
| `content/` | Tracker workbook, question guides, pattern lessons, design lessons |
| `pipeline/` | Content formats (`FORMAT.md`) and the checks every guide must pass |

## Checks

```
cd backend && .venv/bin/python -m pytest -q        # app
backend/.venv/bin/python pipeline/verify.py        # question guides (needs clang++)
backend/.venv/bin/python pipeline/verify_lessons.py  # pattern and design lessons
```

A guide is shown as tested only if its Python and C++ solutions pass the hand-written cases and agree with brute force on 200 random ones.
