"use client";
import { CircleCheck, FlaskConical, Lightbulb, Play, Send, Sparkles, TriangleAlert } from "lucide-react";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call, Case, Draft, Failed, Fix, Guide, Json, Lang, Live, MyTest, Problem, Tested, Thought } from "@/lib/api";
import type { Inline } from "./editor";
import { State, text } from "./player";

const Editor = dynamic(() => import("./editor").then((m) => m.Editor), { ssr: false, loading: () => <div className="editor" /> });
const lines = (args: Json[]) => args.map((x) => JSON.stringify(x)).join("\n");
const bare = (s: string) => s.replace(/\s+/g, "");
function read(input: string): Json[] | null {
  try { return input.split("\n").filter((x) => x.trim()).map((x) => JSON.parse(x)); } catch { return null; }
}

/** Saves the code as you type, and once more if you leave quickly. Never writes over newer code from another tab without asking. */
const TAB = Math.random().toString(36).slice(2);
function useDraft(qid: string, lang: Lang, code: string, initial: Draft) {
  const saved = useRef(initial.code), latest = useRef(code), force = useRef(false), clash = useRef(false);
  const [state, setState] = useState("");
  const [other, setOther] = useState(false);
  const seen = initial.seen, path = `/questions/${qid}/draft`;
  const save = useCallback(async (text: string) => {
    try { await call(path, "PUT", { language: lang, code: text, tab: TAB, seen, force: force.current }); saved.current = text; force.current = false; setState("Saved"); }
    catch (e) { if (e instanceof Failed && e.status === 409) { clash.current = true; setOther(true); setState(""); } else setState(`Not saved: ${(e as Error).message}`); }
  }, [lang, path, seen]);
  useEffect(() => {
    latest.current = code;
    if (code === saved.current || other) return;
    const id = setTimeout(() => void save(code), 600);
    return () => clearTimeout(id);
  }, [code, other, save]);
  useEffect(() => {
    const flush = () => { if (latest.current !== saved.current && !clash.current) void call(path, "PUT", { language: lang, code: latest.current, tab: TAB, seen }, true).catch(() => {}); };
    window.addEventListener("pagehide", flush);
    return () => { window.removeEventListener("pagehide", flush); flush(); };
  }, [lang, path, seen]);
  return { state, other, mine: () => { force.current = true; clash.current = false; setOther(false); } };
}

function Row({ c, onWatch }: { c: Case; onWatch: (a: Json[]) => void }) {
  return <dl className="case"><div><dt>Input</dt><dd><code>{c.args.map(text).join(", ")}</code></dd></div><div><dt>Expected</dt><dd><code>{text(c.want)}</code></dd></div>
    <div><dt>Yours</dt><dd><code className={c.ok ? "good" : "bad"}>{c.ran ? text(c.got) : "did not finish"}</code></dd></div><button onClick={() => onWatch(c.args)}>Watch this case</button></dl>;
}

