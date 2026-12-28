"use client";
import Link from "next/link";
import { KindIcon, Load } from "@/components/ui";
import { useApi } from "@/lib/api";

type D = { track: string; kind: string; ref: string; title: string; status: string; ready: boolean };
const G: [string, string][] = [["hld_block", "Building blocks"], ["hld_design", "System designs"], ["lld_lesson", "Low-level design lessons"], ["lld_problem", "Machine-coding problems"]];
export default function Design() {
  const { data, error } = useApi<D[]>("/design");
  if (!data) return <Load error={error} />;
  return <><header className="head"><h1>System design</h1><p className="dim">High-level and low-level design, in study order. The lists are curated; no public source ranks these reliably.</p></header>
    {G.map(([k, t]) => { const ds = data.filter((d) => d.kind === k); return <section key={k}><h2>{t} <span className="dim">{ds.filter((d) => d.status === "done").length} of {ds.length} done</span></h2>
      <div className="cards">{ds.map((d) => <Link key={d.ref} href={`/design/${d.track}/${d.ref}`} className={`tile dcard ${d.status}`}><KindIcon kind={d.kind} track={d.track} /><strong>{d.title}</strong>{d.status === "done" ? <span className="pill good">Done</span> : !d.ready && <span className="dim small">Not written yet</span>}</Link>)}</div></section>; })}</>;
}
