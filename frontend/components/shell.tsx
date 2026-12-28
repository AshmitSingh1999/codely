"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useState } from "react";
import { call, day, Lang, Settings, useApi } from "@/lib/api";

const Ctx = createContext<{ s: Settings; save: (x: Partial<Pick<Settings, "language" | "hours">>) => Promise<void> } | null>(null);
export const useSettings = () => useContext(Ctx)!;
export const useLang = (): Lang => useSettings().s.language ?? "python";

const NAV = [["/", "Today"], ["/plan", "Month plan"], ["/patterns", "Patterns"], ["/questions", "Questions"], ["/design", "System design"], ["/mock", "Mock interview"], ["/stories", "Stories"], ["/research", "Research"], ["/progress", "Progress"], ["/settings", "Settings"]];

export function LangPicker({ value, onPick }: { value: Lang | null; onPick: (l: Lang) => void }) {
  return (
    <div className="seg" role="radiogroup" aria-label="Solution language">
      {(["python", "cpp"] as Lang[]).map((l) => (
        <button key={l} role="radio" aria-checked={value === l} className={value === l ? "on" : ""} onClick={() => onPick(l)}>{l === "cpp" ? "C++" : "Python"}</button>
      ))}
    </div>
  );
}

function Setup({ s, save }: { s: Settings; save: (x: Partial<Settings>) => Promise<void> }) {
  const [lang, setLang] = useState<Lang | null>(null);
  const [hours, setHours] = useState(s.hours);
  const [err, setErr] = useState("");
  return (
    <main className="setup">
      <h1>Set up Prep Forge</h1>
      <p className="dim">Your plan runs from {day(s.start)} to {day(s.end)}. You can change both of these later in Settings.</p>
      <h3>Which language should solutions and dry runs use?</h3>
      <LangPicker value={lang} onPick={setLang} />
      <h3><label htmlFor="h">Hours on a normal study day</label></h3>
      <input id="h" type="number" min={1} max={14} step={0.5} value={hours} onChange={(e) => setHours(+e.target.value)} />
      <div className="row gap-top">
        <button className="primary" disabled={!lang || !(hours >= 1 && hours <= 14)} onClick={() => save({ language: lang, hours }).catch((e) => setErr(e.message))}>Start</button>
        {!lang && <span className="dim">Pick a language to continue.</span>}
      </div>
      {err && <p className="error" role="alert">{err}</p>}
    </main>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const { data: s, error, setData, reload } = useApi<Settings>("/settings");
  const path = usePathname();
  if (!s) return <main className="setup">{error ? <><p className="error" role="alert">{error}</p><button onClick={reload}>Try again</button></> : <p className="dim">Loading…</p>}</main>;
  const save = async (x: Partial<Settings>) => setData(await call<Settings>("/settings", "PUT", x));
  if (!s.language) return <Setup s={s} save={save} />;
  return (
    <Ctx.Provider value={{ s, save }}>
      <div className="shell">
        <nav aria-label="Main">
          <Link href="/" className="brand">Prep Forge</Link>
          {NAV.map(([h, t]) => {
            const on = h === "/" ? path === "/" : path.startsWith(h);
            return <Link key={h} href={h} className={on ? "on" : ""} aria-current={on ? "page" : undefined}>{t}</Link>;
          })}
          <div className="nav-foot"><LangPicker value={s.language} onPick={(language) => save({ language })} /></div>
        </nav>
        <main>{children}</main>
      </div>
    </Ctx.Provider>
  );
}
