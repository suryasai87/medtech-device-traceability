// Lineage payload (GET /api/governance/lineage?table=) → a layered graph. The endpoint answers from the Unity Catalog
// lineage API as the app service principal, or from the declared fallback; both shapes are accepted:
//   {table, upstream: [name | {name|table|full_name, type, depth}], downstream: [...]}
//   {table, nodes: [name | {id|name, type}], edges: [{from|source, to|target}]}
// Upstream nodes get negative depth (columns left of the selected table), downstream positive.
import { asArray, asObject, str } from "@/lib/safe";

export interface LineageNode { id: string; label: string; kind: string; depth: number }
export interface LineageEdge { from: string; to: string }
export interface LineageGraph {
  table: string;
  nodes: LineageNode[];
  edges: LineageEdge[];
  source: string;
  note: string;
  /** Tables the selector can offer (payload `tables` / `options`). */
  options: string[];
}

function nameOf(v: unknown): string {
  if (typeof v === "string") return v;
  const o = asObject(v);
  return str(o.full_name) || str(o.table) || str(o.name) || str(o.id) || str(o.table_name);
}

function kindOf(v: unknown): string {
  const o = asObject(v);
  return str(o.type) || str(o.kind) || str(o.table_type) || str(o.layer) || str(o.entity_type);
}

export function layerOf(name: string): string {
  const s = name.toLowerCase();
  if (/(^|\.)mdt_ops\.|serving_|lakebase/.test(s)) return "lakebase";
  for (const l of ["bronze", "silver", "gold", "gov"]) if (s.includes(`${l}_`) || s.includes(`_${l}.`) || s.includes(`.${l}`)) return l;
  if (/(^|\.)ml_|device_failure/.test(s)) return "ml";
  if (/\/volumes\/|landing/.test(s)) return "landing";
  return "other";
}

export function lineageGraph(payload: unknown, requested?: string): LineageGraph {
  const p = asObject(payload);
  const table = str(p.table) || str(p.full_name) || requested || "";
  const nodes = new Map<string, LineageNode>();
  const edges: LineageEdge[] = [];
  const seenEdge = new Set<string>();
  const addNode = (id: string, kind: string, depth: number) => {
    if (!id) return;
    const cur = nodes.get(id);
    if (!cur) nodes.set(id, { id, label: id.split(".").pop() || id, kind: kind || layerOf(id), depth });
    else if (Math.abs(depth) < Math.abs(cur.depth) || (cur.depth === 0 && id !== table)) cur.depth = depth;
  };
  const addEdge = (from: string, to: string) => {
    const k = `${from}→${to}`;
    if (!from || !to || from === to || seenEdge.has(k)) return;
    seenEdge.add(k);
    edges.push({ from, to });
  };
  if (table) addNode(table, "", 0);

  const up = asArray(p.upstream ?? p.upstreams ?? p.inputs);
  const down = asArray(p.downstream ?? p.downstreams ?? p.outputs);
  if (up.length || down.length) {
    up.forEach((u) => {
      const id = nameOf(u);
      const d = Number(asObject(u).depth ?? asObject(u).level ?? 1);
      const depth = -Math.max(1, Number.isFinite(d) ? Math.abs(d) : 1);
      addNode(id, kindOf(u), depth);
      const via = str(asObject(u).to) || str(asObject(u).child);
      addEdge(id, via && via !== id ? via : depth === -1 ? table : "");
    });
    down.forEach((u) => {
      const id = nameOf(u);
      const d = Number(asObject(u).depth ?? asObject(u).level ?? 1);
      const depth = Math.max(1, Number.isFinite(d) ? Math.abs(d) : 1);
      addNode(id, kindOf(u), depth);
      const via = str(asObject(u).from) || str(asObject(u).parent);
      addEdge(via && via !== id ? via : depth === 1 ? table : "", id);
    });
  }
  for (const e of asArray(p.edges)) {
    const o = asObject(e);
    const from = str(o.from) || str(o.source) || str(o.upstream);
    const to = str(o.to) || str(o.target) || str(o.downstream);
    if (!from || !to) continue;
    if (!nodes.has(from)) addNode(from, "", 0);
    if (!nodes.has(to)) addNode(to, "", 0);
    addEdge(from, to);
  }
  for (const n of asArray(p.nodes)) {
    const id = nameOf(n);
    if (id && !nodes.has(id)) addNode(id, kindOf(n), 0);
    else if (id && kindOf(n)) nodes.get(id)!.kind = kindOf(n);
  }

  // depth by BFS from the selected table when the payload gave a bare node/edge list
  if (table && nodes.size > 1 && [...nodes.values()].some((n) => n.id !== table && n.depth === 0)) {
    const fixed = new Set([table, ...[...nodes.values()].filter((n) => n.depth !== 0).map((n) => n.id)]);
    let frontier = [table];
    for (let d = 1; frontier.length && d <= 8; d += 1) {
      const next: string[] = [];
      for (const id of frontier) {
        for (const e of edges) {
          if (e.to === id && !fixed.has(e.from)) { nodes.get(e.from)!.depth = -d; fixed.add(e.from); next.push(e.from); }
          if (e.from === id && !fixed.has(e.to)) { nodes.get(e.to)!.depth = d; fixed.add(e.to); next.push(e.to); }
        }
      }
      frontier = next;
    }
  }

  const options = [...new Set([...asArray(p.tables ?? p.options).map(nameOf).filter(Boolean)])];
  return {
    table, nodes: [...nodes.values()], edges,
    source: str(p.source) || str(p.lineage_source) || str(p.mode),
    note: str(p.note) || str(p.reason) || str(p.detail),
    options,
  };
}

export const NODE_W = 210;
export const NODE_H = 46;
const COL = 270;
const ROW = 64;

/** Deterministic positions: one column per depth, nodes stacked and centred vertically. */
export function layoutLineage(g: LineageGraph): Map<string, { x: number; y: number }> {
  const cols = new Map<number, LineageNode[]>();
  for (const n of g.nodes) cols.set(n.depth, [...(cols.get(n.depth) ?? []), n]);
  const depths = [...cols.keys()].sort((a, b) => a - b);
  const tallest = Math.max(1, ...[...cols.values()].map((c) => c.length));
  const pos = new Map<string, { x: number; y: number }>();
  depths.forEach((d, ci) => {
    const list = cols.get(d)!.sort((a, b) => a.id.localeCompare(b.id));
    const offset = ((tallest - list.length) * ROW) / 2;
    list.forEach((n, i) => pos.set(n.id, { x: ci * COL, y: offset + i * ROW }));
  });
  return pos;
}
