"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Player } from "@/components/player";
import { Workbench } from "@/components/workbench/workbench";
import { useLang, useSettings } from "@/components/shell";
import { Code, Diff, Load, Md, Note, Points } from "@/components/ui";
import { call, day, Draft, Guide, Lang, MyTest, Q, useApi } from "@/lib/api";

type Attempt = { id: number; date: string; minutes: number; outcome: string; mistake: string | null; note: string };
type Full = Q & {
  starters: Record<Lang, string>;
  drafts: Partial<Record<Lang, Draft>>;
  tests: MyTest[];
  content: Guide | null;
  note_mine: string;
  review: { due: string; interval: number } | null;
  attempts: Attempt[];
  spot: string | null;
  action: string | null;
  premium: number;
};
type Clock = { start: number | null; acc: number };
const LIMIT: Record<string, number> = { Easy: 20, Medium: 35, Hard: 50 };
const OUT = { cold: "Solved it alone", hint: "Needed a hint", failed: "Could not solve it" };

function useClock(id: string) {
  const key = `clock:${id}`;
  const [c, setC] = useState<Clock>(() => {
    try {
      return JSON.parse(localStorage.getItem(key) ?? "") as Clock;
    } catch {
      return { start: null, acc: 0 };
    }
  });
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!c.start) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [c.start]);
  const set = (x: Clock) => {
    setC(x);
    setNow(Date.now());
    if (x.start || x.acc) localStorage.setItem(key, JSON.stringify(x));
    else localStorage.removeItem(key);
  };
  const ms = c.acc + (c.start ? Math.max(0, now - c.start) : 0);
  return {
    ms,
    running: !!c.start,
    toggle: () => set(c.start ? { start: null, acc: c.acc + Date.now() - c.start } : { start: Date.now(), acc: c.acc }),
    reset: () => set({ start: null, acc: 0 }),
  };
}

