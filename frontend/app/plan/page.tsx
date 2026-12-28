"use client";
import Link from "next/link";
import { useState } from "react";
import { Load } from "@/components/ui";
import { call, day, href, hrs, KIND, Pace, QueueItem, useApi } from "@/lib/api";
import { PaceLine } from "../page";

type Day = { date: string; number: number; light: boolean; minutes: number; items: { track: string; kind: string; ref: string; title: string; minutes: number }[] };
type Plan = { calendar: Day[]; unfit_minutes: number; proposal: QueueItem[]; dropped: QueueItem[]; pace: Pace; today: string };

export default function PlanPage() {
  const { data: p, error, setData } = useApi<Plan>("/plan");
  const [keep, setKeep] = useState<Set<number>>(new Set());
  const [err, setErr] = useState("");
  if (!p) return <Load error={error} />;
  const act = (path: string, ids: number[]) => call<Plan>(path, "POST", { ids }).then((d) => { setData(d); setKeep(new Set()); setErr(""); }, (e) => setErr(e.message));
  const drop = p.proposal.filter((x) => !keep.has(x.id));
  return (
    <>
      <header className="head"><h1>Month plan</h1><p className="dim">A forecast at your normal hours. It reworks itself as you log progress, and assumes each new question returns twice for review.</p></header>
      <PaceLine p={p.pace} />
      {p.proposal.length > 0 && <section className="panel"><h2>{hrs(p.unfit_minutes)} of work does not fit</h2>
        <p>These are the lowest-priority items. Untick any you want to keep; if you keep some, the plan will stay over-full and later items slip past the end.</p>
        <div className="picklist">{p.proposal.map((x) => <label key={x.id}><input type="checkbox" checked={!keep.has(x.id)} onChange={() => setKeep((k) => { const n = new Set(k); if (!n.delete(x.id)) n.add(x.id); return n; })} />
          <span className={`kind ${x.track}`}>{KIND[x.kind]}</span>{x.title}<span className="num dim">{x.minutes} min</span></label>)}</div>
        <button className="primary" disabled={!drop.length} onClick={() => act("/plan/drop", drop.map((x) => x.id))}>Drop {drop.length} items from the month</button></section>}
      {err && <p className="error" role="alert">{err}</p>}
      <div className="cal">{p.calendar.map((d) => {
        const rev = d.items.filter((i) => i.kind === "review").length;
        return <section key={d.date} className={d.date === p.today ? "today" : ""}><h3>Day {d.number} <span className="dim">{day(d.date)}{d.light && ", light"}</span></h3>
          <p className="dim small">{hrs(d.minutes)}{rev > 0 && `, ${rev} reviews`}</p>
          <ul>{d.items.filter((i) => i.kind !== "review").map((i) => <li key={i.kind + i.ref} className={i.track}><Link href={href(i)}>{i.title}</Link></li>)}</ul></section>;
      })}</div>
      {p.dropped.length > 0 && <details><summary>{p.dropped.length} dropped items</summary><div className="picklist">{p.dropped.map((x) => <div key={x.id}><span className={`kind ${x.track}`}>{KIND[x.kind]}</span><Link href={href(x)}>{x.title}</Link><button onClick={() => act("/plan/restore", [x.id])}>Restore</button></div>)}</div>
        <button onClick={() => act("/plan/restore", p.dropped.map((x) => x.id))}>Restore all</button></details>}
    </>
  );
}
