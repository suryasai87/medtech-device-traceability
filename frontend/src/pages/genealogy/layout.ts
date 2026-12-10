// Deterministic layered layout for Lot Genealogy: GET /api/genealogy/{lot_id} nodes (lot_summary fields + signed
// depth, negative = upstream) → columns by depth (upstream left, the lot centre, downstream right); per column sorted
// by material type then lot id, capped so a high-fan-out lot (one housing lot → hundreds of finished lots) stays
// readable. Edges always flow component → assembly (left → right).
import { rowsOf } from "@/components/domain";
import { toNum } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

export type Direction = "both" | "up" | "down";

export interface GNode {
  id: string;
  depth: number;
  type: string;
  material: string;
  desc: string;
  product: string;
  supplier: string;
  badges: Badge[];
  row: Row;
  x: number;
  y: number;
  /** Summary node standing for `more` lots that were not drawn. */
  more?: number;
}
export interface GEdge { id: string; source: string; target: string; qty: number | undefined }
export interface Badge { key: string; label: string; tone: "danger" | "warning" | "info" }

export const COL_W = 260;
export const ROW_H = 74;
export const NODE_W = 214;
export const MAX_PER_COLUMN = 40;

const TYPE_ORDER = ["ROH", "HALB", "FERT"];

export function badgesOf(r: Row): Badge[] {
  const out: Badge[] = [];
  const ncr = toNum(r.ncr_count) ?? 0;
  const cmp = toNum(r.complaint_count) ?? 0;
  const batch = str(r.batch_status).toUpperCase();
  const coa = str(r.coa_status).toUpperCase();
  if (batch === "QUALITY_HOLD") out.push({ key: "hold", label: "QUALITY HOLD", tone: "warning" });
  if (batch === "BLOCKED") out.push({ key: "blocked", label: "BLOCKED", tone: "danger" });
  if (coa === "CONCESSION") out.push({ key: "coa", label: "CoA CONCESSION", tone: "warning" });
  if (coa === "FAIL") out.push({ key: "coa", label: "CoA FAIL", tone: "danger" });
  if (ncr > 0) out.push({ key: "ncr", label: `${ncr} NCR`, tone: "warning" });
  if (cmp > 0) out.push({ key: "complaints", label: `${cmp} complaint${cmp === 1 ? "" : "s"}`, tone: "danger" });
  if (str(r.recall_ids)) out.push({ key: "recall", label: "recall", tone: "danger" });
  return out;
}

export function typeLabel(t: string): string {
  return t === "ROH" ? "component" : t === "HALB" ? "sub-assembly" : t === "FERT" ? "finished lot" : t ? t.toLowerCase() : "lot";
}

export interface Graph { lot: Row; nodes: GNode[]; edges: GEdge[]; columns: number[]; hidden: number; total: number }

export function layoutGraph(data: unknown, center: string, cap: number = MAX_PER_COLUMN): Graph {
  const o = asObject(data);
  const lot = asObject(o.lot);
  const rows = rowsOf(o.nodes);
  const uniq = new Map<string, Row>();
  rows.forEach((r) => {
    const id = str(r.lot_id);
    if (id && !uniq.has(id)) uniq.set(id, r);
  });
  if (center && !uniq.has(center) && Object.keys(lot).length) uniq.set(center, { ...lot, depth: 0 });
  const all: GNode[] = Array.from(uniq.values()).map((r) => ({
    id: str(r.lot_id),
    depth: str(r.lot_id) === center ? 0 : (toNum(r.depth) ?? 0),
    type: str(r.material_type).toUpperCase(),
    material: str(r.material_id),
    desc: str(r.material_desc),
    product: str(r.product_code),
    supplier: str(r.supplier_name, str(r.supplier_id)),
    badges: badgesOf(r),
    row: r,
    x: 0,
    y: 0,
  }));
  const columns = Array.from(new Set(all.map((n) => n.depth))).sort((a, b) => a - b);
  const placed: GNode[] = [];
  let hidden = 0;
  for (const c of columns) {
    const list = all.filter((n) => n.depth === c).sort((a, b) => {
      const ta = TYPE_ORDER.indexOf(a.type);
      const tb = TYPE_ORDER.indexOf(b.type);
      // flagged lots first so a cap never hides the story
      return Number(b.badges.length > 0) - Number(a.badges.length > 0) || (ta < 0 ? 9 : ta) - (tb < 0 ? 9 : tb) || a.id.localeCompare(b.id);
    });
    const shown = list.length > cap ? list.slice(0, cap - 1) : list;
    const extra = list.length - shown.length;
    hidden += extra;
    const col = extra > 0 ? [...shown, { ...shown[0], id: `more:${c}`, more: extra, badges: [], desc: "", material: "", supplier: "", product: "", row: {} }] : shown;
    const top = -((col.length - 1) * ROW_H) / 2;
    col.forEach((n, i) => {
      n.x = c * COL_W;
      n.y = top + i * ROW_H;
      placed.push(n);
    });
  }
  const ids = new Set(placed.map((n) => n.id));
  const seen = new Set<string>();
  const edges: GEdge[] = [];
  rowsOf(o.edges).forEach((e) => {
    const s = str(e.from, str(e.component_lot_id));
    const t = str(e.to, str(e.assembly_lot_id));
    const id = `${s}->${t}`;
    if (!s || !t || seen.has(id) || !ids.has(s) || !ids.has(t)) return;
    seen.add(id);
    edges.push({ id, source: s, target: t, qty: toNum(e.qty) });
  });
  return { lot: Object.keys(lot).length ? lot : (uniq.get(center) ?? {}), nodes: placed, edges, columns, hidden, total: all.length };
}

/** Counts for the header strip. */
export function graphCounts(g: Graph) {
  const real = g.nodes.filter((n) => !n.more);
  return {
    upstream: g.nodes.filter((n) => n.depth < 0 && !n.more).length + g.nodes.filter((n) => n.depth < 0).reduce((s, n) => s + (n.more ?? 0), 0),
    downstream: g.nodes.filter((n) => n.depth > 0 && !n.more).length + g.nodes.filter((n) => n.depth > 0).reduce((s, n) => s + (n.more ?? 0), 0),
    finished: real.filter((n) => n.type === "FERT" && n.depth !== 0).length,
    flagged: real.filter((n) => n.badges.length > 0).length,
    held: real.filter((n) => str(n.row.batch_status).toUpperCase() === "QUALITY_HOLD").length,
  };
}
