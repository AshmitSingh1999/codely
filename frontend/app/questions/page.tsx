"use client";
import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { Diff, Load } from "@/components/ui";
import { Q, useApi } from "@/lib/api";

export default function Questions() {
  const [q, setQ] = useState("");
  const { data, error } = useApi<Q[]>(`/questions?q=${encodeURIComponent(useDeferredValue(q))}`);
  return (
    <>
      <header className="head">
        <h1>Questions</h1>
        <p className="dim">All 753 questions from your tracker. The first 60 matches are shown.</p>
      </header>
      <input
        type="search"
        className="wide"
        placeholder="Title, LeetCode number, topic or pattern"
        aria-label="Search questions"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {!data ? (
        <Load error={error} />
      ) : data.length === 0 ? (
        <p>No question matches “{q}”.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>LC</th>
                <th>Question</th>
                <th>Level</th>
                <th>Topic</th>
                <th>Set</th>
                <th>Guide</th>
              </tr>
            </thead>
            <tbody>
              {data.map((x) => (
                <tr key={x.id}>
                  <td className="num dim">{x.lc}</td>
                  <td>
                    <Link href={`/questions/${x.id}`}>{x.title}</Link>
                  </td>
                  <td>
                    <Diff d={x.difficulty} />
                  </td>
                  <td>{x.topic}</td>
                  <td className="dim">{x.section}</td>
                  <td className="dim">{x.guide === "ready" ? "Tested" : x.guide === "flagged" ? "Flagged" : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