function Practice({ q, onLogged }: { q: Full; onLogged: () => void }) {
  const { s } = useSettings();
  const g = q.content;
  const clock = useClock(q.id);
  const [hints, setHints] = useState(0);
  const [open, setOpen] = useState(false);
  const [helped, setHelped] = useState(false);
  const onHelped = useCallback(() => setHelped(true), []);
  const [outcome, setOutcome] = useState<keyof typeof OUT | null>(null);
  const [mins, setMins] = useState<number | null>(null);
  const [mistake, setMistake] = useState("");
  const [trigger, setTrigger] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const m = Math.floor(clock.ms / 60000),
    limit = LIMIT[q.difficulty];
  const minutes = mins ?? Math.max(1, Math.round(clock.ms / 60000));
  // Opening the solution may just mean comparing answers, so then the outcome has to be chosen.
  const picked = outcome ?? (open ? null : hints || helped ? "hint" : "cold");
  const log = async () => {
    try {
      const r = await call<{ due: string; interval: number }>(`/questions/${q.id}/attempts`, "POST", {
        minutes,
        outcome: picked,
        hint_level: open ? 4 : Math.max(hints, helped ? 1 : 0),
        mistake: picked === "cold" ? null : mistake || null,
        trigger_note: trigger,
      });
      clock.reset();
      setErr("");
      setMsg(`Logged. It comes back on ${day(r.due)}.`);
      setMins(null);
      setOutcome(null);
      setMistake("");
      setHelped(false);
      onLogged();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const lang = useLang();
  const [drafts, setDrafts] = useState(q.drafts); // kept here so that switching language and back finds what you wrote
  const onDraft = useCallback((l: Lang, d: Draft) => setDrafts((x) => ({ ...x, [l]: d })), []);
  const [tab, setTab] = useState(1);
  const idx = g ? Math.min(tab, g.approaches.length - 1) : 0;
  return (
    <>
      <div className="row timer">
        <span className={`clock${m >= limit ? " over" : ""}`} aria-label="Time spent">
          {String(m).padStart(2, "0")}:{String(Math.floor(clock.ms / 1000) % 60).padStart(2, "0")}
        </span>
        <button className="primary" onClick={clock.toggle}>
          {clock.running ? "Pause" : clock.ms ? "Resume" : "Start timer"}
        </button>
        <a className="btn" href={q.url} target="_blank" rel="noreferrer">
          Read the full question ↗
        </a>
        <span className="dim">
          {m >= limit
            ? `Past the ${limit}-minute target. Stop and read the solution.`
            : m >= limit / 2
              ? "Stuck? Take a hint now rather than burning the rest of the time."
              : `Aim for ${limit} minutes.`}
        </span>
      </div>
      {!!q.premium && <p className="dim">This one needs LeetCode Premium. {q.note}</p>}
      <Workbench
        key={lang}
        q={q}
        kept={drafts[lang]}
        onDraft={onDraft}
        lang={lang}
        minutes={m}
        onStart={() => {
          if (!clock.running && !clock.ms) clock.toggle();
        }}
        onHelped={onHelped}
      />
      <section className="panel practice">
        {g?.verified && (
          <div className="hints">
            {g.hints.slice(0, hints).map((h, i) => (
              <div key={i} className="hint">
                <b>Hint {i + 1}</b>
                <Md>{h}</Md>
              </div>
            ))}
            <div className="row">
              {hints < 3 && <button onClick={() => setHints(hints + 1)}>Show hint {hints + 1} of 3</button>}
              {!open && <button onClick={() => setOpen(true)}>Show the solution</button>}
            </div>
          </div>
        )}
        <fieldset>
          <legend>Log this attempt</legend>
          {helped && !outcome && !open && (
            <p className="dim small">
              Claude helped along the way, so this starts as “Needed a hint”. Change it if that is not fair.
            </p>
          )}
          <div className="row">
            <div className="seg" role="radiogroup" aria-label="How did it go?">
              {(Object.keys(OUT) as (keyof typeof OUT)[]).map((o) => (
                <button
                  key={o}
                  role="radio"
                  aria-checked={picked === o}
                  className={picked === o ? "on" : ""}
                  onClick={() => setOutcome(o)}
                >
                  {OUT[o]}
                </button>
              ))}
            </div>
            <label className="inline">
              Minutes{" "}
              <input type="number" min={1} max={600} value={minutes} onChange={(e) => setMins(+e.target.value)} />
            </label>
          </div>
          {picked && picked !== "cold" && (
            <label className="inline">
              What went wrong?{" "}
              <select value={mistake} onChange={(e) => setMistake(e.target.value)}>
                <option value="">Choose one</option>
                {Object.entries(s.mistakes).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="inline grow">
            What gave the pattern away?{" "}
            <input
              value={trigger}
              onChange={(e) => setTrigger(e.target.value)}
              placeholder="For next time you see something like this"
            />
          </label>
          <div className="row">
            <button className="primary" disabled={!picked || !(minutes >= 1 && minutes <= 600)} onClick={log}>
              Log attempt
            </button>
            {!picked && <span className="dim">Choose how it went first.</span>}
            {msg && <span role="status">{msg}</span>}
            {err && (
              <span className="error" role="alert">
                {err}
              </span>
            )}
          </div>
        </fieldset>
      </section>
      {!g && (
        <p className="dim">
          No guide has been written for this question yet. {q.action && `The pattern is “${q.pattern}”: ${q.action}`}
        </p>
      )}
      {g && !g.verified && (
        <p className="warn">This guide failed its automated checks, so its solution is hidden. {g.problem}</p>
      )}
      {g?.verified && open && (
        <>
          <h2>Why this pattern</h2>
          <p>
            <Link href={`/patterns/${q.pattern_id}`}>{q.pattern}</Link>
          </p>
          <Md>{g.spot}</Md>
          {q.card && (
            <div className="panel">
              <h2>Where it fits</h2>
              <Points card={q.card} />
              <Link className="btn" href={`/canvas/pattern/${q.pattern_id}`}>
                See it on the map
              </Link>
            </div>
          )}
          <h2>Solutions</h2>
          <div className="tabs" role="tablist">
            {g.approaches.map((a, i) => (
              <button
                key={a.name}
                role="tab"
                aria-selected={idx === i}
                className={idx === i ? "on" : ""}
                onClick={() => setTab(i)}
              >
                {a.name}
              </button>
            ))}
          </div>
          <Md>{g.approaches[idx].idea}</Md>
          <p>
            Time <strong>{g.approaches[idx].time}</strong>, space <strong>{g.approaches[idx].space}</strong>
          </p>
          <h3>Dry run</h3>
          <Player key={`${q.id}-${idx}`} qid={q.id} guide={g} index={idx} />
          <details>
            <summary>Code on its own</summary>
            <Code code={g.approaches[idx][lang]} lang={lang} />
          </details>
          <div className="cols">
            <section>
              <h2>Common mistakes</h2>
              {g.mistakes.map((x) => (
                <Md key={x}>{`- ${x}`}</Md>
              ))}
            </section>
            <section>
              <h2>Follow-ups</h2>
              {g.followups.map((x) => (
                <Md key={x}>{`- ${x}`}</Md>
              ))}
            </section>
          </div>
          {g.tested && (
            <p className="dim small">
              Python and C++ both passed {g.tested.hand} hand-written and {g.tested.random} random cases, checked
              against brute force.
            </p>
          )}
        </>
      )}
    </>
  );
}

export default function QuestionPage() {
  const { id } = useParams<{ id: string }>();
  const { data: q, error, reload } = useApi<Full>(`/questions/${id}`);
  if (!q || q.id !== id) return <Load error={error} />;
  return (
    <>
      <header className="head">
        <p className="eyebrow">
          {q.topic}
          {q.lc !== "-" && `, LeetCode ${q.lc}`}
        </p>
        <h1>
          {q.title} <Diff d={q.difficulty} />
        </h1>
        {q.content?.verified && <p>{q.content.summary}</p>}
        {q.review && <p className="dim">Next review {day(q.review.due)}.</p>}
      </header>
      <Practice key={q.id} q={q} onLogged={reload} />
      <Note
        key={`n${q.id}`}
        kind="question"
        id={q.id}
        initial={q.note_mine}
        label="My understanding"
        placeholder="How would you explain this to someone else?"
      />
      {q.attempts.length > 0 && (
        <>
          <h2>Past attempts</h2>
          <ul>
            {q.attempts.map((a) => (
              <li key={a.id}>
                {day(a.date)}: {OUT[a.outcome as keyof typeof OUT].toLowerCase()} in {Math.round(a.minutes)} min
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
