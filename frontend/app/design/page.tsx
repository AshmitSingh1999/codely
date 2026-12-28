"use client";
import Link from "next/link";
import { Load } from "@/components/ui";
import { useApi } from "@/lib/api";

type D = { track: string; kind: string; ref: string; title: string; status: string; ready: boolean };
const G: [string, string][] = [["hld_block", "Building blocks"], ["hld_design", "System designs"], ["lld_lesson", "Low-level design lessons"], ["lld_problem", "Machine-coding problems"]];
export default function Design() {
  const { data, error } = useApi<D[]>("/design");
  if (!data) return <Load error={error} />;
  return <><header className="head"><h1>System design</h1><p className="dim">High-level and low-level design, in study order. The lists are curated; no public source ranks these reliably.</p></header>
    <div className="cols">{G.map(([k, t]) => <section key={k}><h2>{t}</h2><ol className="plainlist">{data.filter((d) => d.kind === k).map((d) => <li key={d.ref} className={d.status === "done" ? "done" : ""}><Link href={`/design/${d.track}/${d.ref}`}>{d.title}</Link>{d.status === "done" ? " ✓" : !d.ready && <span className="dim"> not written yet</span>}</li>)}</ol></section>)}</div></>;
}
