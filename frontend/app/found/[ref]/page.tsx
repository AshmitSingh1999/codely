"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Load } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { Finding, Sources } from "../../research/page";

export default function Found() {
  const { ref } = useParams<{ ref: string }>();
  const { data: f, error } = useApi<Finding>(`/found/${ref}`);
  const [msg, setMsg] = useState("");
  if (!f) return <Load error={error} />;
  return (
    <>
      <header className="head">
        <p className="dim">From research</p>
        <h1>{f.title}</h1>
      </header>
      <p>{f.why}</p>
      <Sources f={f} />
      <div className="row">
        <button
          onClick={() =>
            call("/items/complete", "POST", { kind: "found", ref }).then(
              () => setMsg("Marked done."),
              (e) => setMsg(e.message),
            )
          }
        >
          Mark done
        </button>
        <span role="status">{msg}</span>
      </div>
    </>
  );
}
