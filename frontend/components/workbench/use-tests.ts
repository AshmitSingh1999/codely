import { useCallback, useEffect, useRef, useState } from "react";
import { call, Lang, Tested } from "@/lib/api";

const failed = (error: string): Tested => ({
  passed: 0,
  total: 0,
  cases: [],
  fail: null,
  error,
  line: null,
  printed: "",
});

/** Runs the tests: on request, and by itself once `ready` says the code gives an answer. A result counts only for the code it was run on. */
export function useTests(qid: string, lang: Lang, code: string, ready: boolean) {
  const [res, setRes] = useState<(Tested & { code: string }) | null>(null);
  const [testing, setTesting] = useState(false);
  const newest = useRef(code);
  useEffect(() => {
    newest.current = code;
  });

  const test = useCallback(async () => {
    setTesting(true);
    const r = await call<Tested>(`/questions/${qid}/test`, "POST", { language: lang, code }).catch((e: Error) =>
      failed(e.message),
    );
    if (newest.current === code) setRes({ ...r, code });
    setTesting(false);
  }, [code, lang, qid]);

  const current = res?.code === code ? res : null;
  const due = ready && !current && !testing;
  useEffect(() => {
    if (!due) return;
    const id = setTimeout(() => void test(), 50);
    return () => clearTimeout(id);
  }, [due, test]);

  const passed = !!current && !current.error && current.total > 0 && current.passed === current.total;
  return {
    current,
    passed,
    wrong: !!current && !passed && current.total > 0,
    testing,
    due,
    test,
    clear: () => setRes(null),
  };
}
export type TestRun = ReturnType<typeof useTests>;
