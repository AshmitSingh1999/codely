"use client";
import Link from "next/link";
import { useSettings } from "@/components/shell";
import { Load } from "@/components/ui";
import { day, Pace, useApi } from "@/lib/api";
import { PaceLine } from "../page";
type D = { solved: number; scheduled: number; avg_minutes: number | null; cold: number | null; due: number; pace: Pace; mistakes: Record<string, number>; topics: { topic: string; planned: number; solved: number; attempts: number; cold: number }[]; upcoming: { id: string; title: string; topic: string; due: string }[] };
export default function Progress() {
  const { s } = useSettings();
  const { data: d, error } = useApi<D>("/dashboard");
  if (!d) return <Load error={error} />;
  const max = Math.max(1, ...Object.values(d.mistakes)), any = Object.values(d.mistakes).some(Boolean);
  return <><header className="head"><div className="row between"><h1>Progress</h1><a className="btn" href="/api/export.xlsx">Export to Excel</a></div></header><PaceLine p={d.pace} />
    <dl className="stats"><div><dt>Questions tried</dt><dd>{d.solved}<small> of {d.scheduled} planned</small></dd></div><div><dt>Solved alone</dt><dd>{d.cold === null ? "–" : `${Math.round(d.cold)}%`}<small> of attempts</small></dd></div><div><dt>Average time</dt><dd>{d.avg_minutes === null ? "–" : Math.round(d.avg_minutes)}<small> min</small></dd></div><div><dt>Reviews due</dt><dd>{d.due}</dd></div></dl>
    <div className="cols"><section><h2>What goes wrong</h2>{any ? Object.entries(d.mistakes).map(([k, n]) => <div key={k} className="barrow"><span>{s.mistakes[k]}</span><div><i style={{ width: `${(n / max) * 100}%` }} /></div><b>{n}</b></div>) : <p className="dim">Log an attempt that needed help and its mistake type is counted here.</p>}</section>
      <section><h2>Coming up for review</h2>{d.upcoming.length ? <ul className="plainlist">{d.upcoming.map((u) => <li key={u.id}><Link href={`/questions/${u.id}`}>{u.title}</Link> <span className="dim">{day(u.due)}</span></li>)}</ul> : <p className="dim">Questions appear here after your first logged attempt.</p>}</section></div>
    <h2>By topic</h2><div className="scroll"><table><thead><tr><th>Topic</th><th>Tried</th><th>Planned</th><th>Solved alone</th></tr></thead><tbody>{d.topics.map((t) => <tr key={t.topic}><td>{t.topic}</td><td className="num">{t.solved}</td><td className="num">{t.planned}</td><td className="num">{t.attempts ? `${Math.round((t.cold / t.attempts) * 100)}%` : "–"}</td></tr>)}</tbody></table></div></>;
}
