"use client";
import { useCallback, useEffect, useState } from "react";

/** An error that says which status the server gave. */
export class Failed extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export async function call<T = unknown>(path: string, method = "GET", body?: unknown, closing = false): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, {
      method,
      keepalive: closing,
      headers: {
        "X-Timezone": Intl.DateTimeFormat().resolvedOptions().timeZone,
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("The app's server is not responding. Check that start.sh or Docker is still running.");
  }
  const text = await r.text();
  let data: unknown = null;
  try {
    data = JSON.parse(text);
  } catch {
    /* proxy error page */
  }
  if (!r.ok) {
    const d = (data as { detail?: unknown } | null)?.detail;
    throw new Failed(
      typeof d === "string"
        ? d
        : r.status >= 500
          ? "The app's server is not responding. Check that start.sh or Docker is still running."
          : "That input was not accepted.",
      r.status,
    );
  }
  return data as T;
}

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(async () => {
    if (!path) return;
    try {
      setData(await call<T>(path));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [path]);
  useEffect(() => {
    let live = true;
    if (path)
      call<T>(path).then(
        (d) => {
          if (live) {
            setData(d);
            setError(null);
          }
        },
        (e: Error) => {
          if (live) setError(e.message);
        },
      );
    return () => {
      live = false;
    };
  }, [path]);
  return { data, error, reload, setData };
}

export type Lang = "python" | "cpp";
export type Status = "new" | "shaky" | "learning" | "solid";
export type Editable = Partial<Pick<Settings, "language" | "hours" | "start" | "end">>;
export type Settings = {
  language: Lang | null;
  hours: number;
  start: string;
  end: string;
  mistakes: Record<string, string>;
};
export type Item = {
  id: number;
  track: string;
  kind: string;
  ref: string;
  title: string;
  minutes: number;
  done: number;
  difficulty?: string;
  topic?: string;
  url?: string;
};
export type QueueItem = {
  id: number;
  track: string;
  kind: string;
  ref: string;
  title: string;
  minutes: number;
  priority: number;
};
export type Pace = { done_hours: number; total_hours: number; delta_hours: number; days_left: number; end: string };
export type Q = {
  id: string;
  lc: string;
  title: string;
  difficulty: string;
  section: string;
  topic: string;
  role?: string | null;
  status: Status;
  guide: "ready" | "flagged" | "none";
  due?: string | null;
  note?: string | null;
  url: string;
  pattern?: string;
  pattern_id: string;
  card?: Card | null;
  time?: string;
  space?: string;
  tested?: number;
};
export type Card = { relates: string; tests: string; trap: string };
export type Draft = { code: string; seen: string };
export type Json = null | boolean | number | string | Json[] | { [k: string]: Json };
export type Step = { l: number; f: string; d: number; v: Record<string, Json>; r?: Json };
export type Trace = { steps: Step[]; result: Json; truncated: boolean };
export type Fix = { line: number; old: string; text: string };
export type Problem = { line: number; message: string; calm?: boolean; fix?: Fix | null };
export type Live = Trace & {
  error: string | null;
  line: number | null;
  problems?: Problem[];
  printed: string;
  view: View;
  code?: string;
  want?: Json;
  ok?: boolean;
};
export type MyTest = { id: number; args: Json[]; want: Json };
export type Case = {
  args: Json[];
  want: Json;
  got: Json;
  ok?: boolean;
  ran: boolean;
  mine?: boolean;
  random?: boolean;
};
export type Tested = {
  passed: number;
  total: number;
  cases: Case[];
  fail: Case | null;
  error: string | null;
  line: number | null;
  problems?: Problem[];
  printed: string;
};
export type Thought = { mood: "good" | "think" | "bug"; say: string; line: number; fixes?: Fix[] };
export type View = Record<string, (string | string[])[]>;
export type Approach = {
  name: string;
  time: string;
  space: string;
  idea: string;
  python: string;
  cpp: string;
  map: Record<string, number[]>;
  trace: Trace;
};
export type Guide = {
  verified: boolean;
  problem: string | null;
  summary: string;
  spot: string;
  hints: string[];
  mistakes: string[];
  followups: string[];
  approaches: Approach[];
  sample: Json[];
  view?: View;
  tested?: { hand: number; random: number };
};

export const hrs = (m: number) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)}h${m % 60 ? ` ${m % 60}m` : ""}`);
export const day = (
  iso: string,
  o: Intl.DateTimeFormatOptions = { weekday: "short", day: "numeric", month: "short" },
) => new Date(iso.slice(0, 10) + "T12:00:00").toLocaleDateString("en-GB", o);
export const slug = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
export function href(i: { kind: string; ref: string; track?: string }) {
  switch (i.kind) {
    case "question":
    case "review":
      return `/questions/${i.ref}`;
    case "lesson":
      return `/patterns/${i.ref}`;
    default:
      return `/found/${i.ref}`;
  }
}
export const KIND: Record<string, string> = { question: "Solve", review: "Review", lesson: "Pattern", found: "Read" };
