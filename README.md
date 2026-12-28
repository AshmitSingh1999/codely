# Prep Forge

A coding-interview study app that runs on your own computer. It plans each day, teaches questions by pattern, and gives you an editor that
shows what your code is doing while you write it, with Claude beside you for hints. Python or C++; you choose.

![The editor, the live picture and Claude's comments](docs/editor.png)

| Pattern maps: how questions relate, what they test, where people slip | Dry runs of tested solutions that quiz you on the next step |
|---|---|
| ![Pattern map](docs/map.png) | ![Dry run in quiz mode](docs/dry-run.png) |

- **Write and see.** Pause for a moment and your half-finished code runs on a small input. Every variable, array, tree and list is drawn, step by step,
  up to the line where it stops or crashes.
- **Run tests.** 170 questions come with hand-written cases plus 60 random ones. For any other question, paste the examples from its page and they become
  your tests, stored only on your computer.
- **Mistakes fixed at once.** Syntax errors are marked under a second after you type them, with the corrected line and a “Fix it” button (Ctrl or Cmd + `.`).
- **Claude while you write.** A short comment under the line it is about when you pause, a hint when you ask, answers about your own code. It never writes the solution. Turn it off
  for interview conditions.

## Install

You need two things: [Docker Desktop](https://www.docker.com/products/docker-desktop/), installed and running, and [Git](https://git-scm.com/downloads).
This works on macOS, Windows and Linux. Open a terminal (PowerShell on Windows) and run:

```
git clone https://github.com/AshmitSingh1999/prep-forge.git
cd prep-forge
docker compose up -d
```

Then open **http://localhost:3210**. The first start takes a few minutes because it builds the app; later starts take seconds.
The app asks for your language, daily hours and dates, then builds your plan.

No Git? On the GitHub page choose **Code > Download ZIP**, unzip it, open a terminal in that folder and run the last command.

### Everyday commands

Run these inside the `prep-forge` folder.

| To | Run |
|---|---|
| Start | `docker compose up -d` |
| Stop (progress is kept) | `docker compose down` |
| Get the latest version | `git pull` and then `docker compose up -d --build` |
| Back up your progress | `docker compose cp app:/app/data/prep.db prep-backup.db` |
| Restore a backup | `docker compose cp prep-backup.db app:/app/data/prep.db` and then `docker compose exec -u root app chown prep:prep /app/data/prep.db` |
| See what went wrong | `docker compose logs` |
| Delete everything, **including your progress** | `docker compose down -v` |

### Optional: turn on the AI features

Claude's comments in the editor and the Research page use Claude through your own account and count towards its usage. Sign in once:

```
docker compose exec app claude auth login
```

Everything else works without this.

### If something does not work

- **"Cannot connect to the Docker daemon":** Docker Desktop is not running. Open it, wait until it says it is running, and try again.
- **"Port is already allocated":** something else uses port 3210. Create a file named `.env` in the folder containing `PREP_PORT=4000`, run
  `docker compose up -d` again and open http://localhost:4000.
- **The page does not load:** give it half a minute, then check `docker compose ps`. It should say `healthy`.

Your progress and code stay on your computer; only what you use Claude for is sent to it. The app has no login, so it accepts connections only from the
computer it runs on. Code you write runs as a normal program, inside the container if you use Docker, so paste only code you trust.

## Run it without Docker

```
./start.sh
```

Needs Python 3.12+ and Node 20.9+, on macOS or Linux, plus the `claude` command, logged in, for the Claude features.
Progress is in `data/prep.db`. This is separate from the Docker copy, so pick one way and stay with it.

## What is where

| Path | What |
|---|---|
| `brainstorming/` | Original brief, every design decision, tracker inventory, research on common prep problems |
| `backend/app/` | FastAPI: importer, planner, reviews, editor engine (`judge.py`, `cpptrace.py`), Claude CLI wrapper |
| `frontend/` | Next.js interface |
| `content/` | Tracker workbook, question guides, pattern lessons, map cards |
| `Dockerfile`, `compose.yaml`, `docker/` | The Docker setup |
| `pipeline/` | Content formats (`FORMAT.md`) and the checks every guide must pass |

## Checks

For changing the code. Run `./start.sh` once first; it creates the Python environment these use.

```
(cd backend && .venv/bin/python -m pytest -q)      # app
backend/.venv/bin/python pipeline/verify.py        # question guides (needs clang++)
backend/.venv/bin/python pipeline/verify_lessons.py  # pattern lessons
backend/.venv/bin/python pipeline/verify_cards.py    # question cards on the maps
```

Pattern tiers are a judgement, not measured frequency. A guide is shown as tested only if its Python and C++ solutions pass the hand-written cases and agree with its first approach on 200 random ones.
