"use client";
import { acceptCompletion, completionStatus } from "@codemirror/autocomplete";
import { indentWithTab } from "@codemirror/commands";
import { cpp } from "@codemirror/lang-cpp";
import { python } from "@codemirror/lang-python";
import { HighlightStyle, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { setDiagnostics } from "@codemirror/lint";
import { EditorState, Prec, StateEffect, StateField } from "@codemirror/state";
import { Decoration, DecorationSet, EditorView, keymap, WidgetType } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";
import { basicSetup } from "codemirror";
import { useEffect, useRef } from "react";
import { Fix, Lang, Problem } from "@/lib/api";

const setNow = StateEffect.define<number>();
const nowLine = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(d, tr) {
    d = d.map(tr.changes);
    for (const e of tr.effects)
      if (e.is(setNow))
        d =
          e.value >= 1 && e.value <= tr.state.doc.lines
            ? Decoration.set([Decoration.line({ class: "cm-now" }).range(tr.state.doc.line(e.value).from)])
            : Decoration.none;
    return d;
  },
  provide: (f) => EditorView.decorations.from(f),
});
/** Breaks a sentence into comment lines. */
function comment(text: string, pad: string, mark: string, width: number) {
  const out = [""];
  for (const w of text.split(/\s+/)) {
    if (out[out.length - 1] && out[out.length - 1].length + w.length > width) out.push("");
    out[out.length - 1] += (out[out.length - 1] ? " " : "") + w;
  }
  return out.map((x) => `${pad}${mark} ${x}`).join("\n");
}
/** Something shown under a line of code without being part of it. */
export type Inline = {
  key: string;
  line: number;
  at?: string;
  kind: "fix" | "bug" | "think" | "good";
  text: string;
  fixes?: Fix[];
  proof?: string;
  claude?: boolean;
};
class Note extends WidgetType {
  constructor(
    readonly n: Inline,
    readonly pad: string,
    readonly mark: string,
    readonly act: (what: "apply" | "keep" | "close", n: Inline) => void,
  ) {
    super();
  }
  eq(o: Note) {
    return (
      o.n.key === this.n.key &&
      o.n.text === this.n.text &&
      o.n.proof === this.n.proof &&
      JSON.stringify(o.n.fixes) === JSON.stringify(this.n.fixes)
    );
  }
  ignoreEvent() {
    return true;
  }
  toDOM() {
    const wrap = document.createElement("div"),
      box = document.createElement("div");
    wrap.className = "cm-notewrap";
    wrap.append(box);
    box.className = `cm-note ${this.n.kind}`;
    box.setAttribute("role", "note");
    const say = document.createElement("span");
    say.textContent = `${this.mark} ${this.n.claude ? "Claude: " : ""}${this.n.text}`;
    box.style.paddingLeft = `min(${this.pad.replace(/\t/g, "    ").length + 1}ch, 30%)`;
    box.append(say);
    const button = (t: string, what: "apply" | "keep" | "close", label?: string) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = t;
      if (label) b.setAttribute("aria-label", label);
      b.onmousedown = (e) => e.preventDefault();
      b.onclick = () => this.act(what, this.n);
      return b;
    };
    const fixes = this.n.fixes ?? [];
    fixes.forEach((f, i) => {
      const row = document.createElement("div"),
        c = document.createElement("code");
      row.className = "cm-fix";
      c.textContent = f.text.trim() || "(remove this line)";
      row.append(f.line === this.n.line ? "" : `line ${f.line}: `, c);
      if (i === fixes.length - 1) {
        const b = button("Fix it", "apply", "Fix it. The Tab key does the same."),
          k = document.createElement("kbd");
        k.textContent = "Tab";
        b.append(k);
        row.append(b, this.n.proof ?? "");
      }
      box.append(row);
    });
    if (this.n.claude && this.n.kind !== "fix")
      box.append(
        button("Keep", "keep", "Keep this as a comment in the code"),
        button("×", "close", "Hide this comment"),
      );
    return wrap;
  }
}
const setNotes = StateEffect.define<{ notes: Inline[]; mark: string; act: Note["act"] }>();
const noteField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(d, tr) {
    d = d.map(tr.changes);
    for (const e of tr.effects)
      if (e.is(setNotes)) {
        const doc = tr.state.doc,
          put = e.value.notes.flatMap((n) => {
            let line = Math.min(n.line, doc.lines);
            if (n.at !== undefined && doc.line(line).text !== n.at) {
              // the code moved while Claude was reading; follow the line, or drop the note
              let best = 0;
              for (let i = 1; i <= doc.lines; i++)
                if (
                  n.at.trim() &&
                  doc.line(i).text === n.at &&
                  (!best || Math.abs(i - n.line) < Math.abs(best - n.line))
                )
                  best = i;
              if (!best) return [];
              line = best;
            }
            const l = doc.line(line);
            return [
              Decoration.widget({
                widget: new Note(n, /^\s*/.exec(l.text)![0], e.value.mark, e.value.act),
                side: 1,
                block: true,
              }).range(l.to),
            ];
          });
        d = Decoration.set(put, true);
      }
    return d;
  },
  provide: (f) => EditorView.decorations.from(f),
});
/** Swaps the wrong lines for the right ones, where they still read as they did. One undo brings them back. */
function apply(v: EditorView, fixes: Fix[]) {
  const seen = new Set<number>(),
    changes = fixes.flatMap((f) => {
      if (f.line > v.state.doc.lines || seen.has(f.line)) return [];
      const l = v.state.doc.line(f.line);
      if (l.text !== f.old) return [];
      seen.add(f.line);
      return [
        f.text.trim() || l.to === v.state.doc.length
          ? { from: l.from, to: l.to, insert: f.text }
          : { from: l.from, to: l.to + 1 },
      ];
    });
  if (!changes.length) return false;
  v.dispatch({ changes, userEvent: "input.fix" });
  v.focus();
  return true;
}
const theme = EditorView.theme(
  {
    "&": { height: "100%", fontSize: "13.5px", backgroundColor: "transparent" },
    "&.cm-focused": { outline: "none" },
    ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "1.65", fontVariantLigatures: "none" },
    ".cm-content": { padding: "12px 0", caretColor: "var(--now)" },
    ".cm-gutters": { backgroundColor: "transparent", color: "var(--faint)", border: "0", paddingLeft: "6px" },
    ".cm-activeLine,.cm-activeLineGutter": { backgroundColor: "rgba(255,255,255,.035)" },
    ".cm-cursor": { borderLeftColor: "var(--now)", borderLeftWidth: "2px" },
    "&.cm-focused .cm-selectionBackground,.cm-selectionBackground,::selection": {
      backgroundColor: "#4a3d63 !important",
    },
    ".cm-now": { backgroundColor: "var(--nowbg) !important", boxShadow: "inset 3px 0 var(--now)" },
    ".cm-matchingBracket": { backgroundColor: "#3b374a !important", outline: "none" },
    ".cm-tooltip": {
      backgroundColor: "var(--raise)",
      border: "1px solid var(--edge)",
      borderRadius: "8px",
      overflow: "hidden",
    },
    ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "#4a3d63", color: "var(--text)" },
    ".cm-panels": { backgroundColor: "var(--raise)", color: "var(--text)" },
    ".cm-foldPlaceholder": { backgroundColor: "var(--raise)", border: "0", color: "var(--dim)" },
  },
  { dark: true },
);
const colours = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.modifier, t.operatorKeyword], color: "#c792ea" },
  { tag: [t.typeName, t.className, t.standard(t.typeName)], color: "#7fd6ff" },
  {
    tag: [t.function(t.variableName), t.function(t.definition(t.variableName)), t.function(t.propertyName)],
    color: "#82aaff",
  },
  { tag: [t.string, t.character], color: "#a8e08f" },
  { tag: [t.number, t.bool, t.null], color: "#8fe3d0" },
  { tag: t.comment, color: "#7d788c", fontStyle: "italic" },
  { tag: [t.processingInstruction, t.meta], color: "#ffcb6b" },
]);

