"use client";
import { Waypoints } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Load } from "@/components/ui";
import { slug, useApi } from "@/lib/api";

type P = {
  id: string;
  topic: string;
  name: string;
  spot: string;
  tier: string;
  picks: number;
  picks_done: number;
  has_lesson: boolean;
};
const TIER: Record<string, string> = {
  A: "Must know: lesson, up to 2 basics and 1 hard",
  B: "Should know: lesson and 1 basic",
  C: "Rare: lesson only",
};

export default function Patterns() {
  const { data, error } = useApi<P[]>("/patterns");
  const [topic, setTopic] = useState("");
  if (!data) return <Load error={error} />;
  const topics = [...new Set(data.map((p) => p.topic))];
  const shown = topic ? data.filter((p) => p.topic === topic) : data;
  return (
    <>
      <header className="head">
        <h1>Patterns</h1>
        <p className="dim">
          Tiers are a judgement about how often each pattern comes up, not measured data. Change any of them on its
          page.
        </p>
      </header>
      <div className="chipline filter" role="group" aria-label="Topic">
        <button className={`chip${topic ? "" : " on"}`} aria-pressed={!topic} onClick={() => setTopic("")}>
          All
        </button>
        {topics.map((t) => (
          <button
            key={t}
            className={`chip${topic === t ? " on" : ""}`}
            aria-pressed={topic === t}
            onClick={() => setTopic(t)}
          >
            {t}
          </button>
        ))}
      </div>
      {topic && (
        <Link href={`/canvas/topic/${slug(topic)}`} className="next">
          <span className="ico dsa">
            <Waypoints size={16} aria-hidden="true" />
          </span>
          <div>
            <strong>{topic} map</strong>
            <span>See how every question in this topic connects</span>
          </div>
          <b className="btn">Open map</b>
        </Link>
      )}
      {["A", "B", "C"].map((t) => {
        const ps = shown.filter((p) => p.tier === t);
        return (
          ps.length > 0 && (
            <section key={t}>
              <h2>
                Tier {t}{" "}
                <span className="dim">
                  {TIER[t]}. {ps.length} {ps.length === 1 ? "pattern" : "patterns"}
                </span>
              </h2>
              <div className="cards">
                {ps.map((p) => {
                  const n = t === "C" ? 0 : t === "B" ? Math.min(1, p.picks) : p.picks;
                  return (
                    <Link key={p.id} href={`/patterns/${p.id}`} className={`tile tier${t}`}>
                      <span className="eyebrow">{p.topic}</span>
                      <strong>{p.name}</strong>
                      <p>{p.spot}</p>
                      {n > 0 && (
                        <span className="dots" aria-label={`${Math.min(n, p.picks_done)} of ${n} must-dos tried`}>
                          {Array.from({ length: n }, (_, i) => (
                            <i key={i} className={i < p.picks_done ? "on" : ""} />
                          ))}
                        </span>
                      )}
                    </Link>
                  );
                })}
              </div>
            </section>
          )
        );
      })}
    </>
  );
}
