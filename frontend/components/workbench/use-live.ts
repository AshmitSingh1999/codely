import { useEffect, useMemo, useRef, useState } from "react";
import { call, Json, Lang, Live } from "@/lib/api";
import { fromLines, toLines } from "./code";

const PAUSE = 350; // ms without typing before the code runs
const FRAME = 500; // ms per step while playing

/** Runs the code on one input after each pause, and holds the position in the recorded steps. */
export function useLive(qid: string, lang: Lang, code: string, touched: boolean, firstArgs: Json[]) {
  const [input, setInput] = useState(() => toLines(firstArgs));
  const args = useMemo(() => fromLines(input), [input]);
  const [shown, setShown] = useState<Live | null>(null); // the last run that could be drawn
  const [fresh, setFresh] = useState<Live | null>(null); // the last run, drawable or not
  const [drawing, setDrawing] = useState(false);
  const [down, setDown] = useState(""); // why the server could not answer
  const [pos, setPos] = useState<number | null>(null); // null follows the end of the run
  const [playing, setPlaying] = useState(false);
  const turn = useRef(0); // answers to older requests are ignored

  useEffect(() => {
    if (!touched || !args?.length) return;
    const me = ++turn.current;
    const id = setTimeout(async () => {
      setDrawing(true);
      try {
        const r = await call<Live>(`/questions/${qid}/live`, "POST", { language: lang, code, args });
        if (me !== turn.current) return;
        setDown("");
        setFresh({ ...r, code });
        if (r.steps.length) {
          setShown(r);
          setPos(null);
          setPlaying(false);
        }
      } catch (e) {
        if (me === turn.current) setDown((e as Error).message);
      }
      if (me === turn.current) setDrawing(false);
    }, PAUSE);
    return () => clearTimeout(id);
  }, [code, lang, args, qid, touched]);

  const steps = shown?.steps ?? [];
  const last = steps.length - 1;
  const at = Math.max(0, Math.min(pos ?? last, last));
  useEffect(() => {
    if (!playing) return;
    const id = setTimeout(() => {
      if (at >= last) setPlaying(false);
      else setPos(at + 1);
    }, FRAME);
    return () => clearTimeout(id);
  }, [playing, at, last]);

  const run = fresh?.code === code ? fresh : null; // the result for the code as it is now
  const midway = !!fresh?.error?.includes("without returning");
  return {
    input,
    setInput,
    args,
    shown,
    fresh,
    run,
    steps,
    at,
    last,
    drawing,
    down,
    playing,
    midway,
    /** The newest code does not run, so an older picture is on screen. */
    stale: !!fresh && !fresh.steps.length,
    /** The code finished and gave an answer, or crashed: it can be judged. */
    answers: !!run && run.steps.length > 0 && !midway,
    go(n: number) {
      setPlaying(false);
      setPos(Math.max(0, Math.min(last, n)));
    },
    togglePlay() {
      setPos(!playing && at >= last ? 0 : at);
      setPlaying(!playing);
    },
    watch(a: Json[]) {
      setInput(toLines(a));
      setPos(null);
    },
    clear() {
      turn.current++;
      setFresh(null);
      setShown(null);
      setDrawing(false);
    },
  };
}
export type LiveRun = ReturnType<typeof useLive>;
