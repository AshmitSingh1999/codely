"use client";
import { CalendarDays, Code2, Braces, Gauge, Layers, Search, Settings2, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useState } from "react";
import { call, Editable, Lang, Settings, useApi } from "@/lib/api";

const Ctx = createContext<{ s: Settings; save: (x: Editable) => Promise<void> } | null>(null);
export const useSettings = () => useContext(Ctx)!;
export const useLang = (): Lang => useSettings().s.language ?? "python";

const NAV: [string, [string, string][]][] = [
  [
    "Plan",
    [
      ["/", "Today"],
      ["/plan", "Plan"],
      ["/progress", "Progress"],
    ],
  ],
  [
    "Practise",
    [
      ["/patterns", "Patterns"],
      ["/questions", "Questions"],
    ],
  ],
  [
    "More",
    [
      ["/research", "Research"],
      ["/settings", "Settings"],
    ],
  ],
];

const ICON: Record<string, typeof Sun> = {
  "/": Sun,
  "/plan": CalendarDays,
  "/progress": Gauge,
  "/patterns": Layers,
  "/questions": Code2,
  "/research": Search,
  "/settings": Settings2,
};
const Brand = () => (
  <>
    <span className="mark">
      <Braces size={17} aria-hidden="true" />
    </span>
    Codely
  </>
);

export function LangPicker({ value, onPick }: { value: Lang | null; onPick: (l: Lang) => void }) {
  return (
    <div className="seg" role="radiogroup" aria-label="Solution language">
      {(["python", "cpp"] as Lang[]).map((l) => (
        <button
          key={l}
          role="radio"
          aria-checked={value === l}
          className={value === l ? "on" : ""}
          onClick={() => onPick(l)}
        >
          {l === "cpp" ? "C++" : "Python"}
        </button>
      ))}
    </div>
  );
}

export function DatePicker({
  start,
  end,
  onChange,
}: {
  start: string;
  end: string;
  onChange: (start: string, end: string) => void;
}) {
  return (
    <div className="row">
      <label className="inline">
        From <input type="date" value={start} onChange={(e) => onChange(e.target.value, end)} />
      </label>
      <label className="inline">
        to <input type="date" value={end} min={start} onChange={(e) => onChange(start, e.target.value)} />
      </label>
    </div>
  );
}
export const span = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5) + 1;
export const okDates = (a: string, b: string) => span(a, b) >= 7 && span(a, b) <= 366;

function Setup({ s, save }: { s: Settings; save: (x: Editable) => Promise<void> }) {
  const [lang, setLang] = useState<Lang | null>(null);
  const [hours, setHours] = useState(s.hours);
  const [d, setD] = useState([s.start, s.end]);
  const good = okDates(d[0], d[1]);
  const [err, setErr] = useState("");
  return (
    <main className="setup">
      <p className="brand">
        <Brand />
      </p>
      <h1>Let&apos;s build your plan</h1>
      <p className="dim">You can change all of this later in Settings.</p>
      <h3>Which language do you write in?</h3>
      <LangPicker value={lang} onPick={setLang} />
      <h3>
        <label htmlFor="h">Hours on a normal study day</label>
      </h3>
      <input
        id="h"
        type="number"
        min={1}
        max={14}
        step={0.5}
        value={hours}
        onChange={(e) => setHours(+e.target.value)}
      />
      <h3>When are you preparing?</h3>
      <DatePicker start={d[0]} end={d[1]} onChange={(a, b) => setD([a, b])} />
      <p className="dim small">
        {good
          ? `${span(d[0], d[1])} days. Whatever does not fit is planned for afterwards.`
          : "Choose at least 7 days and at most a year."}
      </p>
      <div className="row gap-top">
        <button
          className="primary"
          disabled={!lang || !good || !(hours >= 1 && hours <= 14)}
          onClick={() => save({ language: lang, hours, start: d[0], end: d[1] }).catch((e) => setErr(e.message))}
        >
          Build my plan
        </button>
        {!lang && <span className="dim">Pick a language to continue.</span>}
      </div>
      {err && (
        <p className="error" role="alert">
          {err}
        </p>
      )}
    </main>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const { data: s, error, setData, reload } = useApi<Settings>("/settings");
  const path = usePathname();
  if (!s)
    return (
      <main className="setup">
        {error ? (
          <>
            <p className="error" role="alert">
              {error}
            </p>
            <button onClick={reload}>Try again</button>
          </>
        ) : (
          <p className="dim">Loading…</p>
        )}
      </main>
    );
  const save = async (x: Editable) => setData(await call<Settings>("/settings", "PUT", x));
  if (!s.language) return <Setup s={s} save={save} />;
  return (
    <Ctx.Provider value={{ s, save }}>
      <div className="shell">
        <nav aria-label="Main">
          <Link href="/" className="brand">
            <Brand />
          </Link>
          {NAV.map(([group, links]) => (
            <div key={group} role="group" aria-label={group}>
              <small>{group}</small>
              {links.map(([h, t]) => {
                const on = h === "/" ? path === "/" : path.startsWith(h);
                const I = ICON[h];
                return (
                  <Link key={h} href={h} className={on ? "on" : ""} aria-current={on ? "page" : undefined}>
                    <I size={17} aria-hidden="true" />
                    {t}
                  </Link>
                );
              })}
            </div>
          ))}
          <div className="nav-foot">
            <LangPicker value={s.language} onPick={(language) => save({ language })} />
          </div>
        </nav>
        <main key={path}>{children}</main>
      </div>
    </Ctx.Provider>
  );
}
