import { Play } from "lucide-react";
import { State, text } from "../player";
import type { LiveRun } from "./use-live";

/** Draws the recorded steps of your code, with the input they were run on. */
export function PicturePanel({ live }: { live: LiveRun }) {
  const { steps, at, last, go, shown, fresh, stale, midway, down, drawing, args, input, setInput } = live;
  return (
    <section className="panel picture" id="picture" aria-label="What your code does">
      <div className="controls">
        <strong>Live picture</strong>
        <span className="dim small">{drawing ? "Updating…" : stale ? "Showing your last working version" : ""}</span>
        <span className="push" />
        {steps.length > 0 && (
          <>
            <button onClick={() => go(0)} disabled={at === 0} aria-label="First step">
              ⏮
            </button>
            <button onClick={() => go(at - 1)} disabled={at === 0}>
              Back
            </button>
            <button onClick={live.togglePlay}>
              {live.playing ? (
                "Pause"
              ) : (
                <>
                  <Play size={13} aria-hidden="true" />
                  Play
                </>
              )}
            </button>
            <button onClick={() => go(at + 1)} disabled={at >= last}>
              Next
            </button>
          </>
        )}
      </div>
      {steps.length > 0 && (
        <div className="controls">
          <input type="range" min={0} max={last} value={at} onChange={(e) => go(+e.target.value)} aria-label="Step" />
          <span className="num dim">
            {at + 1} / {last + 1}
          </span>
        </div>
      )}
      {down ? (
        <p className="error" role="alert">
          {down}
        </p>
      ) : (
        fresh?.error && (
          <p className={stale || midway ? "notyet" : "warn"}>
            {stale ? "Not runnable yet. " : ""}
            {fresh.error}
            {!stale && fresh.line ? ` (line ${fresh.line})` : ""}
          </p>
        )
      )}
      {fresh?.truncated && steps.length > 0 && (
        <p className="warn">
          Stopped after {steps.length} steps. If the input is small, look for a loop that never ends.
        </p>
      )}
      {steps.length > 0 ? (
        <div className={stale ? "stale" : ""}>
          <State steps={steps} i={at} view={shown!.view} />
          {at === last && !shown!.error && !shown!.truncated && (
            <p className="ret">
              Answer: <code>{text(shown!.result)}</code>
              {shown!.ok === true && <span className="good"> Correct</span>}
              {shown!.ok === false && (
                <span className="bad">
                  {" "}
                  Expected <code>{text(shown!.want!)}</code>
                </span>
              )}
            </p>
          )}
        </div>
      ) : (
        !fresh?.error &&
        !down && (
          <p className="empty">
            {args?.length
              ? "Start writing. After each pause your code runs on the input below, and every variable shows up here."
              : "Give your code an input below, one value per line."}
          </p>
        )
      )}
      {fresh?.printed && (
        <>
          <h4>Printed</h4>
          <pre className="code plain">{fresh.printed}</pre>
        </>
      )}
      <label className="note">
        <span>
          Input, one value per line
          {!args && <em className="error"> This is not valid yet. Write values like [1, 2, 3] or &quot;abc&quot;.</em>}
        </span>
        <textarea
          className="mono"
          rows={Math.min(5, Math.max(2, input.split("\n").length))}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          spellCheck={false}
        />
      </label>
    </section>
  );
}
