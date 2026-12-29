import { useEffect, useMemo, useRef, useState } from "react";
import { call, Fix, Lang, Thought } from "@/lib/api";
import { text } from "../player";
import { bare } from "./code";
import type { Inline } from "./editor";
import type { LiveRun } from "./use-live";
import type { Syntax } from "./use-syntax";
import type { TestRun } from "./use-tests";

/** Why Claude would be asked now: a line only it can repair, a wrong answer, or a thought about unfinished code. */
type Need = "" | "mend" | "wrong" | "think";
/** For each need, in ms: how long you must pause, and the least time since the last request. This is what keeps usage low. */
const TIMING: Record<Exclude<Need, "">, [pause: number, gap: number]> = {
  wrong: [100, 4000],
  mend: [1000, 8000],
  think: [1200, 12000],
};
const CHANGED = 12; // characters that must change before another thought about unfinished code
export type Comment = Thought & { id: number; q?: string; at?: string; proof?: string };

/** What the last run and the tests showed, in words for Claude. */
function describe(live: LiveRun, tests: TestRun) {
  const { run } = live,
    t = tests.current,
    on = live.input.replace(/\n/g, ", "),
    out: string[] = [];
  if (run?.error) out.push(`Run on ${on}: ${run.error}${run.line ? ` (line ${run.line})` : ""}`);
  else if (run && !run.truncated) {
    const verdict = run.ok === undefined ? "" : run.ok ? ", correct" : `; correct answer ${text(run.want!)}`;
    out.push(`Run on ${on} returned ${text(run.result)}${verdict}`);
  }
  if (t) {
    const f = t.fail,
      got = f?.ran ? JSON.stringify(f.got) : "nothing";
    const failing = f
      ? ` First failing: input ${JSON.stringify(f.args)}, expected ${JSON.stringify(f.want)}, got ${got}`
      : "";
    out.push(`Tests: ${t.passed} of ${t.total} passed. ${t.error ?? ""}${failing}`);
  }
  return out.join("\n").slice(0, 900);
}

type Options = {
  qid: string;
  lang: Lang;
  code: string;
  touched: boolean;
  minutes: number;
  canTest: boolean;
  auto: boolean;
  setAuto: (on: boolean) => void;
  live: LiveRun;
  tests: TestRun;
  syntax: Syntax;
  onHelped: () => void;
};

/** Decides when Claude is worth asking, asks, and turns the answers into notes for the editor. */
export function useCoach({
  qid,
  lang,
  code,
  touched,
  minutes,
  canTest,
  auto,
  setAuto,
  live,
  tests,
  syntax,
  onHelped,
}: Options) {
  const [said, setSaid] = useState<Comment[]>([]);
  const [hidden, setHidden] = useState("");
  const [thinking, setThinking] = useState(false);
  const [trouble, setTrouble] = useState("");
  const [mended, setMended] = useState<{ code: string; why: string; fix: Fix | null } | null>(null);
  const sent = useRef({ code: bare(code), at: 0 });
  const newest = useRef(code);
  const { found, first, checked, clean } = syntax;

  /** Returns true once Claude has answered. */
  const comment = async (want: "auto" | "hint" | "ask", question = "") => {
    setThinking(true);
    setTrouble("");
    sent.current = { code: bare(code), at: Date.now() };
    let ok = false;
    try {
      const body = {
        language: lang,
        code,
        want,
        question,
        minutes,
        result: describe(live, tests),
        said: said.slice(0, 3).map((x) => x.say),
      };
      const r = await call<Thought>(`/questions/${qid}/coach`, "POST", body);
      ok = true;
      const id = Date.now(),
        fixes = r.fixes ?? [];
      if (want !== "auto" || r.mood !== "good") onHelped();
      if (want !== "auto" || newest.current === code) {
        const at = code.split("\n")[r.line - 1];
        setSaid((x) => [{ ...r, fixes: [], id, q: question || undefined, at }, ...x].slice(0, 30));
      }
      if (fixes.length && canTest && newest.current === code) {
        // offered only once the tests agree
        const proof = { language: lang, code, fixes, beat: tests.current?.passed ?? 0 };
        const p = await call<{ ok: boolean; passed: number; total: number }>(`/questions/${qid}/prove`, "POST", proof);
        if (p.ok)
          setSaid((x) => x.map((y) => (y.id === id ? { ...y, fixes, proof: `${p.passed} of ${p.total} pass` } : y)));
      }
    } catch (e) {
      setTrouble((e as Error).message);
      if (want === "auto") setAuto(false);
    }
    setThinking(false);
    return ok;
  };

  const mend = async () => {
    if (!first) return;
    setThinking(true);
    sent.current = { code: bare(code), at: Date.now() };
    try {
      const broken = { language: lang, code, line: first.line, message: first.message.slice(0, 500) };
      setMended({ code, ...(await call<{ why: string; fix: Fix | null }>("/fix", "POST", broken)) });
    } catch (e) {
      setTrouble((e as Error).message);
      setAuto(false);
    }
    setThinking(false);
  };

  const need = ((): Need => {
    if (!auto || !touched || thinking || !checked) return "";
    if (!clean) return !first?.fix && mended?.code !== code ? "mend" : "";
    // A comment without a tested fix means the code was only half written, so wait for more of it.
    if (tests.wrong && (!said[0] || said[0].proof)) return "wrong";
    const waiting = tests.testing || tests.due || (!!live.args?.length && !live.run && !live.down);
    return tests.passed || waiting ? "" : "think";
  })();

  const latest = useRef({ comment, mend });
  useEffect(() => {
    latest.current = { comment, mend };
    newest.current = code;
  });
  useEffect(() => {
    const now = bare(code),
      was = sent.current;
    if (!need || now === was.code || (need === "think" && Math.abs(now.length - was.code.length) < CHANGED)) return;
    const [pause, gap] = TIMING[need];
    const id = setTimeout(
      () => {
        if (document.visibilityState !== "visible") return;
        void (need === "mend" ? latest.current.mend() : latest.current.comment("auto"));
      },
      Math.max(pause, gap - (Date.now() - was.at)),
    );
    return () => clearTimeout(id);
  }, [code, need]);

  /** Everything shown between the lines of code: up to three errors, then Claude's latest comment. */
  const notes = useMemo(() => {
    const plain = (s: string) => s.replace(/`/g, "");
    const out: Inline[] = (found.code ? found.list.slice(0, 3) : []).map((p, i) => {
      const m = !i && mended?.code === found.code ? mended : null,
        fix = p.fix ?? m?.fix;
      return {
        key: `p${p.line}${p.message}`,
        line: p.line,
        kind: p.calm ? "think" : "fix",
        text: plain(m?.why ?? p.message),
        fixes: fix ? [fix] : [],
        claude: !!m,
      };
    });
    const c = said[0];
    if (c && c.line > 0 && String(c.id) !== hidden) {
      out.push({
        key: String(c.id),
        line: c.line,
        at: c.at,
        kind: c.mood,
        text: plain(c.say),
        fixes: c.fixes,
        proof: c.proof,
        claude: true,
      });
    }
    return out;
  }, [found, mended, said, hidden]);

  return { said, thinking, trouble, notes, comment, hide: setHidden, clearTrouble: () => setTrouble("") };
}
export type Coach = ReturnType<typeof useCoach>;
