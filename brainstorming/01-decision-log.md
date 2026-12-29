# Decision log

Design interview held on 28 Dec 2026. Each entry records the question as asked, every option offered, the recommendation, and the answer given. Answers typed in free text are quoted verbatim.

Summary table first, full entries below.

| # | Topic | Decision |
|---|---|---|
| Q1 | Target level | Senior SDE-3+ |
| Q2 | Daily time | Full-time prep, 6-8h daily |
| Q3 | Language | Both C++ and Python, chosen at first-run setup, changeable in Settings |
| Q4 | AI engine | Claude Code CLI, no API key |
| Q5 | Dates | 29 Dec 2026 to 27 Jan 2027, one light day a week |
| Q6 | Weak areas | DSA patterns, LLD, HLD |
| Q7 | Dry runs | Recorded real traces, plus custom inputs traced live |
| Q8 | Practice flow | Solve on LeetCode, log in the app |
| Q9 | Daily split | DSA-heavy weeks 1-2, design-heavy weeks 3-4 |
| Q10 | HLD/LLD curriculum | Researched and curated by Claude |
| Q11 | Tracking | App replaces the sheet, adaptive review intervals |
| Q12 | Research agent | All four modes |
| Q13 | DSA scope | Pattern-first units, related-question lists, relationship whiteboard |
| Q14 | Delivery | App and week 1 guides first, the rest in batches |
| Q15 | Guide contents | Full guide, tested code |
| Q16 | Replanning | Auto-replan each morning, ask before dropping |
| Q17 | Pattern tiers | Three tiers by frequency, about 175 questions |
| Q18 | Whiteboard | Variation tree and topic map, on an editable prefilled canvas |
| Q19 | Mocks and behavioral | Weekly mock, small story bank, AI feedback on mocks |
| Q20 | Stack | Next.js front end, FastAPI backend, SQLite, repo at `~/Desktop/prep-forge` |
| Q21 | C++ dry runs | Trace recorded from Python, mapped onto the C++ lines |

---

## Round 1

### Q1 - Target level
Which interview loop are we preparing for in 1 month? This decides whether the app covers only DSA or also LLD, system design (HLD) and behavioral.

- Mid-level SDE-2 (recommended): roughly 2-5 years experience, product companies; DSA core plus LLD, HLD and behavioral.
- Entry SDE-1 / new grad: DSA dominates, plus CS fundamentals and light LLD.
- Senior SDE-3+: system design and LLD get equal weight to DSA; DSA narrows to high-frequency patterns.
- DSA only for now: tracker, planner and dry-run guide only.

**Answer: Senior SDE-3+**

### Q2 - Daily time budget
How many hours can you realistically study per day over the next month?

- 3h weekdays, 6h weekends (recommended): about 110 hours in the month.
- 1-2h weekdays, 4h weekends: about 60 hours.
- Full-time prep, 6-8h daily: about 200 hours.
- Varies day to day: the app asks each morning.

**Answer: Full-time prep, 6-8h daily**

### Q3 - Solution language
Which language should all solutions, walkthroughs and dry runs be written in?

- Java (recommended)
- Python
- C++
- JavaScript / TypeScript

**Answer: Python.**

**Revised later the same day**, verbatim: "for language use both cpp and python give some toggler app level feature for choosing language at the time of initial setup of this application and can be changed from the settings"

Final decision: both C++ and Python. A first-run setup screen asks which to use; Settings can change it at any time; the choice applies across the whole app.

### Q4 - AI engine
How should the app get its intelligence (guides, dry runs, the research agent)?

- Claude Code CLI, no API key (recommended): guides generated once and stored locally; the research button runs the `claude` CLI headless on the existing subscription.
- Anthropic API key in the app: enables an in-app tutor chat; pay per use.
- Fully static, no AI at runtime.

**Answer: Claude Code CLI, no API key**

## Round 2

### Q5 - Dates
Should the 30-day plan start 29 Dec 2026 and target 27 Jan 2027, with one lighter day each week for catch-up and mocks?

- Yes, 29 Dec to 27 Jan (recommended)
- Same dates, no light days
- I have an interview already booked
- Flexible start

**Answer: Yes, 29 Dec to 27 Jan**

### Q6 - Where you stand (multi-select)
Which of these are currently weak?

- DSA patterns
- System design (HLD)
- Low-level design (LLD)
- Behavioral / leadership

**Answer: DSA patterns, Low-level design (LLD), System design (HLD)**. Behavioral was not selected.

### Q7 - Dry runs
How should the step-by-step visualiser be built?

- Real recorded traces (recommended): each solution is executed when the guide is generated and the app replays real program state.
- Recorded traces plus your own inputs: also runs locally on a custom input.
- Written walkthroughs only.

**Answer, verbatim: "go with both option 1 and 2"**, meaning recorded traces and custom inputs.

### Q8 - Practice flow
Where is code actually written when the plan gives a question?

- Solve on LeetCode, log in app (recommended): timer, progressive hints and guide in the app; self-rating feeds revision.
- Code editor inside the app.
- Both.