function Tests({ qid, res, busy, mine, setMine, hasGuide, onWatch }: { qid: string; res: Tested | null; busy: boolean; mine: MyTest[]; setMine: (m: MyTest[]) => void; hasGuide: boolean; onWatch: (a: Json[]) => void }) {
  const [paste, setPaste] = useState("");
  const [msg, setMsg] = useState("");
  const [pick, setPick] = useState<number | null>(null);
  const all = res && !res.error && res.total > 0 && res.passed === res.total;
  const add = () => call<MyTest[]>(`/questions/${qid}/tests`, "POST", { text: paste }).then((m) => { setMsg(m.length > mine.length ? `Added ${m.length - mine.length}.` : "You already have these."); setMine(m); setPaste(""); }, (e) => setMsg(e.message));
  return <div className="tests" aria-live="polite">
    {busy ? <p className="dim">Running the tests…</p> : res && <>
      <p className={`verdict ${all ? "good" : "bad"}`}>{all ? <CircleCheck size={18} aria-hidden="true" /> : <TriangleAlert size={18} aria-hidden="true" />}{all ? `All ${res.total} tests passed` : res.total ? `${res.passed} of ${res.total} tests passed` : "Could not run"}</p>
      {res.error && <p className="bad">{res.error}{res.line && !res.error.startsWith("Line") ? ` (line ${res.line})` : ""}</p>}
      {res.fail && <><h4>First one that fails{res.fail.random ? ", from the random tests" : ""}</h4><Row c={res.fail} onWatch={onWatch} /></>}
      {res.cases.length > 0 && <div className="pills">{res.cases.map((c, i) => <button key={i} aria-pressed={pick === i} className={`pillb ${c.ok ? "good" : "bad"}`} onClick={() => setPick(pick === i ? null : i)}>{c.mine ? "Yours" : "Case"} {i + 1}<span className="sr">{c.ok ? ", passed" : ", failed"}</span></button>)}</div>}
      {pick !== null && res.cases[pick] && <Row c={res.cases[pick]} onWatch={onWatch} />}
      {res.printed && <><h4>Printed</h4><pre className="code plain">{res.printed}</pre></>}</>}
    <details className="mine" open={!hasGuide && !mine.length}><summary>Your tests{mine.length > 0 && ` (${mine.length})`}</summary>
      <p className="dim small">Copy the examples from the question page, from “Input:” to the end of “Output:”, and paste them here. They stay on this computer.{!hasGuide && " Your answer has to match exactly, so another valid order counts as different."}</p>
      {mine.map((m) => <div key={m.id} className="row small"><code>{m.args.map(text).join(", ")} → {text(m.want)}</code><button className="link" onClick={() => onWatch(m.args)}>Watch</button><button className="link" onClick={() => call<MyTest[]>(`/questions/${qid}/tests/${m.id}`, "DELETE").then(setMine, (e) => setMsg(e.message))}>Remove</button></div>)}
      <textarea className="mono" rows={3} value={paste} onChange={(e) => setPaste(e.target.value)} spellCheck={false} aria-label="Examples to add" placeholder={"Input: nums = [2,7,11,15], target = 9\nOutput: [0,1]"} />
      <div className="row"><button disabled={!paste.trim()} onClick={add}>Add as tests</button><span className="dim small" role="status">{msg}</span></div></details>
  </div>;
}

