import { useCallback, useEffect, useMemo, useState } from "react";
import ReactFlow, {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MiniMap,
  Position,
  ReactFlowProvider,
  useNodesState,
  useViewport,
  type Edge,
  type Node,
  type NodeProps,
} from "reactflow";
import "reactflow/dist/style.css";
import { Icon } from "../components/icons";
import { Empty, SectionTitle, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { cx } from "../lib/format";
import type { GraphResponse, GraphSet } from "../lib/types";
import { useWorkspace } from "../store/workspace";
import { notify } from "../store/ui";

type Tab = "dependency" | "api" | "database";

const TAB_LABEL: Record<Tab, string> = {
  dependency: "Dependencies",
  api: "API surface",
  database: "Data model",
};

const KIND_TONE: Record<string, string> = {
  file: "#d7f45a",
  module: "#9aa7ff",
  package: "#6ee7c7",
  table: "#9aa7ff",
  endpoint: "#d7f45a",
  external: "#f0b45a",
};

function GraphNode({ data, selected }: NodeProps<{ label: string; kind: string; meta?: string; tone: string }>) {
  return (
    <div
      className={cx(
        "min-w-[128px] max-w-[190px] border bg-[#0f1217] px-2.5 py-2 transition-colors",
        selected ? "border-accent" : "border-[#2a303a]",
      )}
      style={{ borderLeft: `2px solid ${data.tone}` }}
    >
      <Handle type="target" position={Position.Left} />
      <p className="truncate font-mono text-[10.5px] text-ink">{data.label}</p>
      <p className="mt-0.5 truncate font-mono text-[8.5px] uppercase tracking-[0.08em]" style={{ color: data.tone }}>
        {data.kind}
        {data.meta ? <span className="text-faint"> · {data.meta}</span> : null}
      </p>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { nexus: GraphNode };

function layout(set: GraphSet, direction: "LR" | "TB"): { nodes: Node[]; edges: Edge[] } {
  const nodes = set.nodes.slice(0, 120);
  const ids = new Set(nodes.map((node) => node.id));
  const edges = set.edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target)).slice(0, 260);

  const incoming = new Map<string, string[]>();
  const outgoing = new Map<string, string[]>();
  for (const node of nodes) {
    incoming.set(node.id, []);
    outgoing.set(node.id, []);
  }
  for (const edge of edges) {
    incoming.get(edge.target)?.push(edge.source);
    outgoing.get(edge.source)?.push(edge.target);
  }

  const depth = new Map<string, number>();
  const queue: string[] = nodes.filter((node) => (incoming.get(node.id) ?? []).length === 0).map((node) => node.id);
  if (!queue.length && nodes.length) queue.push(nodes[0].id);
  for (const id of queue) depth.set(id, 0);
  const visited = new Set(queue);
  while (queue.length) {
    const current = queue.shift()!;
    for (const next of outgoing.get(current) ?? []) {
      if (visited.has(next)) continue;
      visited.add(next);
      depth.set(next, (depth.get(current) ?? 0) + 1);
      queue.push(next);
    }
  }
  for (const node of nodes) if (!depth.has(node.id)) depth.set(node.id, 0);

  const columns = new Map<number, string[]>();
  for (const node of nodes) {
    const level = Math.min(depth.get(node.id) ?? 0, 6);
    if (!columns.has(level)) columns.set(level, []);
    columns.get(level)!.push(node.id);
  }

  const gapX = direction === "LR" ? 230 : 190;
  const gapY = direction === "LR" ? 86 : 96;
  const positioned: Node[] = [];
  for (const [level, members] of [...columns.entries()].sort((a, b) => a[0] - b[0])) {
    members.forEach((id, index) => {
      const node = nodes.find((item) => item.id === id)!;
      const tone = KIND_TONE[node.kind] ?? "#8b93a2";
      positioned.push({
        id,
        type: "nexus",
        width: 168,
        height: 46,
        position:
          direction === "LR"
            ? { x: level * gapX, y: index * gapY }
            : { x: index * gapX, y: level * gapY },
        data: { label: node.label, kind: node.kind, meta: node.meta, tone },
      });
    });
  }

  return {
    nodes: positioned,
    edges: edges.map((edge) => ({
      id: edge.id.replace(/[^a-zA-Z0-9_-]+/g, "_"),
      source: edge.source,
      target: edge.target,
      label: edge.label || undefined,
      animated: edge.kind === "import" || edge.kind === "foreign-key",
      style: { stroke: edge.kind === "import" ? "#39414e" : "#2f3541", strokeWidth: 1 },
      data: { label: edge.label, kind: edge.kind },
    })),
  };
}

const NODE_WIDTH = 168;
const NODE_HEIGHT = 46;

/**
 * Edges are drawn from node geometry rather than React Flow's internal handle
 * measurement, which is unreliable when nodes are supplied with explicit
 * dimensions. The overlay shares the viewport transform so pan/zoom stay in sync.
 */
function EdgeOverlay({ nodes, edges }: { nodes: Node[]; edges: Edge[] }) {
  const { x, y, zoom } = useViewport();
  const positions = new Map(nodes.map((node) => [node.id, node.position]));
  return (
    <svg
      className="pointer-events-none absolute inset-0 h-full w-full"
      style={{ transform: `translate(${x}px, ${y}px) scale(${zoom})`, transformOrigin: "0 0" }}
      aria-hidden="true"
    >
      <defs>
        <marker id="nexus-arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto" markerUnits="strokeWidth">
          <path d="M0,0 L0,6 L8,3 z" fill="#4a5261" />
        </marker>
      </defs>
      {edges.map((edge) => {
        const source = positions.get(edge.source);
        const target = positions.get(edge.target);
        if (!source || !target) return null;
        const sx = source.x + NODE_WIDTH;
        const sy = source.y + NODE_HEIGHT / 2;
        const tx = target.x;
        const ty = target.y + NODE_HEIGHT / 2;
        const distance = Math.max(60, Math.abs(tx - sx) * 0.55);
        const path = `M${sx},${sy} C${sx + distance},${sy} ${tx - distance},${ty} ${tx},${ty}`;
        const label = (edge.data as { label?: string } | undefined)?.label;
        const animated = edge.animated;
        return (
          <g key={edge.id}>
            <path
              d={path}
              fill="none"
              stroke="#39414e"
              strokeWidth={1.1}
              markerEnd="url(#nexus-arrow)"
              strokeDasharray={animated ? "4 4" : undefined}
            >
              {animated && <animate attributeName="stroke-dashoffset" from="8" to="0" dur="1.2s" repeatCount="indefinite" />}
            </path>
            {label && (
              <text
                x={(sx + tx) / 2}
                y={(sy + ty) / 2 - 4}
                textAnchor="middle"
                fill="#6f7887"
                fontSize="8"
                fontFamily="JetBrains Mono, monospace"
              >
                {label}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function Canvas({
  set,
  tab,
  direction,
  onDirection,
}: {
  set: GraphSet;
  tab: Tab;
  direction: "LR" | "TB";
  onDirection: (value: "LR" | "TB") => void;
}) {
  const initial = useMemo(() => layout(set, direction), [set, direction]);
  const [nodes, , onNodesChange] = useNodesState(initial.nodes);
  const edges = initial.edges;

  if (!set.nodes.length) {
    return (
      <div className="grid h-full place-items-center p-6">
        <Empty
          icon="graph"
          title={`No ${TAB_LABEL[tab].toLowerCase()} to visualise`}
          body="This graph is derived from the stored files. Add source modules, routes or schema definitions, then re-scan."
        />
      </div>
    );
  }

  return (
    <ReactFlow
      nodes={nodes}
      edges={[]}
      onNodesChange={onNodesChange}
      nodeTypes={nodeTypes}
      fitView
      minZoom={0.25}
      maxZoom={1.8}
      proOptions={{ hideAttribution: true }}
    >
      <EdgeOverlay nodes={nodes} edges={edges} />
      <Background variant={BackgroundVariant.Lines} gap={28} size={1} color="#151920" />
      <Controls showInteractive={false} position="bottom-left" />
      <MiniMap
        pannable
        zoomable
        position="bottom-right"
        nodeColor={(node) => (node.data as { tone?: string })?.tone ?? "#3a4250"}
        maskColor="rgba(8,9,11,0.72)"
        style={{ width: 120, height: 84 }}
      />
      <div className="absolute right-3 top-3 z-10 flex items-center gap-1 border border-line bg-[#0b0d11]/90 p-1 backdrop-blur">
        {(["LR", "TB"] as const).map((option) => (
          <button
            key={option}
            onClick={() => onDirection(option)}
            className={cx("btn btn-ghost btn-xs", direction === option && "text-accent")}
            title={option === "LR" ? "Layered left to right" : "Layered top to bottom"}
          >
            {option === "LR" ? "→" : "↓"}
          </button>
        ))}
      </div>
    </ReactFlow>
  );
}

export function Architecture() {
  const { projectId, pulse } = useWorkspace();
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [tab, setTab] = useState<Tab>("dependency");
  const [direction, setDirection] = useState<"LR" | "TB">("LR");
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const data = await api.graph(projectId);
      setGraph(data);
    } catch (error) {
      notify.error("Unable to load graph", error instanceof Error ? error.message : undefined);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load, pulse]);

  const set = graph?.[tab];
  const filteredNodes = useMemo(() => {
    if (!set) return [];
    const needle = query.trim().toLowerCase();
    return needle ? set.nodes.filter((node) => `${node.label} ${node.kind}`.toLowerCase().includes(needle)) : set.nodes;
  }, [set, query]);

  return (
    <div className="mx-auto flex h-[calc(100vh-3rem)] w-full max-w-[1600px] flex-col px-4 py-4 md:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3 pb-3">
        <div>
          <p className="label">Architecture visualiser</p>
          <h1 className="mt-1.5 text-[22px] font-medium tracking-[-0.02em]">System map</h1>
        </div>
        <div className="flex items-center gap-1 border border-line p-0.5">
          {(Object.keys(TAB_LABEL) as Tab[]).map((option) => (
            <button
              key={option}
              onClick={() => setTab(option)}
              className={cx(
                "px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.1em] transition-colors",
                tab === option ? "bg-raised text-ink" : "text-faint hover:text-muted",
              )}
            >
              {TAB_LABEL[option]}
            </button>
          ))}
          <button onClick={() => void load()} className="px-2 py-1 text-faint hover:text-accent" title="Reload graph">
            <Icon name="refresh" size={11} />
          </button>
        </div>
      </div>

      <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-[minmax(0,1fr)_260px]">
        <div className="panel relative min-h-[420px] overflow-hidden">
          {loading && !graph ? (
            <div className="grid h-full place-items-center">
              <Spinner size={18} />
            </div>
          ) : set ? (
            <ReactFlowProvider>
              <Canvas key={`${tab}-${direction}-${set.nodes.length}`} set={set} tab={tab} direction={direction} onDirection={setDirection} />
            </ReactFlowProvider>
          ) : null}
          <div className="pointer-events-none absolute left-3 top-3 z-10 flex items-center gap-2 border border-line bg-[#0b0d11]/85 px-2 py-1 font-mono text-[9px] uppercase tracking-[0.1em] text-faint backdrop-blur">
            <span>{set?.nodes.length ?? 0} nodes</span>
            <span className="text-faint">/</span>
            <span>{set?.edges.length ?? 0} edges</span>
            {(set?.nodes.length ?? 0) > 120 && <span className="text-warn">· view capped at 120</span>}
          </div>
        </div>

        <aside className="panel flex min-h-0 flex-col">
          <div className="border-b border-line p-3">
            <SectionTitle kicker="Legend" title="Graph index" />
            <div className="mt-2 flex items-center gap-1.5 border border-line bg-canvas px-2 py-1">
              <Icon name="search" size={10} className="text-faint" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Filter nodes"
                className="w-full bg-transparent font-mono text-[10.5px] placeholder:text-faint focus:outline-none"
              />
            </div>
          </div>
          <div tabIndex={0} role="region" aria-label="Architecture nodes" className="scroll-area min-h-0 flex-1 p-2">
            {filteredNodes.slice(0, 90).map((node) => (
              <div key={node.id} className="flex items-center gap-2 border-b border-line-soft px-1 py-1.5 last:border-0">
                <span
                  className="h-1.5 w-1.5 shrink-0 rounded-full"
                  style={{ background: KIND_TONE[node.kind] ?? "#8b93a2" }}
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-mono text-[10.5px] text-ink">{node.label}</p>
                  <p className="truncate font-mono text-[9px] uppercase tracking-[0.08em] text-faint">{node.kind}</p>
                </div>
              </div>
            ))}
            {!filteredNodes.length && <p className="px-2 py-4 text-center text-[11px] text-faint">No nodes.</p>}
          </div>
          <div className="border-t border-line p-3">
            <p className="label mb-2">Summary</p>
            <dl className="space-y-1 font-mono text-[10px]">
              {Object.entries(set?.summary ?? {}).map(([key, value]) => (
                <div key={key} className="flex items-center justify-between">
                  <dt className="uppercase tracking-[0.08em] text-faint">{key.replace(/_/g, " ")}</dt>
                  <dd className="text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-[10px] leading-relaxed text-faint">
              Derived by parsing imports, route decorators and SQL DDL. Dynamic imports and runtime wiring are not
              represented.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
