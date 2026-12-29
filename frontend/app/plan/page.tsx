"use client";
import Link from "next/link";
import { useState } from "react";
import { Load } from "@/components/ui";
import { call, day, href, hrs, KIND, Pace, QueueItem, useApi } from "@/lib/api";
import { PaceLine } from "../page";

type Day = {
  date: string;
  number: number;
  light: boolean;
  minutes: number;
  items: { track: string; kind: string; ref: string; title: string; minutes: number }[];
};
type Plan = {
  calendar: Day[];
  later: Day[];
  unplanned: number;
  unfit_minutes: number;
  proposal: QueueItem[];
  dropped: QueueItem[];
  pace: Pace;
  today: string;
};

const LOAD: [string, string][] = [
  ["review", "Reviews"],
  ["dsa", "New work"],
];
const lane = (i: { kind: string }) => (i.kind === "review" ? "review" : "dsa");
function Cal({ days, today }: { days: Day[]; today: string }) {
  const weeks = [...new Set(days.map((d) => Math.ceil(d.number / 7)))],
    most = Math.max(1, ...days.map((d) => d.minutes));
  return (
    <>
      {weeks.map((w) => {
        const ds = days.filter((d) => Math.ceil(d.number / 7) === w);
        return (
          <section key={w} className="week">
            <h2>
              Week {w}{" "}
              <span className="dim">
                {day(ds[0].date, { day: "numeric", month: "short" })} to{" "}
                {day(ds[ds.length - 1].date, { day: "numeric", month: "short" })}
              </span>
            </h2>
            {ds.map((d) => {
              const rev = d.items.filter((i) => i.kind === "review").length;
              return (
                <article key={d.date} className={`dayrow${d.date === today ? " today" : ""}${d.light ? " light" : ""}`}>
                  <div className="when">
                    <strong>{d.number}</strong>
                    <span>{day(d.date, { weekday: "short", day: "numeric", month: "short" })}</span>
                    {d.light && <span className="pill">Light</span>}
                  </div>
                  <div>
                    <div
                      className="load"
                      style={{ width: `${(d.minutes / most) * 100}%` }}
                      role="img"
                      aria-label={hrs(d.minutes)}
                    >
                      {LOAD.map(([k]) => {
                        const m = d.items.filter((i) => lane(i) === k).reduce((x, i) => x + i.minutes, 0);
                        return m > 0 && <i key={k} className={k} style={{ flex: m }} />;
                      })}
                    </div>
                    <p className="chipline">
                      {rev > 0 && (
                        <span className="chip review">
                          {rev} {rev === 1 ? "review" : "reviews"}
                        </span>
                      )}
                      {d.items
                        .filter((i) => i.kind !== "review")
                        .map((i) => (
                          <Link
                            key={i.kind + i.ref}
                            href={href(i)}
                            className={`chip ${lane(i)}${i.kind === "lesson" ? " lesson" : ""}`}
                          >
                            {i.kind === "lesson" ? i.title.split(": ").slice(1).join(": ") : i.title}
                          </Link>
                        ))}
                    </p>
                  </div>
                  <span className="num dim">{hrs(d.minutes)}</span>
                </article>
              );
            })}
          </section>
        );
      })}
    </>
  );
}

export default function PlanPage() {
  const { data: p, error, setData } = useApi<Plan>("/plan");
  const [keep, setKeep] = useState<Set<number>>(new Set());
  const [err, setErr] = useState("");
  if (!p) return <Load error={error} />;
  const act = (path: string, ids: number[]) =>
    call<Plan>(path, "POST", { ids }).then(
      (d) => {
        setData(d);
        setKeep(new Set());
        setErr("");
      },
      (e) => setErr(e.message),
    );
  const drop = p.proposal.filter((x) => !keep.has(x.id));
  return (
    <>
      <header className="head">
        <h1>Plan</h1>
        <p className="dim">
          A forecast at your normal hours. It reworks itself as you log progress, and assumes each new question returns
          twice for review.
        </p>
      </header>
      <PaceLine p={p.pace} />
      {err && (
        <p className="error" role="alert">
          {err}
        </p>
      )}
      <p className="legend">
        {LOAD.map(([k, v]) => (
          <span key={k} className={`key ${k}`}>
            {v}
          </span>
        ))}
        <span>Outlined: pattern lesson</span>
      </p>
      <Cal days={p.calendar} today={p.today} />
      {p.proposal.length > 0 && (
        <details>
          <summary>
            {hrs(p.unfit_minutes)} of work does not fit before {day(p.pace.end)}: choose what to drop
          </summary>
          <p>
            If you do nothing, it is planned for after that date. You can also drop some of the lowest-priority items
            for good; untick any you want to keep. Dropped items can be restored.
          </p>
          <div className="picklist">
            {p.proposal.map((x) => (
              <label key={x.id}>
                <input
                  type="checkbox"
                  checked={!keep.has(x.id)}
                  onChange={() =>
                    setKeep((k) => {
                      const n = new Set(k);
                      if (!n.delete(x.id)) n.add(x.id);
                      return n;
                    })
                  }
                />
                <span className={`kind ${x.track}`}>{KIND[x.kind]}</span>
                {x.title}
                <span className="num dim">{x.minutes} min</span>
              </label>
            ))}
          </div>
          <button
            disabled={!drop.length}
            onClick={() =>
              act(
                "/plan/drop",
                drop.map((x) => x.id),
              )
            }
          >
            Drop {drop.length} items
          </button>
        </details>
      )}
      {p.later.length > 0 && (
        <details open={!p.calendar.length}>
          <summary>
            After {day(p.pace.end)}: the rest of your tracker, {p.later.length} more days to{" "}
            {day(p.later[p.later.length - 1].date)}
          </summary>
          <p className="dim">
            Everything that did not fit, then every remaining planned question. If you finish early, these move up on
            their own.
          </p>
          <Cal days={p.later} today={p.today} />
        </details>
      )}
      {p.unplanned > 0 && (
        <p className="warn">{p.unplanned} more items are too far away to schedule at your current hours.</p>
      )}
      {p.dropped.length > 0 && (
        <details>
          <summary>{p.dropped.length} dropped items</summary>
          <div className="picklist">
            {p.dropped.map((x) => (
              <div key={x.id}>
                <span className={`kind ${x.track}`}>{KIND[x.kind]}</span>
                <Link href={href(x)}>{x.title}</Link>
                <button onClick={() => act("/plan/restore", [x.id])}>Restore</button>
              </div>
            ))}
          </div>
          <button
            onClick={() =>
              act(
                "/plan/restore",
                p.dropped.map((x) => x.id),
              )
            }
          >
            Restore all
          </button>
        </details>
      )}
    </>
  );
}
