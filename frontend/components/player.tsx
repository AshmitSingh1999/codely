"use client";
import { useEffect, useMemo, useState } from "react";
import { Approach, call, Guide, Json, Step, Trace } from "@/lib/api";
import { useLang } from "./shell";
import { Code } from "./ui";

type Tagged = { $: string; [k: string]: Json };
type TNode = [number, Json, TNode | null, TNode | null];
type LinkVal = { nodes: [number, Json][]; cycle: number | null };
const tag = (v: Json): string | null =>
  v && typeof v === "object" && !Array.isArray(v) && typeof v.$ === "string" ? (v.$ as string) : null;
const isGrid = (v: Json): v is Json[][] =>
  Array.isArray(v) && v.length > 0 && v.every((r) => Array.isArray(r)) && (v as Json[][]).some((r) => r.length > 0);
const eq = (a: Json | undefined, b: Json | undefined) => JSON.stringify(a) === JSON.stringify(b);

export function text(v: Json): string {
  if (v === null) return "null";
  if (typeof v === "string") return `"${v}"`;
  if (typeof v !== "object") return String(v);
  if (Array.isArray(v)) return `[${v.map(text).join(", ")}]`;
  const t = v as Tagged;
  if (t.$ === "tuple") return `(${(t.v as Json[]).map(text).join(", ")})`;
  if (t.$ === "dict") return `{${(t.v as Json[][]).map(([k, x]) => `${text(k)}: ${text(x)}`).join(", ")}}`;
  if (t.$ === "set") return `{${(t.v as Json[]).map(text).join(", ")}}`;
  if (t.$ === "deque") return `[${(t.v as Json[]).map(text).join(", ")}]`;
  if (t.$ === "link") return (t.nodes as Json[][]).map((n) => text(n[1])).join(" → ") || "empty";
  if (t.$ === "tree") {
    const r = t.root as unknown as TNode | null;
    return r ? `node ${text(r[1])}` : "null";
  }
  if (t.$ === "obj") return `${t.name}`;
  return JSON.stringify(v);
}
const plain = (v: Json) => (typeof v === "string" ? v : text(v));

function Row({ items, ptr, prev }: { items: Json[]; ptr: Record<number, string[]>; prev?: Json[] }) {
  return (
    <div className="arr">
      {items.length === 0 && <span className="dim">empty</span>}
      {items.map((x, i) => (
        <div key={i} className="cellwrap">
          <small>{i}</small>
          <div className={`cell${ptr[i] ? " at" : ""}${prev && !eq(prev[i], x) ? " chg" : ""}`}>{plain(x)}</div>
          <b>{ptr[i]?.join(" ")}</b>
        </div>
      ))}
    </div>
  );
}

