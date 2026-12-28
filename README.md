# Prep Forge

A study app that runs on your own computer. It plans each day toward your interview, teaches coding questions by pattern with step-by-step
dry runs, covers system design, and researches what is being asked now. Solutions come in Python and C++; you choose.

![Today: the plan for the day](docs/today.png)

| Pattern maps: how questions relate, what they test, where people slip | Dry runs that quiz you on the next step |
|---|---|
| ![Pattern map](docs/map.png) | ![Dry run in quiz mode](docs/dry-run.png) |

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

Research, Interview pack and mock feedback use Claude through your own account and count towards its usage. Sign in once:

```
docker compose exec app claude auth login
```

Everything else works without this.

### If something does not work

- **"Cannot connect to the Docker daemon":** Docker Desktop is not running. Open it, wait until it says it is running, and try again.
- **"Port is already allocated":** something else uses port 3210. Create a file named `.env` in the folder containing `PREP_PORT=4000`, run
  `docker compose up -d` again and open http://localhost:4000.
- **The page does not load:** give it half a minute, then check `docker compose ps`. It should say `healthy`.

Your progress stays on your computer. The app has no login, so it accepts connections only from the computer it runs on.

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
| `backend/app/` | FastAPI: importer, planner, reviews, tracer, Claude CLI wrapper |
| `frontend/` | Next.js interface |
| `content/` | Tracker workbook, question guides, pattern lessons, map cards, design lessons |
| `Dockerfile`, `compose.yaml`, `docker/` | The Docker setup |
| `pipeline/` | Content formats (`FORMAT.md`) and the checks every guide must pass |

## Checks

For changing the code. Run `./start.sh` once first; it creates the Python environment these use.

```
(cd backend && .venv/bin/python -m pytest -q)      # app
backend/.venv/bin/python pipeline/verify.py        # question guides (needs clang++)
backend/.venv/bin/python pipeline/verify_lessons.py  # pattern and design lessons
backend/.venv/bin/python pipeline/verify_cards.py    # question cards on the maps
```

Pattern tiers are a judgement, not measured frequency. A guide is shown as tested only if its Python and C++ solutions pass the hand-written cases and agree with its first approach on 200 random ones.