**Answer: Solve on LeetCode, log in app**

## Round 3

By this point the tracker had been inspected (see `02-tracker-inventory.md`).

### Q9 - Daily split
With DSA, HLD and LLD all weak and about 7 hours a day, how should a day be split?

- 4h DSA, 1.5h HLD, 1.5h LLD (recommended)
- DSA-heavy first 2 weeks, then design-heavy: weeks 1-2 about 5.5h DSA and 1.5h design; weeks 3-4 roughly 3h DSA and 4h design.
- Equal thirds
- Alternate days

**Answer: DSA-heavy first 2 weeks, then design-heavy**

### Q10 - Design curriculum
The sheet is DSA only. Should both design tracks be built from web research?

- Yes, research and curate both (recommended): HLD as about 12 building-block lessons plus about 15 classic designs; LLD as OOP/SOLID/design patterns plus about 12 machine-coding problems, each with cited sources.
- I will give you my own lists.
- Smaller core only: about 8 HLD designs and 6 LLD problems.

**Answer: Yes, research and curate both**

### Q11 - Tracking
The sheet defines a method (cold solve Y/N, minutes, mistake type, reviews after 3, 10 and 21 days, 35 minutes per Medium). Should the app import it once and become the single place progress is tracked?

- Yes, app replaces the sheet (recommended): same fields and fixed intervals.
- Keep both in sync.
- App with smarter review scheduling: import once, intervals adapt to performance.

**Answer: App with smarter review scheduling**

### Q12 - Research agent (multi-select)
What should "Run research" look for?

- Trending system design questions
- Recent interview experiences
- New DSA questions and patterns
- Company-specific briefing

**Answer: all four**

## Round 4

### Q13 - DSA scope for the month
The sheet has 350 planned questions; the chosen split gives about 108 DSA hours, realistically 160-180 questions with reviews.

- Basics + Core, pattern-first (recommended)
- Basics + one or two per pattern
- Try for Basics + Core + Depth

**Answer, verbatim:** "i want something  like at the time of studying , maybe i study and solve the 1-2  must do basic first , 1 hard , then there should shome feature like pattern wise i can see in a  list of 10 possible question for that pattern , how all the question is interralted with each other commen some representation on white board how all the question are interealted ."

Read as: the pattern is the unit of study. For each pattern, 1-2 must-do basics, then 1 hard; a list of about 10 related questions per pattern; a whiteboard view showing how questions relate. Confirmed through Q17 and Q18.

### Q14 - Delivery
The plan starts the next day, but writing and testing hundreds of guides takes many hours.

- App + week 1 first, rest in batches (recommended): later guides arrive at least a week ahead of the schedule.
- Everything before I start.
- App first, guides on demand.

**Answer: App + week 1 first, rest in batches**

### Q15 - Guide contents and accuracy
Should every DSA guide contain how to spot the pattern, three levels of hints, brute-force then optimal approaches with complexity, the dry-run player, common mistakes and follow-ups, and be published only after its optimal solution passes tests and matches brute force on random inputs?

- Yes, full guide with tested code (recommended)
- Optimal solution only
- Full guide, plus source links

**Answer: Yes, full guide with tested code**

### Q16 - Replanning
When a day goes off plan, should the app rebuild the remaining days each morning?

- Yes, auto-replan each morning (recommended): lowest-priority questions drop first if behind.
- Fixed calendar.
- Auto-replan, but ask before dropping.

**Answer: Auto-replan, but ask before dropping**

## Round 5

### Q17 - Pattern units and tiers
113 patterns at 3 questions each is about 340, more than fits. Should patterns be ranked by how often they are asked?

- Yes, three tiers by frequency (recommended): top ~45 patterns get 2 basics + 1 hard; next ~40 get 1 basic; rarest ~28 (digit DP, bridges, binary lifting and similar) are lesson-only until after the month. About 175 questions. Any pattern can be moved between tiers in the app.
- All 113 patterns, 1 basic + 1 hard: about 226 questions.
- Top 60 patterns only, full depth.

**Answer: Yes, three tiers by frequency**

### Q18 - Relationship whiteboard
How should the app show how questions relate?

- Both views (recommended): inside each pattern a variation tree (base question, then each related question labelled with what changes); per topic a zoomable map coloured by progress.
- Variation tree only.
- One global map.
- Free-form whiteboard.

**Answer, verbatim:** "go with 1 with a canvas where everything is prefilled and i can also do the changes like typing my understanding on maybe anything and everything is saved locally"

Final decision: both views, drawn on canvases that arrive prefilled and can be edited (own notes on anything), saved locally.

### Q19 - Mocks and behavioral
Should the weekly light day hold one timed mock (two unseen Mediums at 35 minutes each plus one design prompt self-graded against a rubric), with behavioral kept to a story bank of about 8 stories in week 3?

- Yes, weekly mock + small story bank (recommended): no AI grading.
- Add AI feedback on mocks: paste code or design notes for a written review through the `claude` CLI.
- Mocks only, skip behavioral.

