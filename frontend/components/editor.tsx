"use client";
import { indentWithTab } from "@codemirror/commands";
import { cpp } from "@codemirror/lang-cpp";
import { python } from "@codemirror/lang-python";
import { HighlightStyle, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { setDiagnostics } from "@codemirror/lint";
import { EditorState, Prec, StateEffect, StateField } from "@codemirror/state";
import { Decoration, DecorationSet, EditorView, keymap } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";
import { basicSetup } from "codemirror";
import { useEffect, useRef } from "react";
import { Lang, Problem } from "@/lib/api";

const setNow = StateEffect.define<number>();
const nowLine = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(d, tr) {
    d = d.map(tr.changes);
    for (const e of tr.effects) if (e.is(setNow)) d = e.value >= 1 && e.value <= tr.state.doc.lines ? Decoration.set([Decoration.line({ class: "cm-now" }).range(tr.state.doc.line(e.value).from)]) : Decoration.none;
    return d;
  },
  provide: (f) => EditorView.decorations.from(f),
});
const theme = EditorView.theme({
  "&": { height: "100%", fontSize: "13.5px", backgroundColor: "transparent" }, "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "1.65", fontVariantLigatures: "none" }, ".cm-content": { padding: "12px 0", caretColor: "var(--now)" },
  ".cm-gutters": { backgroundColor: "transparent", color: "var(--faint)", border: "0", paddingLeft: "6px" }, ".cm-activeLine,.cm-activeLineGutter": { backgroundColor: "rgba(255,255,255,.035)" },
  ".cm-cursor": { borderLeftColor: "var(--now)", borderLeftWidth: "2px" }, "&.cm-focused .cm-selectionBackground,.cm-selectionBackground,::selection": { backgroundColor: "#4a3d63 !important" },
  ".cm-now": { backgroundColor: "var(--nowbg) !important", boxShadow: "inset 3px 0 var(--now)" }, ".cm-matchingBracket": { backgroundColor: "#3b374a !important", outline: "none" },
  ".cm-tooltip": { backgroundColor: "var(--raise)", border: "1px solid var(--edge)", borderRadius: "8px", overflow: "hidden" }, ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "#4a3d63", color: "var(--text)" },
  ".cm-panels": { backgroundColor: "var(--raise)", color: "var(--text)" }, ".cm-foldPlaceholder": { backgroundColor: "var(--raise)", border: "0", color: "var(--dim)" },
}, { dark: true });
const colours = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.modifier, t.operatorKeyword], color: "#c792ea" }, { tag: [t.typeName, t.className, t.standard(t.typeName)], color: "#7fd6ff" },
  { tag: [t.function(t.variableName), t.function(t.definition(t.variableName)), t.function(t.propertyName)], color: "#82aaff" }, { tag: [t.string, t.character], color: "#a8e08f" },
  { tag: [t.number, t.bool, t.null], color: "#ffb26b" }, { tag: t.comment, color: "#7d788c", fontStyle: "italic" }, { tag: [t.processingInstruction, t.meta], color: "#ffcb6b" },
]);

export function Editor({ value, lang, onChange, onRun, now, problems, label }: { value: string; lang: Lang; onChange: (v: string) => void; onRun: () => void; now: number; problems: Problem[]; label: string }) {
  const box = useRef<HTMLDivElement>(null), view = useRef<EditorView | null>(null);
  const on = useRef({ onChange, onRun });
  const first = useRef(value);
  useEffect(() => { on.current = { onChange, onRun }; });
  useEffect(() => {
    const v = new EditorView({ parent: box.current!, state: EditorState.create({ doc: first.current, extensions: [
      Prec.highest(keymap.of([{ key: "Mod-Enter", run: () => { on.current.onRun(); return true; } }])),
      basicSetup, keymap.of([indentWithTab]), indentUnit.of("    "), EditorState.tabSize.of(4), lang === "cpp" ? cpp() : python(), nowLine, theme, syntaxHighlighting(colours),
      EditorView.contentAttributes.of({ "aria-label": label }), EditorView.updateListener.of((u) => { if (u.docChanged) on.current.onChange(u.state.doc.toString()); }),
    ] }) });
    view.current = v;
    return () => { first.current = v.state.doc.toString(); v.destroy(); view.current = null; };
  }, [lang, label]);
  useEffect(() => { // Replaced from outside, for example "Start over". Goes through the editor's history, so undo brings it back.
    const v = view.current;
    if (v && value !== v.state.doc.toString()) v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: value } });
  }, [value]);
  useEffect(() => { view.current?.dispatch({ effects: setNow.of(now) }); }, [now, value]);
  useEffect(() => {
    const v = view.current;
    if (!v) return;
    v.dispatch(setDiagnostics(v.state, problems.filter((p) => p.line >= 1 && p.line <= v.state.doc.lines).map((p) => {
      const l = v.state.doc.line(p.line), lead = l.text.length - l.text.trimStart().length;
      return { from: Math.min(l.from + lead, l.to), to: l.to, severity: "error" as const, message: p.message };
    })));
  }, [problems]);
  return <div ref={box} className="editor" />;
}
