"use client";
import { ArrowRight, Check } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useSettings } from "@/components/shell";
import { Diff, KindIcon, Load, Ring } from "@/components/ui";
import { call, day, href, hrs, Item, KIND, Pace, QueueItem, useApi } from "@/lib/api";

type Today = {
  date: string;
  number: number;
  total: number;
  light: boolean;
  hours: number | null;
  items: Item[];
  starts_in: number;
  pace: Pace;
  due: number;
  proposal: QueueItem[];
  preview?: Omit<Item, "id" | "done">[];
};

const BLOCKS: [string, (i: Pick<Item, "kind" | "track">) => boolean][] = [
  ["Reviews", (i) => i.kind === "review"],
  ["New work", () => true],
];
function blocks<T extends Pick<Item, "kind" | "track">>(items: T[]): [string, T[]][] {
  const at = (i: T) => BLOCKS.findIndex(([, f]) => f(i));
  return BLOCKS.map(([name], n): [string, T[]] => [name, items.filter((i) => at(i) === n)]).filter(
    ([, x]) => x.length > 0,
  );
}

export function PaceLine({ p }: { p: Pace }) {
  const d = p.delta_hours;
  return (
    <p className="pace">
      <strong className={d < -3 ? "bad" : ""}>
        {Math.abs(d) < 0.5 ? "On pace" : d > 0 ? `${d}h ahead` : `${-d}h behind`}
      </strong>{" "}
      for {day(p.end)}. {p.done_hours} of {p.total_hours} planned hours done, {p.days_left} days left.
    </p>
  );
}

