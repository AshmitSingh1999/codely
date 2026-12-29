import { NextRequest, NextResponse } from "next/server";

/** Answer only on this computer's own names. Without this, a website could point its domain at 127.0.0.1 and read your data. */
export function proxy(req: NextRequest) {
  const host = (req.headers.get("host") ?? "").replace(/:\d+$/, "");
  return ["localhost", "127.0.0.1"].includes(host)
    ? NextResponse.next()
    : new NextResponse("This app only answers on localhost.", { status: 403 });
}
