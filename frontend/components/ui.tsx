"use client";
import hljs from "highlight.js/lib/core";
import cpp from "highlight.js/lib/languages/cpp";
import python from "highlight.js/lib/languages/python";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { BookOpen, Boxes, Code2, Crosshair, GitBranch, Lightbulb, Mic, Network, Newspaper, RotateCcw, TriangleAlert } from "lucide-react";
import { call, Card, Lang } from "@/lib/api";
import { useLang } from "./shell";

hljs.registerLanguage("python", python);
hljs.registerLanguage("cpp", cpp);

export const Diff = ({ d }: { d?: string }) => (d ? <span className={`diff ${d.toLowerCase()}`}>{d}</span> : null);
const ICONS = { question: Code2, review: RotateCcw, lesson: Lightbulb, mock: Mic, story: BookOpen, found: Newspaper, hld_block: Network, hld_design: Network, lld_lesson: Boxes, lld_problem: Boxes };
export function KindIcon({ kind, track }: { kind: string; track: string }) {
  const I = ICONS[kind as keyof typeof ICONS] ?? Code2;
  return <span className={`ico ${kind === "review" ? "review" : track}`} aria-hidden="true"><I size={16} /></span>;
}
/** How a question relates, what it tests, and where people slip. */
export function Points({ card }: { card: Card }) {
  return <ul className="points"><li className="relates"><GitBranch size={13} aria-hidden="true" /><span><b>How it relates</b>{card.relates}</span></li>
    <li className="tests"><Crosshair size={13} aria-hidden="true" /><span><b>What it tests</b>{card.tests}</span></li>
    <li className="trap"><TriangleAlert size={13} aria-hidden="true" /><span><b>Watch out</b>{card.trap}</span></li></ul>;
}
export function Ring({ value, size = 132, children }: { value: number; size?: number; children: React.ReactNode }) {
  const r = size / 2 - 8, c = 2 * Math.PI * r;
  return <div className="ring" style={{ width: size, height: size }}><svg width={size} height={size} aria-hidden="true"><defs><linearGradient id="ember" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#ffb057" /><stop offset="1" stopColor="#ff5470" /></linearGradient></defs>
    <circle cx={size / 2} cy={size / 2} r={r} /><circle className="on" cx={size / 2} cy={size / 2} r={r} strokeDasharray={c} strokeDashoffset={c * (1 - Math.min(1, Math.max(0, value)))} /></svg><div>{children}</div></div>;
}
export const Load = ({ error }: { error: string | null }) => (error ? <p className="error" role="alert">{error}</p> : <p className="dim">Loading…</p>);

/** Splits highlighted HTML into lines without breaking spans that cross a newline. */
function lines(code: string, lang: Lang) {
  const html = hljs.highlight(code.replace(/\n$/, ""), { language: lang }).value;
  const open: string[] = [];
  return html.split("\n").map((ln) => {
    const start = open.join("");
    for (const m of ln.matchAll(/<span[^>]*>|<\/span>/g)) { if (m[0] === "</span>") open.pop(); else open.push(m[0]); }
    return start + ln + "</span>".repeat(open.length);
  });
}

export function Code({ code, lang, active = [], follow = false }: { code: string; lang: Lang; active?: number[]; follow?: boolean }) {
  const ls = useMemo(() => lines(code, lang), [code, lang]);
  const box = useRef<HTMLPreElement>(null);
  const first = active[0];
  useEffect(() => {
    const el = box.current?.children[(first ?? 1) - 1] as HTMLElement | undefined;
    if (follow && first && el && box.current) {
      const b = box.current;
      if (el.offsetTop < b.scrollTop || el.offsetTop + el.offsetHeight > b.scrollTop + b.clientHeight) b.scrollTop = el.offsetTop - b.clientHeight / 2;
    }
  }, [first, follow]);
  return (
    <pre className="code" ref={box} tabIndex={0} aria-label={`${lang === "cpp" ? "C++" : "Python"} code`}>
      {ls.map((h, i) => <code key={i} className={active.includes(i + 1) ? "line now" : "line"}><i>{i + 1}</i><span dangerouslySetInnerHTML={{ __html: h || " " }} /></code>)}
    </pre>
  );
}

let seq = 0;
function Mermaid({ code }: { code: string }) {
  const [svg, setSvg] = useState("");
  const [bad, setBad] = useState(false);
  useEffect(() => {
    let live = true;
    import("mermaid").then(async ({ default: m }) => {
      m.initialize({ startOnLoad: false, theme: "dark", securityLevel: "strict", fontFamily: "inherit" });
      try { const r = await m.render(`mm${++seq}`, code); if (live) setSvg(r.svg); } catch { if (live) setBad(true); }
    });
    return () => { live = false; };
  }, [code]);
  if (bad) return <><p className="dim">This diagram could not be drawn. Its source:</p><pre className="code plain">{code}</pre></>;
  return <div className="mermaid" dangerouslySetInnerHTML={{ __html: svg }} />;
}

/** Markdown. Adjacent python/cpp fences collapse to the chosen language. */
export function Md({ children }: { children: string }) {
  const lang = useLang();
  const text = useMemo(() => {
    const other = lang === "cpp" ? "python" : "cpp";
    const pair = /^```python\n[\s\S]*?^```\s*\n+^```cpp\n[\s\S]*?^```[ \t]*$/gm;
    return children.replace(pair, (p) => p.replace(new RegExp("^```" + other + "\\n[\\s\\S]*?^```[ \\t]*\\n?", "m"), ""));
  }, [children, lang]);
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
        pre: ({ children }) => <>{children}</>,
        table: ({ children }) => <div className="scroll"><table>{children}</table></div>,
        a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
        code: ({ className, children }) => {
          const l = /language-(\w+)/.exec(className ?? "")?.[1], s = String(children);
          if (l === "mermaid") return <Mermaid code={s} />;
          if (l === "python" || l === "cpp") return <Code code={s} lang={l} />;
          return s.includes("\n") ? <pre className="code plain">{s}</pre> : <code>{s}</code>;
        },
      }}>{text}</ReactMarkdown>
    </div>
  );
}

/** Autosaving note. */
export function Note({ kind, id, initial, label, rows = 5, placeholder, onSaved }: { kind: string; id: string; initial: string; label: string; rows?: number; placeholder?: string; onSaved?: (v: string) => void }) {
  const [v, setV] = useState(initial);
  const [state, setState] = useState<"" | "Saving…" | "Saved" | string>("");
  const saved = useRef(initial);
  const latest = useRef(initial);
  const path = `/notes/${kind}/${id}`;
  useEffect(() => {
    latest.current = v;
    if (v === saved.current) return;
    const t = setTimeout(() => {
      setState("Saving…");
      call(path, "PUT", { body: v }).then(() => { saved.current = v; setState("Saved"); onSaved?.(v); }, (e) => setState(`Not saved: ${e.message}`));
    }, 600);
    return () => clearTimeout(t);
  }, [v, path, onSaved]);
  useEffect(() => { // Save the last words when leaving the page or closing the tab.
    const flush = () => { if (latest.current !== saved.current) void call(path, "PUT", { body: latest.current }, true).catch(() => {}); };
    window.addEventListener("pagehide", flush);
    return () => { window.removeEventListener("pagehide", flush); flush(); };
  }, [path]);
  return (
    <label className="note"><span>{label} <em className={state.startsWith("Not") ? "error" : "dim"} role="status">{state}</em></span>
      <textarea rows={rows} value={v} placeholder={placeholder} onChange={(e) => setV(e.target.value)} />
    </label>
  );
}
