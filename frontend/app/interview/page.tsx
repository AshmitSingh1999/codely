"use client";
import { useEffect, useState } from "react";
import { Load } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { Finding, Sources } from "../research/page";

type Pack = { summary: string; company: string[]; testing: string[]; questions: { type: string; question: string; outline: string }[]; weak_spots: string[]; ask_them: string[]; plan: string[]; sources: Finding["sources"] };
type Job = { id: number; param: string; status: string; created: string; error: string | null; result: Pack | null };
const EMPTY = { company: "", role: "", stage: "", posting: "", background: "" };
const List = ({ title, items }: { title: string; items?: string[] }) => (items?.length ? <><h3>{title}</h3><ul>{items.map((x) => <li key={x}>{x}</li>)}</ul></> : null);

export default function InterviewPack() {
  const { data, error, reload } = useApi<{ crew: string[]; packs: Job[] }>("/interview");
  const [f, setF] = useState(EMPTY);
  const [err, setErr] = useState("");
  const running = !!data?.packs.some((j) => j.status === "running");
  useEffect(() => { if (!running) return; const t = setInterval(reload, 4000); return () => clearInterval(t); }, [running, reload]);
  if (!data) return <Load error={error} />;
  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const go = () => call("/interview", "POST", f).then(() => { setErr(""); return reload(); }, (e) => setErr(e.message));
  return <><header className="head"><h1>Interview pack</h1><p className="dim">Got an interview? This researches the company and prepares likely questions, answer outlines from your own stories, and a plan for the time left.</p></header>
    <form className="panel" onSubmit={(e) => { e.preventDefault(); go(); }}><div className="packform">
      <label className="note"><span>Company</span><input required maxLength={80} value={f.company} onChange={set("company")} /></label>
      <label className="note"><span>Role</span><input required maxLength={120} value={f.role} onChange={set("role")} /></label>
      <label className="note full"><span>Stage and date, if you know them</span><input maxLength={120} value={f.stage} onChange={set("stage")} placeholder="System design round, 20 January" /></label>
      <label className="note"><span>Job posting</span><textarea rows={6} maxLength={12000} value={f.posting} onChange={set("posting")} /></label>
      <label className="note"><span>Your background: paste your resume or key projects</span><textarea rows={6} maxLength={12000} value={f.background} onChange={set("background")} /></label></div>
      <div className="row gap-top"><button className="primary" disabled={running || !f.company.trim() || !f.role.trim()}>{running ? "Preparing…" : "Prepare my pack"}</button>{running && <span className="dim">This takes a few minutes. You can leave this page.</span>}</div>
      <p className="dim small">Sends what you type here, your saved stories and your practice results by topic to Claude through your own login. The part that searches the web never sees your background or stories. {data.crew.length ? `Uses your Crewdeck specialists: ${data.crew.join(" and ")}.` : "Install the Crewdeck plugin to use its company researcher and interview coach here."}</p>
      {err && <p className="error" role="alert">{err}</p>}</form>
    {data.packs.map((j, n) => <details key={j.id} open={n === 0} className="digest"><summary>{j.param} <span className="dim">{new Date(j.created).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}{j.status !== "done" && `, ${j.status}`}</span></summary>
      {j.error && <p className="error">{j.error}</p>}
      {j.result && <><p>{j.result.summary}</p><List title="What this interview is likely testing" items={j.result.testing} /><List title="About the company" items={j.result.company} />
        <h3>Likely questions</h3>{j.result.questions?.map((q) => <details key={q.question} className="pq"><summary>{q.question} <span className="dim">{q.type}</span></summary><p>{q.outline}</p></details>)}
        <List title="Weak spots to fix" items={j.result.weak_spots} /><List title="Plan for the time left" items={j.result.plan} /><List title="Ask them" items={j.result.ask_them} />
        {!!j.result.sources?.length && <><h3>Sources</h3><Sources f={{ sources: j.result.sources } as Finding} /></>}</>}</details>)}</>;
}