export function Workbench({ q, kept, onDraft, lang, minutes, onStart, onHelped }: {
  q: { id: string; url: string; content: Guide | null; starters: Record<Lang, string>; tests: MyTest[] };
  kept?: Draft; onDraft: (l: Lang, d: Draft) => void;
  lang: Lang; minutes: number; onStart: () => void; onHelped: () => void;
}) {
  const guide = q.content?.verified ? q.content : null;
  const start = q.starters[lang];
  const [code, setCode] = useState(kept?.code ?? start);
  const [initial] = useState<Draft>(kept ?? { code: start, seen: "" });
  const draft = useDraft(q.id, lang, code, initial);
  const change = (v: string) => { setCode(v); onDraft(lang, { code: v, seen: initial.seen }); };
  const touched = bare(code) !== bare(start);
  const [mine, setMine] = useState(q.tests);

  // ---- the picture ----
  const [input, setInput] = useState(() => lines(guide?.sample ?? q.tests[0]?.args ?? []));
  const args = useMemo(() => read(input), [input]);
  const [shown, setShown] = useState<Live | null>(null); // the last run that could be drawn
  const [fresh, setFresh] = useState<Live | null>(null); // the last run, drawable or not
  const [drawing, setDrawing] = useState(false);
  const [down, setDown] = useState("");
  const [pos, setPos] = useState<number | null>(null); // null follows the end of the run
  const [play, setPlay] = useState(false);
  const turn = useRef(0);
  useEffect(() => {
    if (!touched || !args?.length) return;
    const me = ++turn.current;
    const id = setTimeout(async () => {
      setDrawing(true);
      try {
        const r = await call<Live>(`/questions/${q.id}/live`, "POST", { language: lang, code, args });
        if (me !== turn.current) return;
        setDown(""); setFresh({ ...r, code });
        if (r.steps.length) { setShown(r); setPos(null); setPlay(false); }
      } catch (e) { if (me === turn.current) setDown((e as Error).message); }
      if (me === turn.current) setDrawing(false);
    }, 350);
    return () => clearTimeout(id);
  }, [code, lang, args, q.id, touched]);
  const steps = shown?.steps ?? [], last = steps.length - 1, at = Math.max(0, Math.min(pos ?? last, last));
  const stale = !!fresh && !fresh.steps.length, midway = !!fresh?.error?.includes("without returning");
  useEffect(() => {
    if (!play) return;
    const id = setTimeout(() => { if (at >= last) setPlay(false); else setPos(at + 1); }, 500);
    return () => clearTimeout(id);
  }, [play, at, last]);
  const go = (n: number) => { setPlay(false); setPos(Math.max(0, Math.min(last, n))); };
  const watch = (a: Json[]) => { setInput(lines(a)); setPos(null); document.getElementById("picture")?.scrollIntoView({ block: "nearest", behavior: "smooth" }); };

  // ---- tests: run by themselves once the code gives an answer, so mistakes in the logic show up without asking ----
  const [res, setRes] = useState<(Tested & { code: string }) | null>(null);
  const [testing, setTesting] = useState(false);
  const canTest = !!guide || mine.length > 0;
  const current = res?.code === code ? res : null, passed = !!current && !current.error && current.total > 0 && current.passed === current.total;
  const newest = useRef(code);
  useEffect(() => { newest.current = code; });
  const test = useCallback(async () => {
    const mark = (r: Tested) => { if (newest.current === code) setRes({ ...r, code }); };
    setTesting(true);
    try { mark(await call<Tested>(`/questions/${q.id}/test`, "POST", { language: lang, code })); }
    catch (e) { mark({ passed: 0, total: 0, cases: [], fail: null, error: (e as Error).message, line: null, printed: "" }); }
    setTesting(false);
  }, [code, lang, q.id]);
  const run = fresh?.code === code ? fresh : null, answers = !!run && run.steps.length > 0 && !midway;
  const due = answers && canTest && touched && !current && !testing;
  useEffect(() => { if (!due) return; const id = setTimeout(() => void test(), 50); return () => clearTimeout(id); }, [due, test]);

  // ---- syntax, checked almost at once and without Claude ----
  const [auto, setAuto] = useState(() => localStorage.getItem("coach") !== "off");
  const [found, setFound] = useState<{ code: string; list: Problem[] }>({ code: "", list: [] });
  useEffect(() => {
    let live = true;
    const id = setTimeout(() => call<Problem[]>("/check", "POST", { language: lang, code, warm: auto && touched }).then((list) => { if (live) setFound({ code, list }); }, () => {}), 150);
    return () => { live = false; clearTimeout(id); };
  }, [code, lang, auto, touched]);
  const checked = found.code === code, first = found.list[0], clean = checked && (!first || !!first.calm);

  // ---- Claude: asked only when there is something the checks above cannot say ----
  const [said, setSaid] = useState<(Thought & { id: number; q?: string; at?: string; proof?: string })[]>([]);
  const [hidden, setHidden] = useState("");
  const [thinking, setThinking] = useState(false);
  const [ask, setAsk] = useState("");
  const [trouble, setTrouble] = useState("");
  const sent = useRef({ code: bare(code), at: 0 });
  const status = [run?.error && `Run on ${input.replace(/\n/g, ", ")}: ${run.error}${run.line ? ` (line ${run.line})` : ""}`, run && !run.error && !run.truncated && `Run on ${input.replace(/\n/g, ", ")} returned ${text(run.result)}${run.ok === undefined ? "" : run.ok ? ", correct" : `; correct answer ${text(run.want!)}`}`,
    current && `Tests: ${current.passed} of ${current.total} passed. ${current.error ?? ""}${current.fail ? ` First failing: input ${JSON.stringify(current.fail.args)}, expected ${JSON.stringify(current.fail.want)}, got ${current.fail.ran ? JSON.stringify(current.fail.got) : "nothing"}` : ""}`].filter(Boolean).join("\n").slice(0, 900);
  const coach = async (want: "auto" | "hint" | "ask", question = "") => {
    setThinking(true); setTrouble("");
    sent.current = { code: bare(code), at: Date.now() };
    try {
      const r = await call<Thought>(`/questions/${q.id}/coach`, "POST", { language: lang, code, want, question, minutes, result: status, said: said.slice(0, 3).map((x) => x.say) });
      const id = Date.now(), fixes = r.fixes ?? [];
      if (want !== "auto") setAsk("");
      if (want !== "auto" || r.mood !== "good") onHelped();
      if (want !== "auto" || newest.current === code) setSaid((x) => [{ ...r, fixes: [], id, q: question || undefined, at: code.split("\n")[r.line - 1] }, ...x].slice(0, 30));
      if (fixes.length && canTest && newest.current === code) { // offered only once the tests agree
        const p = await call<{ ok: boolean; passed: number; total: number }>(`/questions/${q.id}/prove`, "POST", { language: lang, code, fixes, beat: current?.passed ?? 0 });
        if (p.ok) setSaid((x) => x.map((y) => (y.id === id ? { ...y, fixes, proof: `${p.passed} of ${p.total} pass` } : y)));
      }
    } catch (e) { setTrouble((e as Error).message); if (want === "auto") setAuto(false); }
    setThinking(false);
  };
  const [mended, setMended] = useState<{ code: string; why: string; fix: Fix | null } | null>(null);
  const mend = async () => {
    setThinking(true);
    sent.current = { code: bare(code), at: Date.now() };
    try { const r = await call<{ why: string; fix: Fix | null }>("/fix", "POST", { language: lang, code, line: first.line, message: first.message.slice(0, 500) }); setMended({ code, ...r }); }
    catch (e) { setTrouble((e as Error).message); setAuto(false); }
    setThinking(false);
  };
  const wrong = !!current && !passed && current.total > 0; // worth asking at once, unless Claude just saw that the code is only half written
  const need = !auto || !touched || thinking || !checked ? "" : !clean ? (!first.fix && mended?.code !== code ? "mend" : "") : wrong && (!said[0] || said[0].proof) ? "wrong" : passed || testing || due || (args?.length && !run && !down) ? "" : "think";
  const latest = useRef({ coach, mend });
  useEffect(() => { latest.current = { coach, mend }; });
  useEffect(() => {
    const now = bare(code), was = sent.current;
    if (!need || now === was.code || (need === "think" && Math.abs(now.length - was.code.length) < 12)) return;
    const [rest, gap] = need === "wrong" ? [100, 4000] : need === "mend" ? [1000, 8000] : [1200, 12000];
    const id = setTimeout(() => { if (document.visibilityState === "visible") void (need === "mend" ? latest.current.mend() : latest.current.coach("auto")); }, Math.max(rest, gap - (Date.now() - was.at)));
    return () => clearTimeout(id);
  }, [code, need]);

  const problems = found.list;
  const notes = useMemo(() => {
    const out: Inline[] = [];
    if (found.code) for (const [i, p] of found.list.slice(0, 3).entries()) {
      const m = !i && mended?.code === found.code ? mended : null, fix = p.fix ?? m?.fix;
      out.push({ key: `p${p.line}${p.message}`, line: p.line, kind: p.calm ? "think" : "fix", text: (m?.why ?? p.message).replace(/`/g, ""), fixes: fix ? [fix] : [], claude: !!m });
    }
    const c = said[0];
    if (c && c.line > 0 && String(c.id) !== hidden) out.push({ key: String(c.id), line: c.line, at: c.at, kind: c.mood, text: c.say.replace(/`/g, ""), fixes: c.fixes, proof: c.proof, claude: true });
    return out;
  }, [found, mended, said, hidden]);
  const now = !stale && touched && steps.length ? steps[at].l : 0;
  return (
    <div className="bench">
      <section className="panel write" aria-label="Your code">
        <div className="controls"><strong>{lang === "cpp" ? "C++" : "Python"}</strong><span className="dim small" role="status">{draft.state}</span><span className="push" />
          {touched && <button className="link" onClick={() => { turn.current++; change(start); setRes(null); setFresh(null); setShown(null); setDrawing(false); }}>Start over</button>}
          <button className="primary" disabled={testing} onClick={() => void test()} title="Ctrl or Cmd + Enter"><FlaskConical size={15} aria-hidden="true" />{testing ? "Running…" : "Run tests"}</button></div>
        {draft.other && <p className="warn" role="alert">You changed this code in another tab, so nothing here is being saved. <button onClick={() => location.reload()}>Load the other version</button> <button onClick={draft.mine}>Keep this one</button></p>}
        <Editor value={code} lang={lang} onChange={(v) => { change(v); if (bare(v) !== bare(start)) onStart(); }} onRun={() => { if (!testing) void test(); }} now={now} problems={problems} notes={notes} onClose={setHidden} label={`${lang === "cpp" ? "C++" : "Python"} editor. Press Escape, then Tab, to leave it.`} />
        <Tests qid={q.id} res={current} busy={testing && !current} mine={mine} setMine={(m) => { setMine(m); if (!input.trim() && m.length) setInput(lines(m[0].args)); }} hasGuide={!!guide} onWatch={watch} />
      </section>
      <div className="side">
        <section className="panel picture" id="picture" aria-label="What your code does">
          <div className="controls"><strong>Live picture</strong><span className="dim small">{drawing ? "Updating…" : stale ? "Showing your last working version" : ""}</span><span className="push" />
            {steps.length > 0 && <><button onClick={() => go(0)} disabled={at === 0} aria-label="First step">⏮</button><button onClick={() => go(at - 1)} disabled={at === 0}>Back</button>
              <button onClick={() => { if (!play && at >= last) setPos(0); else setPos(at); setPlay(!play); }}>{play ? "Pause" : <><Play size={13} aria-hidden="true" />Play</>}</button><button onClick={() => go(at + 1)} disabled={at >= last}>Next</button></>}</div>
          {steps.length > 0 && <div className="controls"><input type="range" min={0} max={last} value={at} onChange={(e) => go(+e.target.value)} aria-label="Step" /><span className="num dim">{at + 1} / {last + 1}</span></div>}
          {down ? <p className="error" role="alert">{down}</p> : fresh?.error && <p className={stale || midway ? "notyet" : "warn"}>{stale ? "Not runnable yet. " : ""}{fresh.error}{!stale && fresh.line ? ` (line ${fresh.line})` : ""}</p>}
          {fresh?.truncated && steps.length > 0 && <p className="warn">Stopped after {steps.length} steps. If the input is small, look for a loop that never ends.</p>}
          {steps.length > 0 ? <div className={stale ? "stale" : ""}><State steps={steps} i={at} view={shown!.view} />{at === last && !shown!.error && !shown!.truncated && <p className="ret">Answer: <code>{text(shown!.result)}</code>{shown!.ok === true && <span className="good"> Correct</span>}{shown!.ok === false && <span className="bad"> Expected <code>{text(shown!.want!)}</code></span>}</p>}</div>
            : !fresh?.error && !down && <p className="empty">{args?.length ? "Start writing. After each pause your code runs on the input below, and every variable shows up here." : "Give your code an input below, one value per line."}</p>}
          {fresh?.printed && <><h4>Printed</h4><pre className="code plain">{fresh.printed}</pre></>}
          <label className="note"><span>Input, one value per line{!args && <em className="error"> This is not valid yet. Write values like [1, 2, 3] or &quot;abc&quot;.</em>}</span><textarea className="mono" rows={Math.min(5, Math.max(2, input.split("\n").length))} value={input} onChange={(e) => setInput(e.target.value)} spellCheck={false} /></label>
        </section>
        <section className="panel coach" aria-label="Coach">
          <div className="controls"><strong><Sparkles size={15} aria-hidden="true" /> Claude</strong><span className="dim small">{thinking ? "Reading your code…" : ""}</span><span className="push" />
            <label className="check"><input type="checkbox" checked={auto} onChange={(e) => { setAuto(e.target.checked); setTrouble(""); localStorage.setItem("coach", e.target.checked ? "on" : "off"); }} />Comment while I write</label></div>
          <div aria-live="polite">{said.slice(0, 1).map((x) => <Said key={x.id} x={x} />)}</div>
          {!said.length && !trouble && <p className="empty">{auto ? "Pause while writing and a short thought appears here. When your finished code gives a wrong answer, you get the mistake and a tested fix." : "Ask for a hint or type a question."}</p>}
          {trouble && <p className="warn" role="alert">{trouble}</p>}
          <form className="row" onSubmit={(e) => { e.preventDefault(); if (ask.trim()) void coach("ask", ask.trim()); }}><button type="button" disabled={thinking} onClick={() => coach("hint")}><Lightbulb size={15} aria-hidden="true" />Give me a hint</button>
            <input className="grow" value={ask} maxLength={1000} onChange={(e) => setAsk(e.target.value)} placeholder="Ask about your code" aria-label="Ask about your code" /><button disabled={thinking || !ask.trim()} aria-label="Ask"><Send size={15} aria-hidden="true" /></button></form>
          {said.length > 1 && <details><summary>Earlier ({said.length - 1})</summary>{said.slice(1).map((x) => <Said key={x.id} x={x} />)}</details>}
          <p className="dim small">Checking, tests and the picture run on your computer. Claude is asked only when they are not enough, through your own login.</p>
        </section>
      </div>
    </div>
  );
}

function Said({ x }: { x: Thought & { q?: string } }) {
  return <div className={`said ${x.mood}`}>{x.q && <p className="dim small">You asked: {x.q}</p>}<p>{x.say.split(/`([^`]+)`/).map((s, i) => (i % 2 ? <code key={i}>{s}</code> : s))}{x.line > 0 && <span className="pill">line {x.line}</span>}</p></div>;
}
