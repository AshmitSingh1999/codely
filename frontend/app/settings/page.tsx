"use client";
import { useState } from "react";
import { LangPicker, useSettings } from "@/components/shell";
import { day } from "@/lib/api";
export default function SettingsPage() {
  const { s, save } = useSettings();
  const [h, setH] = useState(s.hours);
  const [msg, setMsg] = useState("");
  const go = (x: Parameters<typeof save>[0]) => save(x).then(() => setMsg("Saved"), (e) => setMsg(e.message));
  return <><header className="head"><h1>Settings</h1></header>
    <section className="panel"><h2>Language</h2><p className="dim">Used for every solution, dry run, template and low-level design example.</p><LangPicker value={s.language} onPick={(language) => go({ language })} /></section>
    <section className="panel"><h2><label htmlFor="h">Hours on a normal day</label></h2><p className="dim">Used to forecast the month. Each morning you can enter that day&apos;s real hours.</p><div className="row"><input id="h" type="number" min={1} max={14} step={0.5} value={h} onChange={(e) => setH(+e.target.value)} /><button disabled={!(h >= 1 && h <= 14)} onClick={() => go({ hours: h })}>Save hours</button></div></section>
    <section className="panel"><h2>Plan dates</h2><p>{day(s.start)} to {day(s.end)}</p></section>
    <section className="panel"><h2>Your data</h2><p>Everything is in <code>data/prep.db</code> on this computer. Copy that file to back it up.</p><a className="btn" href="/api/export.xlsx">Export to Excel</a></section><p role="status">{msg}</p></>;
}
