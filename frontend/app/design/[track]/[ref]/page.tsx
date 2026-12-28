"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Load, Md, Note } from "@/components/ui";
import { call, useApi } from "@/lib/api";

type D = { title: string; kind: string; ref: string; status: string; body: string | null; note: string; scores: Record<string, boolean> };
export default function DesignPage() {
  const { track, ref } = useParams<{ track: string; ref: string }>();
  const { data: d, error, setData, reload } = useApi<D>(`/design/${track}/${ref}`);
  const [err, setErr] = useState("");
  if (!d) return <Load error={error} />;
  const [main, tail = ""] = (d.body ?? "").split(/^## Rubric$/m);
  const [rub, src = ""] = tail.split(/^## Sources$/m);
  const items = rub.split(/^- /m).map((x) => x.trim()).filter(Boolean);
  const tick = (i: number) => { const scores = { ...d.scores, [i]: !d.scores[i] }; setData({ ...d, scores }); call(`/notes/rubric/${track}/${ref}`, "PUT", { body: JSON.stringify(scores) }).catch((e) => setErr(e.message)); };
  const design = d.kind === "hld_design" || d.kind === "lld_problem";
  return <><header className="head"><p className="eyebrow"><Link href="/design">System design</Link></p><h1>{d.title}</h1>
    <button onClick={() => call("/items/complete", "POST", { kind: d.kind, ref: d.ref, done: d.status !== "done" }).then(reload, (e) => setErr(e.message))}>{d.status === "done" ? "Done ✓ (undo)" : "Mark done"}</button>{err && <p className="error" role="alert">{err}</p>}</header>
    {design && <p className="tip">Write your own answer in the notes first, then read on and score yourself.</p>}
    {design && <Note key={`${track}/${ref}`} kind={track} id={ref} initial={d.note} label="My answer" rows={10} />}
    {d.body ? <Md>{main.replace(/^# .*\n/, "")}</Md> : <p className="dim">This page has not been written yet.</p>}
    {items.length > 0 && <section className="panel"><h2>Score yourself <span className="dim">{items.filter((_, i) => d.scores[i]).length} of {items.length}</span></h2>{items.map((x, i) => <label key={i} className="check"><input type="checkbox" checked={!!d.scores[i]} onChange={() => tick(i)} /><Md>{x}</Md></label>)}</section>}
    {!design && <Note key={`${track}/${ref}`} kind={track} id={ref} initial={d.note} label="My notes" />}
    {src && <details><summary>Sources</summary><Md>{src}</Md></details>}</>;
}
