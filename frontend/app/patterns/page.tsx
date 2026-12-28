"use client";
import Link from "next/link";
import { Load } from "@/components/ui";
import { slug, useApi } from "@/lib/api";

type P = { id: string; topic: string; name: string; spot: string; tier: string; picks: number; picks_done: number; has_lesson: boolean };
const TIER: Record<string, string> = { A: "Must know: lesson, up to 2 basics and 1 hard", B: "Should know: lesson and 1 basic", C: "Rare: lesson only" };

export default function Patterns() {
  const { data, error } = useApi<P[]>("/patterns");
  if (!data) return <Load error={error} />;
  const topics = [...new Set(data.map((p) => p.topic))];
  return (
    <>
      <header className="head"><h1>Patterns</h1><p className="dim">Tiers are a judgement about how often each pattern comes up, not measured data. Change any of them on its page.</p></header>
      <h2>Topic maps</h2>
      <p className="tags">{topics.map((t) => <Link key={t} href={`/canvas/topic/${slug(t)}`}>{t}</Link>)}</p>
      {["A", "B", "C"].map((t) => { const ps = data.filter((p) => p.tier === t); return <section key={t}><h2>Tier {t} <span className="dim">{TIER[t]}. {ps.length} patterns</span></h2>
        <div className="scroll"><table><thead><tr><th>Pattern</th><th>Topic</th><th>How to spot it</th><th>Must-dos</th></tr></thead><tbody>
          {ps.map((p) => <tr key={p.id}><td><Link href={`/patterns/${p.id}`}>{p.name}</Link></td><td className="dim">{p.topic}</td><td>{p.spot}</td><td className="num">{t === "C" ? "" : `${p.picks_done}/${t === "B" ? Math.min(1, p.picks) : p.picks}`}</td></tr>)}
        </tbody></table></div></section>; })}
    </>
  );
}
