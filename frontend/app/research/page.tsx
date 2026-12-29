"use client";
import { useEffect, useState } from "react";
import { Load } from "@/components/ui";
import { call, useApi } from "@/lib/api";

export type Finding = {
  title: string;
  why: string;
  kind: string;
  when?: string;
  company?: string;
  sources: { title: string; url: string }[];
  added?: boolean;
};
type Job = {
  id: number;
  kind: string;
  param: string | null;
  status: string;
  created: string;
  error: string | null;
  result: { summary: string; findings: Finding[] } | null;
};
const MODES: Record<string, [string, string]> = {
  dsa: ["Coding questions", "What is being asked now, matched to your tracker"],
  experiences: ["Interview reports", "Fresh first-hand reports of senior coding rounds"],
  company: ["One company", "Its coding rounds and the themes that come up"],
};
const KINDS: Record<string, string> = { dsa: "Coding", article: "Article", process: "Process" };
const web = (u: string) => /^https?:\/\//i.test(u);

export function Sources({ f }: { f: Finding }) {
  return (
    <p className="small">
      {f.sources
        .filter((s) => web(s.url))
        .map((s) => (
          <a key={s.url} href={s.url} target="_blank" rel="noreferrer">
            {s.title || s.url} ↗
          </a>
        ))}
    </p>
  );
}

export default function Research() {
  const { data, error, reload } = useApi<Job[]>("/research");
  const [mode, setMode] = useState("dsa");
  const [company, setCompany] = useState("");
  const [err, setErr] = useState("");
  const running = !!data?.some((j) => j.status === "running");
  useEffect(() => {
    if (!running) return;
    const t = setInterval(reload, 4000);
    return () => clearInterval(t);
  }, [running, reload]);
  if (!data) return <Load error={error} />;
  const act = (p: Promise<unknown>) =>
    p.then(
      () => {
        setErr("");
        return reload();
      },
      (e) => setErr(e.message),
    );
  return (
    <>
      <header className="head">
        <h1>Research</h1>
        <p className="dim">
          Searches the web through your Claude Code login and counts towards its usage. Read the source before you rely
          on a finding.
        </p>
      </header>
      <section className="panel">
        <div className="modes" role="radiogroup" aria-label="What to look for">
          {Object.entries(MODES).map(([k, [t, d]]) => (
            <button
              key={k}
              role="radio"
              aria-checked={mode === k}
              className={mode === k ? "on" : ""}
              onClick={() => setMode(k)}
            >
              <strong>{t}</strong>
              <span>{d}</span>
            </button>
          ))}
        </div>
        {mode === "company" && (
          <label className="inline">
            Company <input value={company} maxLength={80} onChange={(e) => setCompany(e.target.value)} />
          </label>
        )}
        <div className="row">
          <button
            className="primary"
            disabled={running || (mode === "company" && !company.trim())}
            onClick={() => act(call("/research", "POST", { mode, company }))}
          >
            {running ? "Research is running…" : "Run research"}
          </button>
          {running && <span className="dim">This takes a few minutes. You can leave this page.</span>}
        </div>
        {err && (
          <p className="error" role="alert">
            {err}
          </p>
        )}
      </section>
      {data.length === 0 && <p className="dim">No research yet. Run one above and the results are kept here.</p>}
      {data.map((j, n) => {
        const m = j.kind.split(":")[1];
        return (
          <details key={j.id} open={n === 0} className="digest">
            <summary>
              {MODES[m]?.[0]}
              {j.param && `: ${j.param}`}{" "}
              <span className="dim">
                {new Date(j.created).toLocaleString("en-GB", {
                  day: "numeric",
                  month: "short",
                  hour: "2-digit",
                  minute: "2-digit",
                })}
                {j.status !== "done" && `, ${j.status}`}
              </span>
            </summary>
            {j.error && <p className="error">{j.error}</p>}
            {j.result && (
              <>
                <p>{j.result.summary}</p>
                {j.result.findings.map((f, i) => (
                  <article key={i}>
                    <h3>{f.title}</h3>
                    <p className="dim small">{[KINDS[f.kind], f.company, f.when].filter(Boolean).join(", ")}</p>
                    <p>{f.why}</p>
                    <Sources f={f} />
                    {f.added ? (
                      <span className="dim">In your plan</span>
                    ) : (
                      <button onClick={() => act(call("/research/add", "POST", { job: j.id, index: i }))}>
                        Add to plan
                      </button>
                    )}
                  </article>
                ))}
              </>
            )}
          </details>
        );
      })}
    </>
  );
}
