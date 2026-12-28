"use client";
import { useState } from "react";
import { Load, Note } from "@/components/ui";
import { call, useApi } from "@/lib/api";
type S = { ref: string; title: string; status: string; body: string };
export default function Stories() {
  const { data, error, reload } = useApi<S[]>("/stories");
  const [err, setErr] = useState("");
  if (!data) return <Load error={error} />;
  return <><header className="head"><h1>Stories</h1><p className="dim">Eight stories cover most behavioural questions. For each: the situation in one line, what you personally did, the measurable result, and what you would do differently. Planned for week 3.</p></header>{err && <p className="error" role="alert">{err}</p>}
    {data.map((s) => <section key={s.ref} className="panel"><div className="row between"><h2>{s.title}</h2><button onClick={() => call("/items/complete", "POST", { kind: "story", ref: s.ref, done: s.status !== "done" }).then(reload, (e) => setErr(e.message))}>{s.status === "done" ? "Done ✓ (undo)" : "Mark done"}</button></div><Note kind="story" id={s.ref} initial={s.body} label="Story" rows={6} /></section>)}</>;
}
