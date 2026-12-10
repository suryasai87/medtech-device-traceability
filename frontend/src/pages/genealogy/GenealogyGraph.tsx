// The genealogy canvas (lazy chunk with @xyflow/react): layered columns from layout.ts, one card per lot with its
// type, material and quality badges; the centred lot ringed. Click a lot to re-centre the graph on it. Wheel / pinch
// zoom, pan and fit come from xyflow; ?shot=1 renders static edges.
import { Background, Controls, Handle, Position, ReactFlow, ReactFlowProvider, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { memo, useMemo } from "react";
import { chartColors } from "@/components/domain";
import { cx } from "@/components/ui";
import { isStillMode } from "@/lib/renderMode";
import { useTheme } from "@/lib/theme";
import { NODE_W, typeLabel, type GEdge, type GNode } from "./layout";

interface NodeData extends Record<string, unknown> { n: GNode; center: boolean; accent: string }

const BADGE_CLS: Record<string, string> = {
  danger: "border-destructive/50 bg-destructive/15 text-destructive",
  warning: "border-warning/50 bg-warning/15 text-warning",
  info: "border-info/50 bg-info/15 text-info",
};

const LotNodeView = memo(function LotNodeView({ data }: NodeProps<Node<NodeData>>) {
  const { n, center, accent } = data;
  if (n.more) {
    return (
      <div data-testid={`gnode-${n.id}`} className="rounded-lg border border-dashed border-border bg-card/80 px-2 py-2 text-center text-ui-xs text-muted-foreground" style={{ width: NODE_W }}>
        <Handle type="target" position={Position.Left} style={{ opacity: 0 }} />
        + {n.more} more lots (see the table)
        <Handle type="source" position={Position.Right} style={{ opacity: 0 }} />
      </div>
    );
  }
  return (
    <div data-testid={`gnode-${n.id}`} data-center={center ? "1" : "0"} title={`${n.id} — click to centre the graph on this lot`}
      className={cx("cursor-pointer rounded-lg border bg-card/95 px-2 py-1.5 text-left shadow-sm", center ? "border-primary ring-2 ring-primary/60" : "border-border hover:border-primary/60")}
      style={{ width: NODE_W, borderLeft: `4px solid ${accent}` }}>
      <Handle type="target" position={Position.Left} style={{ opacity: 0, width: 4, height: 4 }} />
      <div className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
        <span className="truncate">{typeLabel(n.type)}</span>
        {n.product && <span className="num ml-auto normal-case tracking-normal">{n.product}</span>}
      </div>
      <div className="num truncate text-[12.5px] font-semibold leading-tight">{n.id}</div>
      <div className="truncate text-[10.5px] text-muted-foreground">{n.supplier || n.desc || n.material}</div>
      {n.badges.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">
          {n.badges.map((b) => (
            <span key={b.key} data-testid={`badge-${b.key}`} className={cx("rounded border px-1 text-[9.5px] font-bold leading-[14px]", BADGE_CLS[b.tone])}>{b.label}</span>
          ))}
        </div>
      )}
      <Handle type="source" position={Position.Right} style={{ opacity: 0, width: 4, height: 4 }} />
    </div>
  );
});

const nodeTypes = { lot: LotNodeView };

export default function GenealogyGraph({ nodes, edges, center, onPick, height = 560 }: {
  nodes: GNode[]; edges: GEdge[]; center: string; onPick: (id: string) => void; height?: number;
}) {
  const still = isStillMode();
  const { theme } = useTheme();
  const rfNodes = useMemo<Node<NodeData>[]>(() => {
    const cc = chartColors(theme);
    const accent = (t: string) => (t === "ROH" ? cc.series[2] : t === "HALB" ? cc.series[0] : cc.series[1]);
    return nodes.map((n) => ({
      id: n.id, type: "lot", position: { x: n.x, y: n.y }, draggable: false, connectable: false,
      data: { n, center: n.id === center, accent: accent(n.type) },
    }));
  }, [nodes, center, theme]);
  const rfEdges = useMemo<Edge[]>(() => edges.map((e) => {
    const hot = e.source === center || e.target === center;
    return {
      id: e.id, source: e.source, target: e.target, type: "default", animated: hot && !still,
      style: { stroke: hot ? "hsl(var(--primary))" : "hsl(var(--muted-foreground))", strokeWidth: hot ? 2 : 1.25, strokeOpacity: hot ? 0.95 : 0.55 },
    };
  }), [edges, center, still]);
  return (
    <div style={{ height }} className="dt-stage overflow-hidden rounded-xl border border-border" data-testid="genealogy-graph" data-nodes={nodes.length} data-edges={edges.length}>
      <ReactFlowProvider>
        <ReactFlow key={center} nodes={rfNodes} edges={rfEdges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.08 }} minZoom={0.1} maxZoom={2}
          nodesDraggable={false} nodesConnectable={false} elementsSelectable proOptions={{ hideAttribution: true }} style={{ background: "transparent" }}
          onNodeClick={(_, node) => {
            if (!node.id.startsWith("more:")) onPick(node.id);
          }} colorMode={theme === "light" ? "light" : "dark"}>
          <Background gap={24} size={1} color="hsl(var(--stage-grid))" bgColor="hsl(var(--stage-bg))" />
          <Controls showInteractive={false} position="bottom-right" />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}
