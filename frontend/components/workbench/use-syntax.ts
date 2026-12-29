import { useEffect, useState } from "react";
import { call, Lang, Problem } from "@/lib/api";

const PAUSE = 150; // ms without typing before the code is checked

/** Syntax and type errors, found by the parser or compiler without Claude. `warm` also gets a Claude process ready, which costs nothing. */
export function useSyntax(lang: Lang, code: string, warm: boolean) {
  const [found, setFound] = useState<{ code: string; list: Problem[] }>({ code: "", list: [] });
  useEffect(() => {
    let live = true;
    const id = setTimeout(() => {
      call<Problem[]>("/check", "POST", { language: lang, code, warm }).then(
        (list) => {
          if (live) setFound({ code, list });
        },
        () => {}, // the live run reports a server that does not answer
      );
    }, PAUSE);
    return () => {
      live = false;
      clearTimeout(id);
    };
  }, [code, lang, warm]);
  const first: Problem | undefined = found.list[0];
  const checked = found.code === code;
  return { found, first, checked, clean: checked && (!first || !!first.calm) };
}
export type Syntax = ReturnType<typeof useSyntax>;
