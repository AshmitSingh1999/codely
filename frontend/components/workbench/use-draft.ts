import { useCallback, useEffect, useRef, useState } from "react";
import { call, Draft, Failed, Lang } from "@/lib/api";

/** Names this page, so the server can tell its own versions from another tab's. */
const TAB = Math.random().toString(36).slice(2);

/** Saves the code as you type, and once more if you leave quickly. Never writes over newer code from another tab without asking. */
export function useDraft(qid: string, lang: Lang, code: string, initial: Draft) {
  const saved = useRef(initial.code),
    latest = useRef(code),
    force = useRef(false),
    clash = useRef(false);
  const [state, setState] = useState("");
  const [other, setOther] = useState(false);
  const seen = initial.seen,
    path = `/questions/${qid}/draft`;
  const save = useCallback(
    async (text: string) => {
      try {
        await call(path, "PUT", { language: lang, code: text, tab: TAB, seen, force: force.current });
        saved.current = text;
        force.current = false;
        setState("Saved");
      } catch (e) {
        if (e instanceof Failed && e.status === 409) {
          clash.current = true;
          setOther(true);
          setState("");
        } else setState(`Not saved: ${(e as Error).message}`);
      }
    },
    [lang, path, seen],
  );
  useEffect(() => {
    latest.current = code;
    if (code === saved.current || other) return;
    const id = setTimeout(() => void save(code), 600);
    return () => clearTimeout(id);
  }, [code, other, save]);
  useEffect(() => {
    const flush = () => {
      if (latest.current !== saved.current && !clash.current)
        void call(path, "PUT", { language: lang, code: latest.current, tab: TAB, seen }, true).catch(() => {});
    };
    window.addEventListener("pagehide", flush);
    return () => {
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, [lang, path, seen]);
  return {
    state,
    other,
    mine: () => {
      force.current = true;
      clash.current = false;
      setOther(false);
    },
  };
}
