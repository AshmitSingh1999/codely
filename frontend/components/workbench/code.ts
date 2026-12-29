import { Json } from "@/lib/api";

/** Code without spaces, to tell real changes from reformatting. */
export const bare = (code: string) => code.replace(/\s+/g, "");

/** Arguments as the input box shows them: one JSON value per line. */
export const toLines = (args: Json[]) => args.map((x) => JSON.stringify(x)).join("\n");

/** The input box as arguments, or null while it is not valid JSON. */
export function fromLines(input: string): Json[] | null {
  try {
    return input
      .split("\n")
      .filter((x) => x.trim())
      .map((x) => JSON.parse(x));
  } catch {
    return null;
  }
}
