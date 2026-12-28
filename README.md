# Codely

**Practise coding interviews with an editor that shows what your code does while you write it, and Claude beside you when you get stuck.**
Python or C++. Runs on your own computer.

![Typing a bug, seeing it in the live picture, and fixing it with Tab](docs/demo.gif)

## What it does

### See your code run while you write it

Pause for a moment and your code runs on a small input. Every variable, array, grid, tree, linked list and recursive call is drawn, and you can step through
it line by line. Unfinished code works too: the picture goes up to the line where it stops or crashes, and your answer is shown next to the correct one.

![A binary tree and the call stack, drawn from the code on the left](docs/live-tree.png)

### Claude finds the mistake in your logic, with a fix that has been tested

Once your code gives an answer, it is run against the question's tests by itself. If one fails, Claude reads the failing case and explains the mistake in a comment
under the line it is about. The suggested fix is run against the tests first, and you see it only if more of them pass. Press **Tab** to accept it.

![Claude explains a mistake and offers a fix that passes 64 of 64 tests](docs/logic-fix.png)

- It corrects your approach. It does not write unfinished code for you.
- Ask for a hint or type a question at any time. **Keep** turns a comment into a real one in your code.
- Switch comments off to practise under interview conditions.

### Syntax errors fixed as you type

<img src="docs/syntax-fix.png" width="480" alt="A missing semicolon with the corrected line and a Fix it button">

Missing semicolons, colons and brackets, `=` for `==`, mistyped names: the corrected line appears about a second after you stop typing. This uses the compiler, not Claude.

### Dry runs that quiz you

170 questions have solutions in both languages with recorded dry runs. Turn on **Quiz me** and it stops to ask what happens next. Try your own input too.

![A dry run asking for the next value in the table](docs/dry-run.png)

### Patterns, and a plan for every day

| Maps of how questions relate, what they test and where people slip | A plan for each day, with reviews when you are about to forget |
|---|---|
| ![Pattern map](docs/map.png) | ![Today's plan](docs/today.png) |

### Light on your Claude usage

Tests, syntax fixes and the live picture run on your computer and use no Claude at all. Claude is asked only when those cannot help, for example when a test fails, and
not again once everything passes. In our trial a comment took about 2 seconds and 1,500 to 2,200 tokens.

## Install

You need two things: [Docker Desktop](https://www.docker.com/products/docker-desktop/), installed and running, and [Git](https://git-scm.com/downloads).
This works on macOS, Windows and Linux. Open a terminal (PowerShell on Windows) and run:

```
git clone https://github.com/AshmitSingh1999/codely.git
cd codely
docker compose up -d
```

Then open **http://localhost:3210**. The first start takes a few minutes because it builds the app; later starts take seconds.
The app asks for your language, daily hours and dates, then builds your plan.

No Git? On the GitHub page choose **Code > Download ZIP**, unzip it, open a terminal in that folder and run the last command.

### Everyday commands

Run these inside the project folder.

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

### LeetCode's own tests

They are not included: LeetCode's terms forbid copying its content, and its full tests are not public. The 170 guided questions have their own hand-written and random
tests. For any other question, copy the examples from its page and paste them under **Your tests**; they stay on your computer.

### You installed this when it was called Prep Forge?

Stay in your existing folder and run `git pull`, then `docker compose up -d --build`. Do not clone it again: Docker ties your progress to the folder's name.

## Run it without Docker

```
./start.sh
```

Needs Python 3.12+ and Node 20.9+, on macOS or Linux, plus the `claude` command, logged in, for the Claude features.
To write C++ you also need a compiler: run `xcode-select --install` on a Mac, or install `g++` on Linux. The Docker version includes one.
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
