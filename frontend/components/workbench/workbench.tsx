"use client";
import { FlaskConical } from "lucide-react";
import dynamic from "next/dynamic";
import { useState } from "react";
import { Draft, Guide, Json, Lang, MyTest } from "@/lib/api";
import { bare, toLines } from "./code";
import { CoachPanel } from "./coach-panel";
import { PicturePanel } from "./picture-panel";
import { TestsPanel } from "./tests-panel";
import { useCoach } from "./use-coach";
import { useDraft } from "./use-draft";
import { useLive } from "./use-live";
import { useSyntax } from "./use-syntax";
import { useTests } from "./use-tests";

const Editor = dynamic(() => import("./editor").then((m) => m.Editor), {
  ssr: false,
  loading: () => <div className="editor" />,
});

type Props = {
  q: { id: string; url: string; content: Guide | null; starters: Record<Lang, string>; tests: MyTest[] };
  kept?: Draft;
  onDraft: (l: Lang, d: Draft) => void;
  lang: Lang;
  minutes: number;
  onStart: () => void;
  onHelped: () => void;
};

/** The editor with its live picture, tests and coach. Each hook below owns one of them; this component only connects them. */
export function Workbench({ q, kept, onDraft, lang, minutes, onStart, onHelped }: Props) {
  const guide = q.content?.verified ? q.content : null;
  const start = q.starters[lang];
  const [code, setCode] = useState(kept?.code ?? start);
  const [initial] = useState<Draft>(kept ?? { code: start, seen: "" });
  const [mine, setMine] = useState(q.tests);
  const [auto, setAuto] = useState(() => localStorage.getItem("coach") !== "off");
  const touched = bare(code) !== bare(start);
  const canTest = !!guide || mine.length > 0;

  const draft = useDraft(q.id, lang, code, initial);
  const live = useLive(q.id, lang, code, touched, guide?.sample ?? q.tests[0]?.args ?? []);
  const tests = useTests(q.id, lang, code, live.answers && canTest && touched);
  const syntax = useSyntax(lang, code, auto && touched);
  const coach = useCoach({
    qid: q.id,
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
  });

  const change = (v: string) => {
    setCode(v);
    onDraft(lang, { code: v, seen: initial.seen });
    if (bare(v) !== bare(start)) onStart();
  };
  const startOver = () => {
    change(start);
    tests.clear();
    live.clear();
  };
  const watch = (args: Json[]) => {
    live.watch(args);
    document.getElementById("picture")?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };
  const addMine = (m: MyTest[]) => {
    setMine(m);
    if (!live.input.trim() && m.length) live.setInput(toLines(m[0].args));
  };
  const name = lang === "cpp" ? "C++" : "Python";
  return (
    <div className="bench">
      <section className="panel write" aria-label="Your code">
        <div className="controls">
          <strong>{name}</strong>
          <span className="dim small" role="status">
            {draft.state}
          </span>
          <span className="push" />
          {touched && (
            <button className="link" onClick={startOver}>
              Start over
            </button>
          )}
          <button
            className="primary"
            disabled={tests.testing}
            onClick={() => void tests.test()}
            title="Ctrl or Cmd + Enter"
          >
            <FlaskConical size={15} aria-hidden="true" />
            {tests.testing ? "Running…" : "Run tests"}
          </button>
        </div>
        {draft.other && (
          <p className="warn" role="alert">
            You changed this code in another tab, so nothing here is being saved.{" "}
            <button onClick={() => location.reload()}>Load the other version</button>{" "}
            <button onClick={draft.mine}>Keep this one</button>
          </p>
        )}
        <Editor
          value={code}
          lang={lang}
          onChange={change}
          onRun={() => {
            if (!tests.testing) void tests.test();
          }}
          now={!live.stale && touched && live.steps.length ? live.steps[live.at].l : 0}
          problems={syntax.found.list}
          notes={coach.notes}
          onClose={coach.hide}
          label={`${name} editor. Press Escape, then Tab, to leave it.`}
        />
        <TestsPanel
          qid={q.id}
          res={tests.current}
          busy={tests.testing && !tests.current}
          mine={mine}
          setMine={addMine}
          hasGuide={!!guide}
          onWatch={watch}
        />
      </section>
      <div className="side">
        <PicturePanel live={live} />
        <CoachPanel coach={coach} auto={auto} setAuto={setAuto} />
      </div>
    </div>
  );
}
