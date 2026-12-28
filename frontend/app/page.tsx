"use client";
import Link from "next/link";
import { useState } from "react";
import { useSettings } from "@/components/shell";
import { Diff, Load } from "@/components/ui";
import { call, day, href, hrs, Item, KIND, Pace, QueueItem, useApi } from "@/lib/api";

type Today = { date: string; number: number; total: number; light: boolean; hours: number | null; items: Item[]; starts_in: number; pace: Pace; due: number; proposal: QueueItem[] };

export function PaceLine({ p }: { p: Pace }) {
  const d = p.delta_hours;
  return <p className="pace"><strong className={d < -3 ? "bad" : ""}>{Math.abs(d) < 0.5 ? "On pace" : d > 0 ? `${d}h ahead` : `${-d}h behind`}</strong> for {day(p.end)}. {p.done_hours} of {p.total_hours} planned hours done, {p.days_left} days left.</p>;
}

export default function TodayPage() {
  const { s } = useSettings();
  const { data: t, error, setData } = useApi<Today>("/today");
  const [hours, setHours] = useState<number | null>(null);
  const [edit, setEdit] = useState(false);
  const [err, setErr] = useState("");
  if (!t) return <Load error={error} />;
  const h = hours ?? t.hours ?? s.hours;
  const act = (p: Promise<Today>) => p.then((d) => { setData(d); setErr(""); setEdit(false); }, (e) => setErr(e.message));
  const tick = (i: Item) => act(call("/items/complete", "POST", { kind: i.kind, ref: i.ref, done: !i.done }).then(() => call<Today>("/today")));
  const left = t.items.filter((i) => !i.done), next = left[0];
  const mins = (x: Item[]) => x.reduce((a, i) => a + i.minutes, 0);
  return (
    <>
      <header className="head"><h1>{t.starts_in > 0 ? `Day 1 is ${day(t.date)}` : `Day ${t.number} of ${t.total}`}</h1>
        <p className="dim">{t.starts_in > 0 ? "You can plan it now and start early if you like." : day(t.date, { weekday: "long", day: "numeric", month: "long" })}{t.light && " This is a light day: one mock interview, reviews and catch-up."}</p></header>
      {t.starts_in === 0 && <PaceLine p={t.pace} />}
      {t.proposal.length > 0 && <p className="warn">The month is over-full by {hrs(mins(t.proposal as unknown as Item[]))}. Nothing is removed without you. <Link href="/plan">Choose what to drop</Link></p>}
      {(t.hours === null || edit) ? (
        <section className="checkin"><h2><label htmlFor="hours">How many hours do you have today?</label></h2>
          <div className="row"><input id="hours" type="number" min={0.5} max={14} step={0.5} value={h} onChange={(e) => setHours(+e.target.value)} />
            <button className="primary" disabled={!(h >= 0.5 && h <= 14)} onClick={() => act(call<Today>("/today/check-in", "POST", { hours: h }))}>{edit ? "Rebuild the rest of today" : "Plan my day"}</button>
            {edit && <button onClick={() => setEdit(false)}>Cancel</button>}</div>
          <p className="dim">{t.due ? `${t.due} ${t.due === 1 ? "review is" : "reviews are"} due and will come first.` : "No reviews are due."}</p></section>
      ) : (<>
        {next ? <Link href={href(next)} className="next"><span>Up next</span><strong>{next.title}</strong><span>{KIND[next.kind]}, about {hrs(next.minutes)}</span></Link>
          : <p className="done-msg">Everything planned for today is done. Rebuild with more hours if you want to keep going.</p>}
        <div className="row between"><h2>Today&apos;s plan</h2><span className="dim">{hrs(mins(left))} left of {hrs(mins(t.items))} <button className="link" onClick={() => setEdit(true)}>Change hours</button></span></div>
        <ol className="items">{t.items.map((i) => {
          const manual = !["question", "review", "mock"].includes(i.kind);
          return <li key={i.id} className={i.done ? "done" : ""}>
            {manual ? <input type="checkbox" checked={!!i.done} onChange={() => tick(i)} aria-label={`Mark ${i.title} done`} /> : <span className="tick" title={i.done ? "Done" : "Completes when you log it"}>{i.done ? "✓" : ""}</span>}
            <span className={`kind ${i.track}`}>{KIND[i.kind]}</span><Link href={href(i)}>{i.title}</Link><Diff d={i.difficulty} /><span className="num dim">{hrs(i.minutes)}</span></li>;
        })}</ol></>)}
      {err && <p className="error" role="alert">{err}</p>}
    </>
  );
}
