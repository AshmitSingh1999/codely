"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useLang } from "@/components/shell";
import { Code, Diff, Load, Md, Note, Points } from "@/components/ui";
import { call, Card, Q, slug, useApi } from "@/lib/api";

type Lesson = {
  idea: string;
  signals: string[];
  not_when: string[];
  template: { python: string; cpp: string };
  template_notes: string;
  pitfalls: string[];
  base: string;
  relations: { from: string; to: string; change: string }[];
};
type P = {
  id: string;
  topic: string;
  name: string;
  spot: string | null;
  action: string | null;
  cost: string | null;
  tier: string;
  in_sheet: number;
  lesson: Lesson | null;
  questions: Q[];
  cards: Record<string, Card>;
  note: string;
  done: boolean;
};
const ROLE: Record<string, string> = { basic: "Must-do", hard: "Hard", stretch: "Stretch" };
export const STATUS = { new: "Not tried", shaky: "Shaky", learning: "Learning", solid: "Solid" };

export default function PatternPage() {
  const { id } = useParams<{ id: string }>();
  const lang = useLang();
  const { data: p, error, setData } = useApi<P>(`/patterns/${id}`);
  const [err, setErr] = useState("");
  if (!p) return <Load error={error} />;
  const l = p.lesson,
    change = Object.fromEntries((l?.relations ?? []).map((r) => [r.to, r.change]));
  const act = (x: Promise<unknown>) =>
    x
      .then(() => call<P>(`/patterns/${id}`))
      .then(
        (d) => {
          setData(d);
          setErr("");
        },
        (e) => setErr(e.message),
      );
  return (
    <>
      <header className="head">
        <p className="eyebrow">
          <Link href="/patterns">Patterns</Link> / <Link href={`/canvas/topic/${slug(p.topic)}`}>{p.topic}</Link>
        </p>
        <h1>{p.name}</h1>
        <div className="row">
          <Link className="btn primary" href={`/canvas/pattern/${p.id}`}>
            Open the question map
          </Link>
          <button onClick={() => act(call("/items/complete", "POST", { kind: "lesson", ref: p.id, done: !p.done }))}>
            {p.done ? "Lesson done ✓ (undo)" : "Mark lesson done"}
          </button>
          {!!p.in_sheet && (
            <label className="inline">
              Tier{" "}
              <select
                value={p.tier}
                onChange={(e) => act(call(`/patterns/${id}/tier`, "PUT", { tier: e.target.value }))}
              >
                <option>A</option>
                <option>B</option>
                <option>C</option>
              </select>
            </label>
          )}
        </div>
        {err && (
          <p className="error" role="alert">
            {err}
          </p>
        )}
      </header>
      {l && <Md>{l.idea}</Md>}
      <dl className="facts">
        {p.spot && (
          <>
            <dt>Spot it</dt>
            <dd>{p.spot}</dd>
          </>
        )}
        {p.action && (
          <>
            <dt>Do this</dt>
            <dd>{p.action}</dd>
          </>
        )}
        {p.cost && (
          <>
            <dt>Usual cost</dt>
            <dd>{p.cost}</dd>
          </>
        )}
      </dl>
      {l ? (
        <>
          <div className="cols">
            <section>
              <h2>Signals in the question</h2>
              <ul>
                {l.signals.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </section>
            <section>
              <h2>Look-alikes</h2>
              <ul>
                {l.not_when.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </section>
          </div>
          <h2>Template</h2>
          <Code code={l.template[lang]} lang={lang} />
          <Md>{l.template_notes}</Md>
          <h2>Pitfalls</h2>
          <ul>
            {l.pitfalls.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </>
      ) : (
        <p className="dim">
          The full lesson for this pattern has not been written yet. The guidance above comes from your tracker.
        </p>
      )}
      <h2>Questions for this pattern</h2>
      <div className="qcards">
        {p.questions.map((q) => (
          <article key={q.id} className="tile">
            <div className="row between">
              <Link href={`/questions/${q.id}`}>
                <strong>{q.title}</strong>
              </Link>
              <Diff d={q.difficulty} />
            </div>
            <p className="meta">
              <span className={`st ${q.status}`}>{STATUS[q.status]}</span>
              {q.role && <span className="pill">{ROLE[q.role]}</span>}
              {!q.role && q.section === "Not in plan" && <span>Extra</span>}
              {q.guide === "ready" && <span>Tested guide</span>}
            </p>
            {p.cards[q.id] ? (
              <Points card={p.cards[q.id]} />
            ) : (
              <p className="dim">{l?.base === q.id ? "Starting point" : (change[q.id] ?? q.note ?? "")}</p>
            )}
          </article>
        ))}
      </div>
      <Note
        key={p.id}
        kind="pattern"
        id={p.id}
        initial={p.note}
        label="My understanding"
        placeholder="Explain this pattern in your own words."
      />
    </>
  );
}
