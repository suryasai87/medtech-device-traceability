// Lineage canvas (lazy chunk with @xyflow/react): upstream ← selected table → downstream, animated edges, pan / zoom /
// fit. Positions come from layoutLineage, so the picture is deterministic.
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useReducedMotion } from "framer-motion";
import { memo, useMemo } from "react";
import { NODE_H, NODE_W, layerOf, layoutLineage, type LineageGraph } from "./lineage";

const HUE: Record<string, string> = {
  bronze: "hsl(var(--db-orange))", silver: "hsl(var(--azure))", gold: "hsl(var(--warning))", gov: "hsl(var(--db-teal))",
  ml: "hsl(var(--success))", lakebase: "hsl(var(--db-teal))", landing: "hsl(var(--muted-foreground))", other: "hsl(var(--border))",
};

type LNode = Node<{ label: string; id: string; kind: string; center: boolean; layer: string }, "lineage">;

const LineageNodeView = memo(function LineageNodeView({ data }: NodeProps<LNode>) {
  const c = HUE[data.layer] ?? HUE.other;
  return (
    <div data-testid={`lineage-node-${data.id}`} title={data.id}
      className="glass flex h-full w-full flex-col justify-center rounded-lg px-2.5"
      style={{ borderLeft: `4px solid ${c}`, boxShadow: data.center ? `0 0 0 2px hsl(var(--primary))` : undefined }}>
      <Handle type="target" position={Position.Left} className="!h-1.5 !w-1.5 !border-0 !bg-transparent" isConnectable={false} />
      <div className="num truncate text-[11.5px] font-semibold text-foreground">{data.label}</div>
      <div className="truncate text-[10px] uppercase tracking-wide text-muted-foreground">{data.kind || data.layer}</div>
      <Handle type="source" position={Position.Right} className="!h-1.5 !w-1.5 !border-0 !bg-transparent" isConnectable={false} />
    </div>
  );
});

const nodeTypes = { lineage: LineageNodeView };

function Canvas({ graph, dark }: { graph: LineageGraph; dark: boolean }) {
  const still = !!useReducedMotion();
  const { nodes, edges } = useMemo(() => {
    const pos = layoutLineage(graph);
    const nodes: LNode[] = graph.nodes.map((n) => ({
      id: n.id, type: "lineage", position: pos.get(n.id) ?? { x: 0, y: 0 }, width: NODE_W, height: NODE_H,
      data: { label: n.label, id: n.id, kind: n.kind, center: n.id === graph.table, layer: layerKey(n.kind, n.id) },
      draggable: false, selectable: false, connectable: false,
    }));
    const edges: Edge[] = graph.edges.map((e, i) => ({
      id: `le-${i}`, source: e.from, target: e.to, animated: !still, type: "smoothstep",
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
      style: { stroke: "hsl(var(--primary))", strokeWidth: 1.6, opacity: 0.85 },
    }));
    return { nodes, edges };
  }, [graph, still]);
  return (
    <ReactFlow colorMode={dark ? "dark" : "light"} nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.15 }}
      nodesDraggable={false} nodesConnectable={false} elementsSelectable={false} zoomOnDoubleClick={false} minZoom={0.3} maxZoom={1.6}
      proOptions={{ hideAttribution: true }}>
      <Background gap={22} size={1} />
      <Controls showInteractive={false} position="bottom-right" />
    </ReactFlow>
  );
}

function layerKey(kind: string, id: string): string {
  const k = kind.toLowerCase();
  for (const l of ["bronze", "silver", "gold", "gov", "ml", "lakebase", "landing"]) if (k.includes(l)) return l;
  return layerOf(id);
}

export default function LineageCanvas({ graph, dark, height = 380 }: { graph: LineageGraph; dark: boolean; height?: number }) {
  return (
    <div className="w-full overflow-hidden rounded-lg border border-border bg-background/40" style={{ height }} data-testid="lineage-canvas"
      data-nodes={graph.nodes.length} data-edges={graph.edges.length}>
      <ReactFlowProvider>
        <Canvas graph={graph} dark={dark} />
      </ReactFlowProvider>
    </div>
  );
}