**Answer: Add AI feedback on mocks**

### Q20 - Tech stack and location
- React + TypeScript with a Node server, SQLite, repo at `Desktop/prep-forge` (recommended)
- Same stack, different name
- Python backend instead: FastAPI.

**Answer: Python backend instead.** Followed by, verbatim: "use nextjs , fastapi python for backend"

Final decision: Next.js (TypeScript) front end, FastAPI backend, SQLite, repo at `~/Desktop/prep-forge`. The name is a working name.

## Round 6

### Q21 - C++ dry runs
Raised by the Q3 revision. Recording real step-by-step state is simple for Python but needs a debugger for C++.

- Shared trace mapped to C++ (recommended): the trace is recorded from the equivalent Python solution and each step is highlighted on the matching C++ line; both solutions are checked to give identical answers on the same inputs.
- Real C++ debugger traces.
- Dry runs in Python only.

**Answer: Shared trace mapped to C++**

---

## Assumptions made without asking

Listed in the approved plan; none was objected to.

1. `~/Desktop/Prep/dsa_patterns.todo` is used only as one input when ranking pattern frequency. It is not imported.
2. Optional (50) and "Not in plan" (403) questions appear in related lists and on canvases, without full guides unless requested.
3. Custom-input dry runs execute only the stored, tested solution for that question, not arbitrary typed code.
4. The server listens on 127.0.0.1 only. Network use is limited to the research agent and mock feedback, through the `claude` CLI.
5. Dark, dense, keyboard-friendly interface; no login.

## Deferred

- Automating the research agent on a schedule.
- Hosting or multi-user use.
- Full guides for Depth, Optional and "Not in plan" questions beyond what the tiers schedule.
- Renaming the project.

## Decisions after the first release (28 Dec 2026)

| Asked for | What was done |
|---|---|
| Content for the next days, and "plan everything for future also" | Every scheduled guide, all 113 pattern lessons and all design lessons are written. The plan now continues past the target date with the rest of the tracker. Questions beyond the month's must-dos have no guide yet. |
| Docker, so anyone can install it | One container, reachable only from the same computer. Plan dates are chosen at setup, and "today" follows the browser's time zone. |
| Better interface, with research | Research on algorithm visualisation found that watching alone rarely helps and answering questions does, so dry runs gained "Quiz me". The whole interface was redesigned. |
| Whiteboard with 2-3 points per question | Each card says how the question relates, what it tests and what to watch out for. |
| Use the Crewdeck plugin | Interview pack follows its company-researcher and interview-coach instructions when the plugin is installed, and works without it. |
| Make the repository public | Done at the owner's request. |

## DSA only, with a live editor (28 Dec 2026)

| Asked for | What was done |
|---|---|
| Focus only on DSA; remove system design, mock interviews, stories and the interview pack | Removed from the app and the plan. Anything already finished or written stays in the database and the Excel export. The month's must-dos now all fit at 7 hours a day. |
| A built-in editor that runs my code, connected to Claude, with hints and thoughts while writing | Editor for Python and C++ with tests. Claude comments after a pause (at most every 20 seconds, can be switched off), gives hints and answers questions, and never writes the solution. |
| A picture of whatever I am writing, in parallel | The code runs after each pause and every step is drawn. C++ is followed directly: a parser adds a recorder call before each statement. |
| Get everything about the question, such as test cases, from LeetCode | Not downloaded: LeetCode's terms forbid scraping, its content is copyrighted, and its judge tests are not public. Instead, examples you copy from the page become tests, kept on your computer. |
| Claude's suggestions as comments in the editor, and instant fixes for syntax errors | Comments appear under the line they are about and enter the code only with "Keep". Fixes come from the compiler or tested rules in under a second; Claude is asked only when those have none, and never fills in missing logic. |
| Check my logic against the solution and suggest fixes for my mistakes | Code that returns an answer is run against the question's tests by itself. If one fails, Claude gets the failing case and proposes the smallest correction to that approach, shown only if more tests pass with it. This replaces "never writes the solution": it corrects mistakes, but still does not write unfinished code. |
| Tab to fix; faster; less usage | Tab applies the fixes on screen. A `claude` process waits ready, prompts are shorter, C++ headers are precompiled, and Claude is not called when the local checks are enough. |
| Rename to Codely, no brown | New name, icon and a blue-violet theme. Data files and Docker volumes keep their names so nobody loses progress. |

## Structure and documentation (29 Dec 2026)

| Asked for | What was done |
|---|---|
| Make sure the code follows an architecture, and document it clearly | The code did not have one yet: a single file held all 35 endpoints. The backend is now split into `core`, `study`, `engine`, `ai` and `api`, and the editor page into one hook per concern. The app works as before, except that asking for a hint no longer clears a question you are typing. Tests keep the layers and the endpoint list true. `ARCHITECTURE.md`, `CONTRIBUTING.md` and `docs/API.md` are new, and `./check.sh` runs every check. |
