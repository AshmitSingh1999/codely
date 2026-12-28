"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { BoardPage, CanvasData } from "@/components/board";
import { Load } from "@/components/ui";
import { useApi } from "@/lib/api";

function Inner({ scope, id, onReset }: { scope: string; id: string; onReset: () => void }) {
  const { data, error } = useApi<CanvasData>(`/canvas/${scope}/${id}`);
  return data ? <BoardPage scope={scope} id={id} data={data} onReset={onReset} /> : <Load error={error} />;
}
export default function CanvasPage() {
  const { scope, ref } = useParams<{ scope: string; ref: string }>();
  const [v, setV] = useState(0);
  return <Inner key={`${scope}/${ref}/${v}`} scope={scope} id={ref} onReset={() => setV(v + 1)} />;
}
