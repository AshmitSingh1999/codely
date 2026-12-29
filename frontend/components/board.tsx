"use client";
import {
  addEdge,
  Background,
  Connection,
  Controls,
  Edge,
  Handle,
  MarkerType,
  MiniMap,
  Node,
  NodeProps,
  Panel,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { call, Q } from "@/lib/api";
import { Diff, Points } from "./ui";

type Group = {
  id: string;
  name: string;
  tier: string;
  spot: string;
  base: string;
  relations: { from: string; to: string; change: string }[];
  questions: Q[];
};
export type CanvasData = {
  title: string;
  groups: Group[];
  saved: { nodes: Node[]; edges: Edge[]; details?: boolean } | null;
};
// One arrangement serves both views: showing details stretches it to make room for taller, wider cards.
const GROW = { x: 1.27, y: 3.75 };
const stretch = (ns: Node[], on: boolean) =>
  ns.map((n) => ({
    ...n,
    position: {
      x: on ? n.position.x * GROW.x : n.position.x / GROW.x,
      y: on ? n.position.y * GROW.y : n.position.y / GROW.y,
    },
  }));
type QData = { q?: Q; note?: string; full?: boolean };
type TData = { text: string; pattern?: string };

function QuestionNode({ data, selected }: NodeProps<Node<QData>>) {
  const q = data.q;
  return (
    <div className={`qn ${q?.status ?? "new"}${data.full ? " full" : ""}${selected ? " sel" : ""}`}>
      <Handle type="target" position={Position.Left} />
      <strong>{q?.title ?? "Removed question"}</strong>
      <div className="meta">
        <Diff d={q?.difficulty} />
        {q?.role && <span className="pill">{q.role === "stretch" ? "Stretch" : "Must-do"}</span>}
        {data.full && q?.time && <code>{q.time}</code>}
      </div>
      {data.full && q?.card && <Points card={q.card} />}
      {data.full && !!q?.tested && <span className="small dim">Guide passed {q.tested} tests in both languages</span>}
      {data.note && <p>{data.note}</p>}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
function HeadNode({ data }: NodeProps<Node<TData>>) {
  return <div className="hn">{data.text}</div>;
}
function NoteNode({ id, data, selected }: NodeProps<Node<TData>>) {
  const { updateNodeData } = useReactFlow();
  const box = useRef<HTMLTextAreaElement>(null);
  const fresh = useRef(selected && !data.text);
  useEffect(() => {
    // The canvas hides a new node until it is measured, so focus has to wait for that.
    if (!fresh.current) return;
    const t = setTimeout(() => box.current?.focus(), 80);
    return () => clearTimeout(t);
  }, []);
  return (
    <div className={`nn${selected ? " sel" : ""}`}>
      <Handle type="target" position={Position.Left} />
      <textarea
        ref={box}
        className="nodrag nowheel"
        value={data.text}
        placeholder="Type anything"
        aria-label="Note"
        onChange={(e) => updateNodeData(id, { text: e.target.value })}
      />
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const types = { q: QuestionNode, head: HeadNode, note: NoteNode };
const edge = (source: string, target: string, label: string): Edge => ({
  id: `${source}>${target}`,
  source,
  target,
  label,
  markerEnd: { type: MarkerType.ArrowClosed },
});

function layout(groups: Group[]) {
  const nodes: Node[] = [],
    edges: Edge[] = [];
  // Several patterns: flow them into columns so a whole topic is readable at once.
  const weight = (g: Group) => g.questions.length + 1.5;
  const perCol =
    groups.length > 1 ? Math.max(8, groups.reduce((a, g) => a + weight(g), 0) / Math.min(2, groups.length)) : Infinity;
  let top = 0,
    left = 0,
    right = 0,
    used = 0;
  for (const g of groups) {
    if (!g.questions.length) continue;
    if (used && used + weight(g) / 2 > perCol) {
      left = right + 380;
      top = 0;
      used = 0;
    }
    used += weight(g);
    nodes.push({
      id: `head:${g.id}`,
      type: "head",
      position: { x: left, y: top },
      data: { text: g.name, pattern: g.id },
    });
    const kids: Record<string, string[]> = {},
      child = new Set<string>();
    for (const r of g.relations) {
      (kids[r.from] ??= []).push(r.to);
      child.add(r.to);
      edges.push(edge(r.from, r.to, r.change));
    }
    let row = 0;
    const place = (id: string, depth: number): number => {
      const ys = (kids[id] ?? []).map((k) => place(k, depth + 1));
      const y = ys.length ? (ys[0] + ys[ys.length - 1]) / 2 : row++;
      right = Math.max(right, left + depth * 500);
      nodes.push({ id, type: "q", position: { x: left + depth * 500, y: top + 60 + y * 104 }, data: {} });
      return y;
    };
    g.questions.filter((q) => !child.has(q.id)).forEach((q) => place(q.id, 0));
    top += 60 + row * 104 + 70;
  }
  return { nodes, edges };
}

function Board({ scope, id, data, onReset }: { scope: string; id: string; data: CanvasData; onReset: () => void }) {
  const [init] = useState(() => {
    const live = new Map(data.groups.flatMap((g) => g.questions.map((q) => [q.id, q] as const)));
    const b = data.saved ?? layout(data.groups),
      details = data.saved?.details ?? scope === "pattern";
    const placed = details && !data.saved?.details ? stretch(b.nodes, true) : b.nodes;
    return {
      edges: b.edges,
      details,
      nodes: placed.map((n) => (n.type === "q" ? { ...n, data: { ...n.data, q: live.get(n.id), full: details } } : n)),
    };
  });
  const [nodes, setNodes, onNodes] = useNodesState(init.nodes);
  const [edges, setEdges, onEdges] = useEdgesState(init.edges);
  const [details, setDetails] = useState(init.details);
  const [state, setState] = useState("");
  const [confirm, setConfirm] = useState(false);
  const { screenToFlowPosition, updateNodeData, fitView, setViewport, getNode } = useReactFlow();
  const path = `/canvas/${scope}/${id}`;
  const flip = () => {
    const on = !details;
    setDetails(on);
    setNodes((ns) => stretch(ns, on).map((n) => (n.type === "q" ? { ...n, data: { ...n.data, full: on } } : n)));
    setTimeout(() => fitView({ duration: 300, maxZoom: 1, minZoom: on ? 0.45 : 0.1 }), 60);
  };
  // Open with the starting question at the left, large enough to read.
  const open = () => {
    const b = init.nodes.find((x) => x.id === data.groups[0]?.base);
    if (init.details && b)
      void setViewport({
        x: 40 - b.position.x * 0.78,
        y: window.innerHeight / 2 - (b.position.y + 150) * 0.78,
        zoom: 0.78,
      });
    else jump(data.groups[0]?.id, 0);
  };
  const jump = (gid: string | undefined, duration = 400) => {
    const h = getNode(`head:${gid}`) ?? init.nodes.find((x) => x.id === `head:${gid}`);
    if (h) void setViewport({ x: 40 - h.position.x * 0.8, y: 110 - h.position.y * 0.8, zoom: 0.8 }, { duration });
  };
  const clean = JSON.stringify({
    details,
    nodes: nodes.map((n) => ({
      id: n.id,
      type: n.type,
      position: n.position,
      data: n.type === "q" ? { note: (n.data as QData).note } : n.data,
    })),
    edges: edges.map(({ id, source, target, label, markerEnd }) => ({ id, source, target, label, markerEnd })),
  });
  const saved = useRef(clean),
    latest = useRef(clean);
  useEffect(() => {
    latest.current = clean;
    if (clean === saved.current) return;
    const t = setTimeout(() => {
      setState("Saving…");
      call(path, "PUT", { data: JSON.parse(clean) }).then(
        () => {
          saved.current = clean;
          setState("Saved");
        },
        (e) => setState(`Not saved: ${e.message}`),
      );
    }, 700);
    return () => clearTimeout(t);
  }, [clean, path]);
  const skip = useRef(false);
  useEffect(() => {
    // Save the last edits when leaving the page or closing the tab.
    const flush = () => {
      if (!skip.current && latest.current !== saved.current)
        void call(path, "PUT", { data: JSON.parse(latest.current) }, true).catch(() => {});
    };
    window.addEventListener("pagehide", flush);
    return () => {
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, [path]);

  const add = useCallback(
    (x: number, y: number) =>
      setNodes((ns) => [
        ...ns.map((n) => ({ ...n, selected: false })),
        {
          id: `note:${crypto.randomUUID()}`,
          type: "note",
          position: screenToFlowPosition({ x, y }),
          data: { text: "" },
          selected: true,
        },
      ]),
    [setNodes, screenToFlowPosition],
  );
  const n = nodes.find((x) => x.selected),
    e = edges.find((x) => x.selected),
    q = n?.type === "q" ? (n.data as QData).q : undefined;
  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      onNodesChange={onNodes}
      onEdgesChange={onEdges}
      nodeTypes={types}
      forceColorMode="dark"
      onInit={open}
      minZoom={0.1}
      zoomOnDoubleClick={false}
      onConnect={(c: Connection) => setEdges((es) => addEdge(edge(c.source, c.target, ""), es))}
      onDoubleClick={(ev) => {
        if ((ev.target as HTMLElement).classList.contains("react-flow__pane")) add(ev.clientX, ev.clientY);
      }}
      deleteKeyCode={["Backspace", "Delete"]}
    >
      <Background gap={26} color="#2b2836" />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable nodeColor="#4a4558" maskColor="rgba(13,12,18,.7)" />
      <Panel position="top-left" className="bar">
        <strong>{data.title}</strong>
        {data.groups.length > 1 && (
          <select value="" aria-label="Jump to a pattern" onChange={(ev) => jump(ev.target.value)}>
            <option value="" disabled>
              Jump to a pattern
            </option>
            {data.groups
              .filter((x) => x.questions.length)
              .map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
          </select>
        )}
        <button aria-pressed={details} onClick={flip}>
          {details ? "Hide details" : "Show details"}
        </button>
        <button onClick={() => fitView({ duration: 300, maxZoom: 1 })}>Fit all</button>
        <button onClick={() => add(window.innerWidth / 2, 130)}>Add note</button>
        {confirm ? (
          <>
            <span>Discard your changes to this map?</span>
            <button
              className="danger"
              onClick={() => {
                skip.current = true;
                call(path, "DELETE").then(onReset, (x) => {
                  skip.current = false;
                  setState(x.message);
                });
              }}
            >
              Discard and reset
            </button>
            <button onClick={() => setConfirm(false)}>Keep</button>
          </>
        ) : (
          <button onClick={() => setConfirm(true)}>Reset to original</button>
        )}
        <span className="dim" role="status">
          {state}
        </span>
      </Panel>
      {(n || e) && (
        <Panel position="top-right" className="inspect">
          {q && (
            <>
              <strong>{q.title}</strong>
              {q.time && (
                <p className="meta">
                  <span>
                    Time <code>{q.time}</code>
                  </span>
                  <span>
                    Space <code>{q.space}</code>
                  </span>
                </p>
              )}
              {q.card && <Points card={q.card} />}
              <Link className="btn" href={`/questions/${q.id}`}>
                Open guide
              </Link>
              <label className="note">
                <span>My understanding</span>
                <textarea
                  rows={5}
                  value={(n!.data as QData).note ?? ""}
                  onChange={(ev) => updateNodeData(n!.id, { note: ev.target.value })}
                />
              </label>
            </>
          )}
          {n?.type === "head" && (
            <>
              <strong>{(n.data as TData).text}</strong>
              <Link className="btn" href={`/patterns/${(n.data as TData).pattern}`}>
                Open lesson
              </Link>
            </>
          )}
          {n?.type === "note" && (
            <span className="dim">Drag to move. Drag from its edge to connect it. Backspace deletes it.</span>
          )}
          {!n && e && (
            <label className="note">
              <span>What changes along this link</span>
              <input
                value={String(e.label ?? "")}
                onChange={(ev) =>
                  setEdges((es) => es.map((x) => (x.id === e.id ? { ...x, label: ev.target.value } : x)))
                }
              />
            </label>
          )}
        </Panel>
      )}
      <Panel position="bottom-center" className="legend">
        <span className="st new">Not tried</span>
        <span className="st shaky">Shaky</span>
        <span className="st learning">Learning</span>
        <span className="st solid">Solid</span>
        <span className="dim">Double-click empty space to add a note</span>
      </Panel>
    </ReactFlow>
  );
}

export function BoardPage(p: Parameters<typeof Board>[0]) {
  return (
    <div className="board">
      <ReactFlowProvider>
        <Board {...p} />
      </ReactFlowProvider>
    </div>
  );
}
