import { Lightbulb, Send, Sparkles } from "lucide-react";
import { useState } from "react";
import type { Coach, Comment } from "./use-coach";

/** Claude's comments, the hint button and the question box. */
export function CoachPanel({ coach, auto, setAuto }: { coach: Coach; auto: boolean; setAuto: (on: boolean) => void }) {
  const { said, trouble } = coach;
  const [ask, setAsk] = useState("");
  return (
    <section className="panel coach" aria-label="Coach">
      <div className="controls">
        <strong>
          <Sparkles size={15} aria-hidden="true" /> Claude
        </strong>
        <span className="dim small">{coach.thinking ? "Reading your code…" : ""}</span>
        <span className="push" />
        <label className="check">
          <input
            type="checkbox"
            checked={auto}
            onChange={(e) => {
              setAuto(e.target.checked);
              coach.clearTrouble();
              localStorage.setItem("coach", e.target.checked ? "on" : "off");
            }}
          />
          Comment while I write
        </label>
      </div>
      <div aria-live="polite">
        {said.slice(0, 1).map((x) => (
          <Said key={x.id} x={x} />
        ))}
      </div>
      {!said.length && !trouble && (
        <p className="empty">
          {auto
            ? "Pause while writing and a short thought appears here. When your finished code gives a wrong answer, you get the mistake and a tested fix."
            : "Ask for a hint or type a question."}
        </p>
      )}
      {trouble && (
        <p className="warn" role="alert">
          {trouble}
        </p>
      )}
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          if (ask.trim())
            void coach.comment("ask", ask.trim()).then((ok) => {
              if (ok) setAsk("");
            });
        }}
      >
        <button type="button" disabled={coach.thinking} onClick={() => void coach.comment("hint")}>
          <Lightbulb size={15} aria-hidden="true" />
          Give me a hint
        </button>
        <input
          className="grow"
          value={ask}
          maxLength={1000}
          onChange={(e) => setAsk(e.target.value)}
          placeholder="Ask about your code"
          aria-label="Ask about your code"
        />
        <button disabled={coach.thinking || !ask.trim()} aria-label="Ask">
          <Send size={15} aria-hidden="true" />
        </button>
      </form>
      {said.length > 1 && (
        <details>
          <summary>Earlier ({said.length - 1})</summary>
          {said.slice(1).map((x) => (
            <Said key={x.id} x={x} />
          ))}
        </details>
      )}
      <p className="dim small">
        Checking, tests and the picture run on your computer. Claude is asked only when they are not enough, through
        your own login.
      </p>
    </section>
  );
}

function Said({ x }: { x: Comment }) {
  return (
    <div className={`said ${x.mood}`}>
      {x.q && <p className="dim small">You asked: {x.q}</p>}
      <p>
        {x.say.split(/`([^`]+)`/).map((s, i) => (i % 2 ? <code key={i}>{s}</code> : s))}
        {x.line > 0 && <span className="pill">line {x.line}</span>}
      </p>
    </div>
  );
}
