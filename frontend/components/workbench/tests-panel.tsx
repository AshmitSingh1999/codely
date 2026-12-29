import { CircleCheck, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { call, Case, Json, MyTest, Tested } from "@/lib/api";
import { text } from "../player";

function Row({ c, onWatch }: { c: Case; onWatch: (a: Json[]) => void }) {
  return (
    <dl className="case">
      <div>
        <dt>Input</dt>
        <dd>
          <code>{c.args.map(text).join(", ")}</code>
        </dd>
      </div>
      <div>
        <dt>Expected</dt>
        <dd>
          <code>{text(c.want)}</code>
        </dd>
      </div>
      <div>
        <dt>Yours</dt>
        <dd>
          <code className={c.ok ? "good" : "bad"}>{c.ran ? text(c.got) : "did not finish"}</code>
        </dd>
      </div>
      <button onClick={() => onWatch(c.args)}>Watch this case</button>
    </dl>
  );
}

/** The verdict, the cases, and the tests you added yourself. */
export function TestsPanel({
  qid,
  res,
  busy,
  mine,
  setMine,
  hasGuide,
  onWatch,
}: {
  qid: string;
  res: Tested | null;
  busy: boolean;
  mine: MyTest[];
  setMine: (m: MyTest[]) => void;
  hasGuide: boolean;
  onWatch: (a: Json[]) => void;
}) {
  const [paste, setPaste] = useState("");
  const [msg, setMsg] = useState("");
  const [pick, setPick] = useState<number | null>(null);
  const all = res && !res.error && res.total > 0 && res.passed === res.total;
  const add = () =>
    call<MyTest[]>(`/questions/${qid}/tests`, "POST", { text: paste }).then(
      (m) => {
        setMsg(m.length > mine.length ? `Added ${m.length - mine.length}.` : "You already have these.");
        setMine(m);
        setPaste("");
      },
      (e) => setMsg(e.message),
    );
  return (
    <div className="tests" aria-live="polite">
      {busy ? (
        <p className="dim">Running the tests…</p>
      ) : (
        res && (
          <>
            <p className={`verdict ${all ? "good" : "bad"}`}>
              {all ? <CircleCheck size={18} aria-hidden="true" /> : <TriangleAlert size={18} aria-hidden="true" />}
              {all
                ? `All ${res.total} tests passed`
                : res.total
                  ? `${res.passed} of ${res.total} tests passed`
                  : "Could not run"}
            </p>
            {res.error && (
              <p className="bad">
                {res.error}
                {res.line && !res.error.startsWith("Line") ? ` (line ${res.line})` : ""}
              </p>
            )}
            {res.fail && (
              <>
                <h4>First one that fails{res.fail.random ? ", from the random tests" : ""}</h4>
                <Row c={res.fail} onWatch={onWatch} />
              </>
            )}
            {res.cases.length > 0 && (
              <div className="pills">
                {res.cases.map((c, i) => (
                  <button
                    key={i}
                    aria-pressed={pick === i}
                    className={`pillb ${c.ok ? "good" : "bad"}`}
                    onClick={() => setPick(pick === i ? null : i)}
                  >
                    {c.mine ? "Yours" : "Case"} {i + 1}
                    <span className="sr">{c.ok ? ", passed" : ", failed"}</span>
                  </button>
                ))}
              </div>
            )}
            {pick !== null && res.cases[pick] && <Row c={res.cases[pick]} onWatch={onWatch} />}
            {res.printed && (
              <>
                <h4>Printed</h4>
                <pre className="code plain">{res.printed}</pre>
              </>
            )}
          </>
        )
      )}
      <details className="mine" open={!hasGuide && !mine.length}>
        <summary>Your tests{mine.length > 0 && ` (${mine.length})`}</summary>
        <p className="dim small">
          Copy the examples from the question page, from “Input:” to the end of “Output:”, and paste them here. They
          stay on this computer.
          {!hasGuide && " Your answer has to match exactly, so another valid order counts as different."}
        </p>
        {mine.map((m) => (
          <div key={m.id} className="row small">
            <code>
              {m.args.map(text).join(", ")} → {text(m.want)}
            </code>
            <button className="link" onClick={() => onWatch(m.args)}>
              Watch
            </button>
            <button
              className="link"
              onClick={() =>
                call<MyTest[]>(`/questions/${qid}/tests/${m.id}`, "DELETE").then(setMine, (e) => setMsg(e.message))
              }
            >
              Remove
            </button>
          </div>
        ))}
        <textarea
          className="mono"
          rows={3}
          value={paste}
          onChange={(e) => setPaste(e.target.value)}
          spellCheck={false}
          aria-label="Examples to add"
          placeholder={"Input: nums = [2,7,11,15], target = 9\nOutput: [0,1]"}
        />
        <div className="row">
          <button disabled={!paste.trim()} onClick={add}>
            Add as tests
          </button>
          <span className="dim small" role="status">
            {msg}
          </span>
        </div>
      </details>
    </div>
  );
}