export default function TodayPage() {
  const { s } = useSettings();
  const { data: t, error, setData } = useApi<Today>("/today");
  const [hours, setHours] = useState<number | null>(null);
  const [edit, setEdit] = useState(false);
  const [err, setErr] = useState("");
  if (!t) return <Load error={error} />;
  const h = hours ?? t.hours ?? s.hours;
  const act = (p: Promise<Today>) =>
    p.then(
      (d) => {
        setData(d);
        setErr("");
        setEdit(false);
      },
      (e) => setErr(e.message),
    );
  const tick = (i: Item) =>
    act(call("/items/complete", "POST", { kind: i.kind, ref: i.ref, done: !i.done }).then(() => call<Today>("/today")));
  const left = t.items.filter((i) => !i.done),
    next = left[0];
  const mins = (x: Item[]) => x.reduce((a, i) => a + i.minutes, 0);
  const total = mins(t.items),
    done = total - mins(left);
  const started = t.starts_in === 0,
    ahead = t.pace.delta_hours;
  return (
    <>
      <header className="hero">
        <div>
          <p className="eyebrow">
            {day(t.date, { weekday: "long", day: "numeric", month: "long" })}
            {t.light && ", light day"}
          </p>
          <h1>
            {started ? (
              <>
                Day {t.number}
                <small> of {t.total}</small>
              </>
            ) : (
              "Day 1 starts soon"
            )}
          </h1>
          <p className="lede">
            {!started
              ? "Plan it now, or start early if you like."
              : t.light
                ? "Reviews and catch-up, with room to breathe."
                : t.hours === null
                  ? "Tell me your hours and the day plans itself."
                  : left.length
                    ? `${left.length} ${left.length === 1 ? "thing" : "things"} left, about ${hrs(mins(left))}.`
                    : "Everything for today is done."}
          </p>
          <div className="strip" role="img" aria-label={`Day ${t.number} of ${t.total}`}>
            {Array.from({ length: Math.min(t.total, 120) }, (_, n) => (
              <i
                key={n}
                className={`${n + 1 < t.number ? "past" : n + 1 === t.number ? "now" : ""}${(n + 1) % 7 === 0 ? " light" : ""}`}
              />
            ))}
          </div>
        </div>
        <Ring value={t.hours === null ? 0 : total ? done / total : 0}>
          <strong>{t.hours === null ? t.pace.days_left : `${total ? Math.round((done / total) * 100) : 0}%`}</strong>
          <span>{t.hours === null ? "days left" : "of today"}</span>
        </Ring>
      </header>
      <dl className="stats">
        <div>
          <dt>Reviews due</dt>
          <dd>{t.due}</dd>
        </div>
        <div>
          <dt>Plan done</dt>
          <dd>
            {t.pace.done_hours}
            <small> of {t.pace.total_hours} h</small>
          </dd>
        </div>
        <div>
          <dt>Pace</dt>
          <dd className={ahead < -3 ? "bad" : ""}>
            {Math.abs(ahead) < 0.5 ? (
              "On track"
            ) : (
              <>
                {Math.abs(ahead)}
                <small> h {ahead > 0 ? "ahead" : "behind"}</small>
              </>
            )}
          </dd>
        </div>
        <div>
          <dt>Until {day(t.pace.end, { day: "numeric", month: "short" })}</dt>
          <dd>
            {t.pace.days_left}
            <small> days</small>
          </dd>
        </div>
      </dl>
      {t.hours === null || edit ? (
        <>
          <section className="checkin">
            <div>
              <h2>
                <label htmlFor="hours">How many hours do you have{started ? " today" : " on day 1"}?</label>
              </h2>
              <p className="dim">
                {t.due
                  ? `${t.due} ${t.due === 1 ? "review is" : "reviews are"} due and will come first.`
                  : "No reviews are due."}
              </p>
            </div>
            <div className="row">
              <input
                id="hours"
                type="number"
                min={0.5}
                max={14}
                step={0.5}
                value={h}
                onChange={(e) => setHours(+e.target.value)}
              />
              <button
                className="primary"
                disabled={!(h >= 0.5 && h <= 14)}
                onClick={() => act(call<Today>("/today/check-in", "POST", { hours: h }))}
              >
                {edit ? "Rebuild the rest of today" : "Plan my day"}
              </button>
              {edit && <button onClick={() => setEdit(false)}>Cancel</button>}
            </div>
          </section>
          {t.hours === null && !!t.preview?.length && (
            <>
              <h2>What {hrs(mins(t.preview as Item[]))} would look like</h2>
              <div className="blocks">
                {blocks(t.preview).map(([name, x]) => (
                  <section key={name} className="tile">
                    <h3>
                      <KindIcon kind={x[0].kind} track={x[0].track} />
                      {name}
                      <span className="num dim">{hrs(mins(x as Item[]))}</span>
                    </h3>
                    <ul>
                      {x.map((i) => (
                        <li key={i.kind + i.ref}>{i.title}</li>
                      ))}
                    </ul>
                  </section>
                ))}
              </div>
            </>
          )}
        </>
      ) : (
        <>
          {next && (
            <Link href={href(next)} className="next">
              <KindIcon kind={next.kind} track={next.track} />
              <div>
                <span>Up next</span>
                <strong>{next.title}</strong>
                <span>
                  {KIND[next.kind]}, about {hrs(next.minutes)}
                </span>
              </div>
              <b className="btn primary">
                {next.kind === "question" || next.kind === "review" ? "Start solving" : "Open"}
                <ArrowRight size={16} aria-hidden="true" />
              </b>
            </Link>
          )}
          <div className="row between">
            <h2>Today&apos;s plan</h2>
            <button onClick={() => setEdit(true)}>Change hours</button>
          </div>
          {blocks(t.items).map(([name, list]) => (
            <section key={name} className="group">
              <h3>
                {name}{" "}
                <span className="dim">
                  {list.filter((i) => i.done).length} of {list.length} done
                </span>
              </h3>
              <ol className="items">
                {list.map((i) => {
                  const manual = !["question", "review"].includes(i.kind);
                  return (
                    <li key={i.id} className={i.done ? "done" : ""}>
                      {manual ? (
                        <input
                          type="checkbox"
                          checked={!!i.done}
                          onChange={() => tick(i)}
                          aria-label={`Mark ${i.title} done`}
                        />
                      ) : (
                        <span
                          className={`tick${i.done ? " on" : ""}`}
                          title={i.done ? "Done" : "Completes when you log it"}
                        >
                          {!!i.done && <Check size={12} aria-label="Done" />}
                        </span>
                      )}
                      <KindIcon kind={i.kind} track={i.track} />
                      <Link href={href(i)}>{i.title}</Link>
                      <span className="dim small">{KIND[i.kind]}</span>
                      <Diff d={i.difficulty} />
                      <span className="num dim">{hrs(i.minutes)}</span>
                    </li>
                  );
                })}
              </ol>
            </section>
          ))}
        </>
      )}
      {t.proposal.length > 0 && (
        <p className="dim small">
          {hrs(mins(t.proposal as unknown as Item[]))} of lower-priority work is planned for after {day(t.pace.end)}.{" "}
          <Link href="/plan">See the plan</Link>
        </p>
      )}
      {err && (
        <p className="error" role="alert">
          {err}
        </p>
      )}
    </>
  );
}
