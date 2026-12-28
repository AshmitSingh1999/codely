"use client";
import { useEffect, useState } from "react";
import { Diff, Load } from "@/components/ui";
import { call, day, useApi } from "@/lib/api";

type V = { verdict: string; comments: string[]; question?: string };
type Mock = { id: number; date: string; finished: number; design: string; design_title: string; questions: { id: string; title: string; url: string; difficulty: string }[]; answers: Record<string, string>; scores: Record<string, number>; job: { status: string; error: string | null; result: { overall: string; coding: V[]; design: V; next_steps: string[] } | null } | null };
const RUBRIC: [string, string][] = [["understand", "Clarified the problem before starting"], ["approach", "Explained the approach and its cost first"], ["code", "Code was correct and readable"], ["test", "Tested edge cases unprompted"], ["requirements", "Design: pinned down requirements and scale"], ["tradeoffs", "Design: justified choices with trade-offs"], ["depth", "Design: went deep on the hardest part"]];

function Timer({ minutes, label }: { minutes: number; label: string }) {
  const [end, setEnd] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  useEffect(() => { if (!end) return; const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t); }, [end]);
  const left = end ? Math.max(0, end - now) : minutes * 60000;
  return <div className="row"><span className={`clock${left === 0 ? " over" : ""}`}>{String(Math.floor(left / 60000)).padStart(2, "0")}:{String(Math.floor(left / 1000) % 60).padStart(2, "0")}</span><button onClick={() => { const n = Date.now(); setNow(n); setEnd(end ? null : n + minutes * 60000); }}>{end ? "Reset" : `Start ${label}`}</button>{left === 0 && <span className="bad">Time is up. Stop writing.</span>}</div>;
}

function One({ m, reload }: { m: Mock; reload: () => Promise<void> }) {
  const [a, setA] = useState(m.answers);
  const [sc, setSc] = useState(m.scores);
  const [msg, setMsg] = useState("");
  const body = JSON.stringify({ answers: a, scores: sc });
  const [saved, setSaved] = useState(body);
  useEffect(() => { if (body === saved) return; const t = setTimeout(() => call(`/mocks/${m.id}`, "PUT", JSON.parse(body)).then(() => { setSaved(body); setMsg("Saved"); }, (e) => setMsg(`Not saved: ${e.message}`)), 700); return () => clearTimeout(t); }, [body, saved, m.id]);
  const save = (finish: boolean) => call(`/mocks/${m.id}`, "PUT", { answers: a, scores: sc, finish }).then(() => setSaved(body));
  const act = (p: Promise<unknown>) => p.then(() => { setMsg(""); return reload(); }, (e) => setMsg(e.message));
  const r = m.job?.result;
  return <>
    {m.questions.map((q, i) => <section className="panel" key={q.id}><h2>Coding {i + 1}: {q.title} <Diff d={q.difficulty} /></h2><div className="row"><a className="btn" href={q.url} target="_blank" rel="noreferrer">Open question ↗</a><Timer minutes={35} label="35 minutes" /></div>
      <label className="note"><span>Paste your code</span><textarea rows={8} className="mono" spellCheck={false} value={a[`q${i + 1}`] ?? ""} onChange={(e) => setA({ ...a, [`q${i + 1}`]: e.target.value })} /></label></section>)}
    <section className="panel"><h2>{m.design_title}</h2><Timer minutes={45} label="45 minutes" /><p className="dim">Answer aloud as if someone is listening, and note the key points here.</p><label className="note"><span>Design notes</span><textarea rows={10} value={a.design ?? ""} onChange={(e) => setA({ ...a, design: e.target.value })} /></label></section>
    <section className="panel"><h2>Score yourself</h2>{RUBRIC.map(([k, t]) => <div key={k} className="row between"><span>{t}</span><div className="seg" role="radiogroup" aria-label={t}>{["No", "Partly", "Yes"].map((x, v) => <button key={x} role="radio" aria-checked={sc[k] === v} className={sc[k] === v ? "on" : ""} onClick={() => setSc({ ...sc, [k]: v })}>{x}</button>)}</div></div>)}</section>
    <div className="row">{!m.finished && <button className="primary" onClick={() => act(save(true))}>Finish mock</button>}
      <button disabled={m.job?.status === "running"} onClick={() => act(save(false).then(() => call(`/mocks/${m.id}/feedback`, "POST")))}>{m.job?.status === "running" ? "Writing feedback…" : r ? "Get feedback again" : "Get AI feedback"}</button><span role="status" className="dim">{msg}</span></div>
    {m.job?.error && <p className="error">{m.job.error}</p>}
    {r && <section className="panel"><h2>Feedback</h2><p>{r.overall}</p>{r.coding.map((c, i) => <div key={i}><h3>{c.question}: {c.verdict}</h3><ul>{c.comments.map((x) => <li key={x}>{x}</li>)}</ul></div>)}<h3>Design: {r.design.verdict}</h3><ul>{r.design.comments.map((x) => <li key={x}>{x}</li>)}</ul><h3>Do next</h3><ul>{r.next_steps.map((x) => <li key={x}>{x}</li>)}</ul></section>}</>;
}

export default function MockPage() {
  const { data, error, reload } = useApi<Mock[]>("/mocks");
  const [err, setErr] = useState("");
  const busy = !!data?.some((m) => m.job?.status === "running");
  useEffect(() => { if (!busy) return; const t = setInterval(reload, 4000); return () => clearInterval(t); }, [busy, reload]);
  if (!data) return <Load error={error} />;
  const open = data.some((m) => !m.finished);
  return <><header className="head"><h1>Mock interview</h1><p className="dim">Two unseen Mediums at 35 minutes each and one 45-minute design, planned for each light day. Work without hints, and talk out loud.</p></header>
    {!open && <button className="primary" onClick={() => call("/mocks", "POST").then(() => { setErr(""); return reload(); }, (e) => setErr(e.message))}>Set up a mock</button>}{err && <p className="error" role="alert">{err}</p>}
    {data.map((m, i) => (i === 0 && !m.finished ? <One key={m.id} m={m} reload={reload} /> : <details key={m.id} open={i === 0}><summary>Mock from {day(m.date)}</summary><One m={m} reload={reload} /></details>))}</>;
}