export function Editor({
  value,
  lang,
  onChange,
  onRun,
  now,
  problems,
  notes,
  onClose,
  label,
}: {
  value: string;
  lang: Lang;
  onChange: (v: string) => void;
  onRun: () => void;
  now: number;
  problems: Problem[];
  notes: Inline[];
  onClose: (key: string) => void;
  label: string;
}) {
  const box = useRef<HTMLDivElement>(null),
    view = useRef<EditorView | null>(null);
  const on = useRef({ onChange, onRun, onClose, notes });
  const first = useRef(value);
  useEffect(() => {
    on.current = { onChange, onRun, onClose, notes };
  });
  useEffect(() => {
    const v = new EditorView({
      parent: box.current!,
      state: EditorState.create({
        doc: first.current,
        extensions: [
          Prec.highest(
            keymap.of([
              {
                key: "Mod-Enter",
                run: () => {
                  on.current.onRun();
                  return true;
                },
              },
              {
                key: "Tab",
                run: (v) => {
                  if (completionStatus(v.state) === "active") return acceptCompletion(v);
                  const ns = on.current.notes.filter((n) => n.fixes?.length),
                    ok = apply(
                      v,
                      ns.flatMap((n) => n.fixes!),
                    );
                  if (ok) ns.forEach((n) => on.current.onClose(n.key));
                  return ok;
                },
              },
            ]),
          ),
          basicSetup,
          keymap.of([indentWithTab]),
          indentUnit.of("    "),
          EditorState.tabSize.of(4),
          lang === "cpp" ? cpp() : python(),
          nowLine,
          noteField,
          theme,
          syntaxHighlighting(colours),
          EditorView.contentAttributes.of({ "aria-label": label }),
          EditorView.updateListener.of((u) => {
            if (u.docChanged) on.current.onChange(u.state.doc.toString());
          }),
        ],
      }),
    });
    view.current = v;
    return () => {
      first.current = v.state.doc.toString();
      v.destroy();
      view.current = null;
    };
  }, [lang, label]);
  useEffect(() => {
    // Replaced from outside, for example "Start over". Goes through the editor's history, so undo brings it back.
    const v = view.current;
    if (v && value !== v.state.doc.toString())
      v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: value } });
  }, [value]);
  useEffect(() => {
    const mark = lang === "cpp" ? "//" : "#";
    view.current?.dispatch({
      effects: setNotes.of({
        notes,
        mark,
        act: (what, n) => {
          const v = view.current;
          if (!v) return;
          if (what === "apply") apply(v, n.fixes ?? []);
          if (what === "keep") {
            const doc = v.state.doc;
            let line = Math.min(n.line, doc.lines);
            for (let i = 1; n.at !== undefined && doc.line(line).text !== n.at && i <= doc.lines; i++)
              if (doc.line(i).text === n.at) line = i;
            const l = doc.line(line);
            v.dispatch({
              changes: { from: l.from, insert: comment(n.text, /^\s*/.exec(l.text)![0], mark, 76) + "\n" },
            });
          }
          on.current.onClose(n.key);
        },
      }),
    });
  }, [notes, lang]);
  useEffect(() => {
    view.current?.dispatch({ effects: setNow.of(now) });
  }, [now, value]);
  useEffect(() => {
    const v = view.current;
    if (!v) return;
    v.dispatch(
      setDiagnostics(
        v.state,
        problems
          .filter((p) => p.line >= 1 && p.line <= v.state.doc.lines)
          .map((p) => {
            const l = v.state.doc.line(p.line),
              lead = l.text.length - l.text.trimStart().length;
            return {
              from: Math.min(l.from + lead, l.to),
              to: l.to,
              severity: p.calm ? ("info" as const) : ("error" as const),
              message: p.message,
            };
          }),
      ),
    );
  }, [problems]);
  return <div ref={box} className="editor" />;
}
