"use client";
import { useState } from "react";
import { DatePicker, LangPicker, okDates, useSettings } from "@/components/shell";
export default function SettingsPage() {
  const { s, save } = useSettings();
  const [h, setH] = useState(s.hours);
  const [d, setD] = useState([s.start, s.end]);
  const [msg, setMsg] = useState("");
  const go = (x: Parameters<typeof save>[0]) =>
    save(x).then(
      () => setMsg("Saved"),
      (e) => setMsg(e.message),
    );
  return (
    <>
      <header className="head">
        <h1>Settings</h1>
      </header>
      <section className="panel">
        <h2>Language</h2>
        <p className="dim">Used for the editor, every solution, dry run and template.</p>
        <LangPicker value={s.language} onPick={(language) => go({ language })} />
      </section>
      <section className="panel">
        <h2>
          <label htmlFor="h">Hours on a normal day</label>
        </h2>
        <p className="dim">Used to forecast the month. Each morning you can enter that day&apos;s real hours.</p>
        <div className="row">
          <input id="h" type="number" min={1} max={14} step={0.5} value={h} onChange={(e) => setH(+e.target.value)} />
          <button disabled={!(h >= 1 && h <= 14)} onClick={() => go({ hours: h })}>
            Save hours
          </button>
        </div>
      </section>
      <section className="panel">
        <h2>Plan dates</h2>
        <p className="dim">Your progress is kept if you move them.</p>
        <div className="row">
          <DatePicker start={d[0]} end={d[1]} onChange={(a, b) => setD([a, b])} />
          <button disabled={!okDates(d[0], d[1])} onClick={() => go({ start: d[0], end: d[1] })}>
            Save dates
          </button>
        </div>
        {!okDates(d[0], d[1]) && <p className="error">Choose at least 7 days and at most a year.</p>}
      </section>
      <section className="panel">
        <h2>Your data</h2>
        <p>
          Everything stays on this computer: in <code>data/prep.db</code>, or in the <code>prep-data</code> volume if
          you run it with Docker.
        </p>
        <a className="btn" href="/api/export.xlsx">
          Export to Excel
        </a>
      </section>
      <p role="status">{msg}</p>
    </>
  );
}