function Tree({ root, marks }: { root: TNode; marks: Record<number, string[]> }) {
  const pos: { n: TNode; x: number; y: number; p?: number }[] = [];
  let col = 0,
    deep = 0;
  const walk = (n: TNode | null, d: number, p?: number): void => {
    if (!n) return;
    deep = Math.max(deep, d);
    const me = pos.push({ n, x: 0, y: d, p }) - 1;
    walk(n[2], d + 1, me);
    pos[me].x = col++;
    walk(n[3], d + 1, me);
  };
  walk(root, 0);
  const X = (x: number) => 26 + x * 42,
    Y = (y: number) => 24 + y * 58;
  return (
    <svg className="tree" width={X(col - 1) + 26} height={Y(deep) + 36} role="img" aria-label="Binary tree">
      {pos.map(
        (a, i) =>
          a.p !== undefined && <line key={`l${i}`} x1={X(a.x)} y1={Y(a.y)} x2={X(pos[a.p].x)} y2={Y(pos[a.p].y)} />,
      )}
      {pos.map((a, i) => (
        <g key={i} className={marks[a.n[0]] ? "at" : ""}>
          <circle cx={X(a.x)} cy={Y(a.y)} r={16} />
          <text x={X(a.x)} y={Y(a.y) + 4}>
            {plain(a.n[1])}
          </text>
          {marks[a.n[0]] && (
            <text className="lab" x={X(a.x)} y={Y(a.y) + 30}>
              {marks[a.n[0]].join(" ")}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}

/** Trees held directly, in a list or queue, or in an object's fields. */
const treesIn = (v: Json): (TNode | null)[] => {
  if (Array.isArray(v)) return v.flatMap(treesIn);
  const t = tag(v),
    o = v as Tagged;
  if (t === "tree") return [o.root as unknown as TNode | null];
  if (t === "tuple" || t === "deque") return (o.v as Json[]).flatMap(treesIn);
  return t === "obj" ? (o.v as [string, Json][]).flatMap(([, x]) => treesIn(x)) : [];
};
const ids = (n: TNode | null, out: number[] = []): number[] => {
  if (n) {
    out.push(n[0]);
    ids(n[2], out);
    ids(n[3], out);
  }
  return out;
};

function Links({ vars }: { vars: [string, LinkVal][] }) {
  const chains: { nodes: [number, Json][]; cycle: number | null; joins?: Json }[] = [];
  const at = new Set<number>(),
    marks: Record<number, string[]> = {};
  const val: Record<number, Json> = {};
  for (const [name, l] of [...vars].sort((a, b) => b[1].nodes.length - a[1].nodes.length)) {
    if (!l.nodes.length) continue;
    l.nodes.forEach(([i, v]) => {
      val[i] = v;
    });
    (marks[l.nodes[0][0]] ??= []).push(name);
    if (at.has(l.nodes[0][0])) continue;
    const cut = l.nodes.findIndex(([i]) => at.has(i));
    const nodes = cut < 0 ? l.nodes : l.nodes.slice(0, cut);
    nodes.forEach(([i]) => at.add(i));
    chains.push({ nodes, cycle: cut < 0 ? l.cycle : null, joins: cut < 0 ? undefined : l.nodes[cut][1] });
  }
  return (
    <>
      {chains.map((c, k) => (
        <div className="arr chain" key={k}>
          {c.nodes.map(([i, v], j) => (
            <div className="cellwrap" key={i}>
              <div className="hop">
                <div className={`cell round${marks[i] ? " at" : ""}`}>{plain(v)}</div>
                <span>
                  {j < c.nodes.length - 1
                    ? "→"
                    : c.cycle !== null
                      ? `↺ back to ${plain(c.nodes[c.cycle]?.[1] ?? null)}`
                      : c.joins !== undefined
                        ? `→ joins ${plain(c.joins)}`
                        : "→ ∅"}
                </span>
              </div>
              <b>{marks[i]?.join(" ")}</b>
            </div>
          ))}
        </div>
      ))}
    </>
  );
}

function Value({
  name,
  v,
  prev,
  view,
  scope,
}: {
  name: string;
  v: Json;
  prev?: Json;
  view: Guide["view"];
  scope: Record<string, Json>;
}): React.ReactNode {
  const hint = view?.[name] ?? [];
  if (isGrid(v) && v.length <= 24) {
    const at = new Set(hint.filter(Array.isArray).map((p) => `${scope[p[0]]},${scope[p[1]]}`));
    const p = isGrid(prev ?? null) ? (prev as Json[][]) : undefined;
    return (
      <div className="scroll">
        <table className="grid">
          <tbody>
            <tr>
              <th />
              {Array.from({ length: Math.max(...v.map((r) => r.length)) }, (_, j) => (
                <th key={j}>{j}</th>
              ))}
            </tr>
            {v.map((r, i) => (
              <tr key={i}>
                <th>{i}</th>
                {r.map((x, j) => (
                  <td key={j} className={`${at.has(`${i},${j}`) ? "at" : ""}${p && !eq(p[i]?.[j], x) ? " chg" : ""}`}>
                    {plain(x)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  const seq = Array.isArray(v) ? v : typeof v === "string" && hint.length ? [...v] : null;
  if (seq) {
    const ptr: Record<number, string[]> = {};
    for (const h of hint)
      if (typeof h === "string" && typeof scope[h] === "number") (ptr[scope[h] as number] ??= []).push(h);
    return <Row items={seq} ptr={ptr} prev={Array.isArray(prev) ? prev : undefined} />;
  }
  const t = tag(v),
    o = v as Tagged;
  if (t === "dict") {
    const was = new Map(
      (tag(prev ?? null) === "dict" ? ((prev as Tagged).v as Json[][]) : []).map(([k, x]) => [text(k), text(x)]),
    );
    return (
      <div className="chips">
        {(o.v as Json[][]).length === 0 && <span className="dim">empty</span>}
        {(o.v as Json[][]).map(([k, x], i) => (
          <span key={i} className={prev !== undefined && was.get(text(k)) !== text(x) ? "chg" : ""}>
            <b>{plain(k)}</b>
            {text(x)}
          </span>
        ))}
      </div>
    );
  }
  if (t === "set")
    return (
      <div className="chips">
        {(o.v as Json[]).length === 0 && <span className="dim">empty</span>}
        {(o.v as Json[]).map((x, i) => (
          <span key={i}>{text(x)}</span>
        ))}
      </div>
    );
  if (t === "deque")
    return (
      <Row
        items={o.v as Json[]}
        ptr={{}}
        prev={tag(prev ?? null) === "deque" ? ((prev as Tagged).v as Json[]) : undefined}
      />
    );
  if (t === "obj") {
    const was = new Map(tag(prev ?? null) === "obj" ? ((prev as Tagged).v as [string, Json][]) : []);
    const fields = o.v as [string, Json][];
    const inner = Object.fromEntries(fields);
    return (
      <div className="obj">
        {fields.map(([k, x]) => (
          <Var key={k} name={k} v={x} prev={was.get(k)} view={view} scope={{ ...scope, ...inner }} />
        ))}
      </div>
    );
  }
  return <code className={prev !== undefined && !eq(prev, v) ? "chg" : ""}>{text(v)}</code>;
}

function Var(p: Parameters<typeof Value>[0]) {
  return (
    <div className="var">
      <span className="vname">{p.name}</span>
      <Value {...p} />
    </div>
  );
}

export function State({ steps, i, view }: { steps: Step[]; i: number; view: Guide["view"] }) {
  const s = steps[i];
  // The most recent step of each calling frame, outermost first.
  const callers = useMemo(() => {
    const out: Step[] = [];
    for (let k = i - 1, d = s.d; k >= 0 && d > 0; k--)
      if (steps[k].d < d) {
        d = steps[k].d;
        out.unshift(steps[k]);
      }
    return out;
  }, [steps, i, s.d]);
  let prev: Step | undefined;
  for (let k = i - 1; k >= 0; k--) {
    if (steps[k].d < s.d) break;
    if (steps[k].d === s.d && steps[k].f === s.f) {
      prev = steps[k];
      break;
    }
  }

  const entries = Object.entries(s.v);
  const links = entries.filter(([, v]) => tag(v) === "link") as unknown as [string, LinkVal][];
  const trees = entries
    .filter(([, v]) => tag(v) === "tree")
    .map(([k, v]) => [k, (v as Tagged).root as unknown as TNode | null] as const);
  const outer = [...callers, s].flatMap((c) => Object.values(c.v)).flatMap(treesIn);
  const drawn: TNode[] = [],
    covered = new Set<number>(),
    marks: Record<number, string[]> = {};
  for (const t of [...trees.map((x) => x[1]), ...outer]
    .filter((t): t is TNode => !!t)
    .sort((a, b) => ids(b).length - ids(a).length)) {
    if (!covered.has(t[0])) {
      drawn.push(t);
      ids(t).forEach((n) => covered.add(n));
    }
  }
  for (const [k, t] of trees) if (t) (marks[t[0]] ??= []).push(k);
  const rest = entries.filter(([, v]) => !["link", "tree"].includes(tag(v) ?? ""));
  const big = rest.filter(([k, v]) => (v && typeof v === "object") || view?.[k]?.length);
  const small = rest.filter((e) => !big.includes(e));
  const seen =
    s.d > 0
      ? callers
          .flatMap((c) => Object.entries(c.v))
          .filter(([k, v]) => !(k in s.v) && v && typeof v === "object" && !["link", "tree"].includes(tag(v) ?? ""))
      : [];
  return (
    <div className="state">
      {s.d > 0 && (
        <div className="stack" aria-label="Call stack">
          {[...callers, s].map((c, k) => (
            <span key={k} className={c === s ? "on" : ""}>
              {c.f}
            </span>
          ))}
        </div>
      )}
      <div className="scalars">
        {small.map(([k, v]) => (
          <span key={k} className={prev && !eq(prev.v[k], v) ? "chg" : ""}>
            <b>{k}</b>
            {text(v)}
          </span>
        ))}
        {trees
          .filter(([, t]) => !t)
          .map(([k]) => (
            <span key={k}>
              <b>{k}</b>null
            </span>
          ))}
        {links
          .filter(([, l]) => !l.nodes.length)
          .map(([k]) => (
            <span key={k}>
              <b>{k}</b>null
            </span>
          ))}
      </div>
      {drawn.map((t) => (
        <div className="scroll" key={t[0]}>
          <Tree root={t} marks={marks} />
        </div>
      ))}
      {links.length > 0 && (
        <div className="scroll">
          <Links vars={links} />
        </div>
      )}
      {big.map(([k, v]) => (
        <Var key={k} name={k} v={v} prev={prev?.v[k]} view={view} scope={s.v} />
      ))}
      {[...new Map(seen)].map(([k, v]) => (
        <Var key={`o${k}`} name={`${k} (caller)`} v={v} view={view} scope={s.v} />
      ))}
      {s.r !== undefined && (
        <p className="ret">
          {s.f} returns <code>{text(s.r)}</code>
        </p>
      )}
    </div>
  );
}

/** The one array or table cell that differs, if exactly one does. */
function cell(name: string, was: Json | undefined, is: Json): { name: string; answer: string } | null {
  if (!Array.isArray(was) || !Array.isArray(is) || was.length !== is.length) return null;
  const at = is.flatMap((x, i) => (eq(was[i], x) ? [] : [i]));
  if (at.length !== 1) return null;
  const i = at[0],
    v = is[i],
    label = `${name}[${i}]`;
  return Array.isArray(v)
    ? cell(label, was[i], v)
    : v === null || typeof v !== "object"
      ? { name: label, answer: plain(v) }
      : null;
}
/** What the current line will change: a single table cell first, then the first plain value that differs once it has run. */
function question(steps: Step[], i: number): { name: string; answer: string } | null {
  const a = steps[i],
    b = steps[i + 1];
  if (!b || a.r !== undefined || a.d !== b.d || a.f !== b.f) return null; // after a return, the next step belongs to another call
  for (const [k, v] of Object.entries(b.v)) {
    const c = cell(k, a.v[k], v);
    if (c) return c;
  }
  for (const [k, v] of Object.entries(b.v))
    if ((v === null || typeof v !== "object") && !eq(a.v[k], v) && !(v === null && !(k in a.v)))
      return { name: k, answer: plain(v) };
  return null;
}
const same = (x: string, y: string) => {
  const n = (s: string) => {
    const t = s.trim().replace(/^(["'])(.*)\1$/, "$2"),
      word = (
        {
          true: "true",
          false: "false",
          null: "null",
          none: "null",
          nullptr: "null",
          inf: "∞",
          infinity: "∞",
          "-inf": "-∞",
          "-infinity": "-∞",
        } as Record<string, string>
      )[t.toLowerCase()];
    return word ?? (t !== "" && Number.isFinite(Number(t)) ? String(Number(t)) : t);
  };
  return n(x) === n(y);
};

export function Player({ qid, guide, index }: { qid: string; guide: Guide; index: number }) {
  const lang = useLang();
  const ap: Approach = guide.approaches[index];
  const [custom, setCustom] = useState<Trace | null>(null);
  const [i, setI] = useState(0);
  const [play, setPlay] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [input, setInput] = useState(() => guide.sample.map((x) => JSON.stringify(x)).join("\n"));
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [quiz, setQuiz] = useState(false);
  const [guess, setGuess] = useState("");
  const [told, setTold] = useState<{ step: number; right: boolean; shown?: boolean } | null>(null);
  const [score, setScore] = useState({ right: 0, asked: 0 });
  const t = custom ?? ap.trace;
  const last = t.steps.length - 1;
  const at = Math.min(i, last);
  const s = t.steps[at];

  useEffect(() => {
    if (!play) return;
    const id = setTimeout(() => {
      if (at >= last) setPlay(false);
      else setI(at + 1);
    }, 900 / speed);
    return () => clearTimeout(id);
  }, [play, at, last, speed]);

  const run = async () => {
    setErr("");
    let args: Json[];
    try {
      args = input
        .split("\n")
        .filter((x) => x.trim())
        .map((x) => JSON.parse(x));
    } catch {
      setErr('Write one input per line as JSON, for example [1, 2, 3] or "abc".');
      return;
    }
    setBusy(true);
    try {
      const r = await call<Trace>(`/questions/${qid}/trace`, "POST", { approach: index, args });
      if (!r.steps.length) throw new Error("Nothing to show for that input.");
      setCustom(r);
      setI(0);
      restart(quiz);
    } catch (e) {
      setErr((e as Error).message);
    }
    setBusy(false);
  };
  const q = useMemo(() => {
    if (!quiz) return null;
    // Ask about the same line and variable three times at most, so loop counters do not get dull.
    let n = 0;
    const now = question(t.steps, at);
    if (!now) return null;
    for (let k = 0; k < at; k++) if (t.steps[k].l === t.steps[at].l && question(t.steps, k)?.name === now.name) n++; // each table cell has its own name, so cells keep being asked
    return n < 3 ? now : null;
  }, [quiz, t, at]);
  const answered = told?.step === at ? told : null;
  const check = (shown = false) => {
    if (!q || answered) return;
    const right = !shown && same(guess, q.answer);
    setTold({ step: at, right, shown });
    setScore((x) => ({ right: x.right + +right, asked: x.asked + 1 }));
  };
  const restart = (on: boolean) => {
    setQuiz(on);
    setPlay(false);
    setTold(null);
    setGuess("");
    setScore({ right: 0, asked: 0 });
  };
  const go = (n: number) => {
    setTold(null);
    setGuess("");
    setPlay(false);
    setI(Math.max(0, Math.min(last, n)));
  };
  const active = lang === "python" ? [s.l] : (ap.map[s.l] ?? []);
  return (
    <section
      className="player"
      aria-label="Dry run"
      onKeyDown={(e) => {
        if ((e.target as HTMLElement).closest("textarea,input,select")) return;
        if (e.key === "ArrowRight" && q && !answered) return;
        if (e.key === "ArrowRight") {
          e.preventDefault();
          go(at + 1);
        } else if (e.key === "ArrowLeft") {
          e.preventDefault();
          go(at - 1);
        }
      }}
    >
      <div className="controls">
        <button onClick={() => go(0)} disabled={at === 0} aria-label="First step">
          ⏮
        </button>
        <button onClick={() => go(at - 1)} disabled={at === 0}>
          Back
        </button>
        <button
          className={quiz ? "" : "primary"}
          disabled={quiz}
          onClick={() => {
            if (at >= last) setI(0);
            setPlay(!play);
          }}
        >
          {play ? "Pause" : at >= last ? "Replay" : "Play"}
        </button>
        <button
          className={quiz ? "primary" : ""}
          onClick={() => go(at + 1)}
          disabled={at >= last || (!!q && !answered)}
        >
          Next
        </button>
        <input type="range" min={0} max={last} value={at} onChange={(e) => go(+e.target.value)} aria-label="Step" />
        <span className="num">
          {at + 1} / {last + 1}
        </span>
        <select value={speed} onChange={(e) => setSpeed(+e.target.value)} aria-label="Speed">
          <option value={0.5}>0.5×</option>
          <option value={1}>1×</option>
          <option value={2}>2×</option>
          <option value={4}>4×</option>
        </select>
        <label className="check">
          <input type="checkbox" checked={quiz} onChange={(e) => restart(e.target.checked)} />
          Quiz me
        </label>
      </div>
      {quiz && (
        <div className="quiz" aria-live="polite">
          {q ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (answered) go(at + 1);
                else check();
              }}
            >
              <label>
                After the highlighted line runs, what is <code>{q.name}</code>?{" "}
                <input
                  key={at}
                  autoFocus
                  value={guess}
                  readOnly={!!answered}
                  onChange={(e) => setGuess(e.target.value)}
                  autoComplete="off"
                  spellCheck={false}
                />
              </label>
              {!answered ? (
                <>
                  <button>Check</button>
                  <button key="show" type="button" className="link" onClick={() => check(true)}>
                    Show me
                  </button>
                </>
              ) : (
                <>
                  <span className={answered.right ? "good" : "bad"}>
                    {answered.right ? (
                      "Correct."
                    ) : (
                      <>
                        {answered.shown ? "It is" : "Not quite. It is"} <code>{q.answer}</code>.
                      </>
                    )}
                  </span>
                  <button key="next">Next step</button>
                </>
              )}
            </form>
          ) : (
            <span className="dim">
              {at >= last ? "End of the dry run." : "Nothing to predict on this line. Press Next."}
            </span>
          )}
          <span className="num dim">
            {score.right} of {score.asked} right
          </span>
        </div>
      )}
      <div className="split">
        <Code code={ap[lang]} lang={lang} active={active} follow />
        <State steps={t.steps} i={at} view={guide.view} />
      </div>
      <p className="dim small">
        The highlighted line is about to run. Values that just changed are outlined.
        {lang === "cpp" &&
          " State is recorded from the matching Python solution, so containers use Python-style names."}
      </p>
      {at === last && (
        <p className="ret">
          Answer: <code>{text(t.result)}</code>
        </p>
      )}
      {t.truncated && <p className="warn">Stopped after {t.steps.length} steps. Use a smaller input to see the end.</p>}
      <details>
        <summary>Try your own input</summary>
        <label className="note">
          <span>One input per line, same order and shape as the example</span>
          <textarea
            rows={guide.sample.length + 1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            spellCheck={false}
            className="mono"
          />
        </label>
        <div className="row">
          <button onClick={run} disabled={busy}>
            {busy ? "Running…" : "Run dry run"}
          </button>
          {custom && (
            <button
              onClick={() => {
                setCustom(null);
                setI(0);
                restart(quiz);
                setInput(guide.sample.map((x) => JSON.stringify(x)).join("\n"));
              }}
            >
              Back to the example
            </button>
          )}
        </div>
        {err && (
          <p className="error" role="alert">
            {err}
          </p>
        )}
      </details>
    </section>
  );
}
