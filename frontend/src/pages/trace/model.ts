// Pure shaping for Device Trace (GET /api/trace/search, GET /api/trace/device/{serial}).
import { flag, parseDrivers, rowsOf, splitList } from "@/components/domain";
import { toNum } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

/** A GS1 UDI string: "(01)<GTIN-14>…" (human-readable) or "01<GTIN-14>…" with more AIs (element string). */
export function isUdi(q: string): boolean {
  const s = q.trim();
  return /^\(01\)\d{14}/.test(s) || /^01\d{14}(1[01]|17|10|21)/.test(s) || /^\]d2/.test(s);
}

/** The serial (AI 21) of a human-readable GS1 UDI, if present. */
export function udiSerial(q: string): string | undefined {
  const m = /\(21\)([^()]+)/.exec(q.trim());
  return m ? m[1].trim() : undefined;
}

export interface DeviceTrace {
  device: Row;
  risk: Row | null;
  lot: Row;
  upstream: Row[];
  complaints: Row[];
  alerts: Row[];
  health: Row[];
  recalls: Row[];
  timeline: Row[];
  lookupMs: number | undefined;
}

export function asTrace(d: unknown): DeviceTrace {
  const o = asObject(d);
  const risk = asObject(o.risk);
  return {
    device: asObject(o.device),
    risk: Object.keys(risk).length ? risk : null,
    lot: asObject(o.lot),
    upstream: rowsOf(o.upstream),
    complaints: rowsOf(o.complaints),
    alerts: rowsOf(o.alerts),
    health: rowsOf(o.health).sort((a, b) => str(a.day).localeCompare(str(b.day))),
    recalls: rowsOf(o.recalls),
    timeline: rowsOf(o.timeline).sort((a, b) => str(a.ts).localeCompare(str(b.ts))),
    lookupMs: toNum(o.lookup_ms),
  };
}

// ── upstream genealogy (lot_closure rows → tree under the finished lot) ─────────────────────────────────────────
export interface LotNode {
  id: string;
  material: string;
  type: string;
  supplier: string;
  supplierName: string;
  coa: string;
  depth: number;
  children: LotNode[];
}

/**
 * lot_closure rows (downstream = the finished lot) → a tree. A row's parent is the next lot on its `path`
 * ("CL-24117>BP-26-0031>FL-…": CL-24117 went into BP-26-0031); rows without a path hang off the root by depth.
 */
export function upstreamTree(rows: Row[], rootLot: string): LotNode {
  const root: LotNode = { id: rootLot, material: "", type: "FERT", supplier: "", supplierName: "", coa: "", depth: 0, children: [] };
  const nodes = new Map<string, LotNode>([[rootLot, root]]);
  const parentOf = new Map<string, string>();
  const ups = rows
    .filter((r) => str(r.upstream_lot_id) && str(r.upstream_lot_id) !== rootLot && (toNum(r.depth) ?? 1) > 0)
    .sort((a, b) => (toNum(a.depth) ?? 0) - (toNum(b.depth) ?? 0) || str(a.upstream_lot_id).localeCompare(str(b.upstream_lot_id)));
  ups.forEach((r) => {
    const id = str(r.upstream_lot_id);
    if (nodes.has(id)) return;
    nodes.set(id, {
      id, material: str(r.upstream_material_id), type: str(r.upstream_material_type), supplier: str(r.upstream_supplier_id),
      supplierName: str(r.supplier_name), coa: str(r.coa_status), depth: toNum(r.depth) ?? 1, children: [],
    });
    const path = str(r.path).split(">").map((s) => s.trim()).filter(Boolean);
    const i = path.indexOf(id);
    parentOf.set(id, i >= 0 && path[i + 1] ? path[i + 1] : rootLot);
  });
  ups.forEach((r) => {
    const id = str(r.upstream_lot_id);
    const node = nodes.get(id);
    const parent = nodes.get(parentOf.get(id) ?? rootLot) ?? root;
    if (node && parent !== node && !parent.children.includes(node)) parent.children.push(node);
  });
  return root;
}

export function countTree(n: LotNode): number {
  return n.children.reduce((s, c) => s + 1 + countTree(c), 0);
}

// ── timeline kinds ──────────────────────────────────────────────────────────────────────────────────────────────
export type Kind = "mfg" | "test" | "ship" | "install" | "implant" | "telemetry" | "alert" | "complaint" | "recall" | "capa" | "firmware" | "return" | "risk" | "other";

export function kindOf(v: unknown): Kind {
  const k = str(v).toLowerCase();
  if (/recall|fsn|field.?action|field.?safety/.test(k)) return "recall";
  if (/complaint|case/.test(k)) return "complaint";
  if (/alert|alarm/.test(k)) return "alert";
  if (/risk|predict/.test(k)) return "risk";
  if (/telemetry|enrol|monitor/.test(k)) return "telemetry";
  if (/test/.test(k)) return "test";
  if (/mfg|manufactur|build|built|produc/.test(k)) return "mfg";
  if (/ship|deliver/.test(k)) return "ship";
  if (/implant/.test(k)) return "implant";
  if (/install/.test(k)) return "install";
  if (/capa/.test(k)) return "capa";
  if (/firmware|ota/.test(k)) return "firmware";
  if (/return|scrap/.test(k)) return "return";
  return "other";
}

// ── health metrics ──────────────────────────────────────────────────────────────────────────────────────────────
export const HEALTH_METRICS: { key: string; label: string; unit: string; digits: number }[] = [
  { key: "battery_v_min", label: "Battery voltage under load (daily min)", unit: "V", digits: 2 },
  { key: "battery_v_avg", label: "Battery voltage (daily avg)", unit: "V", digits: 2 },
  { key: "runtime_on_battery_min_avg", label: "Runtime on battery (daily avg)", unit: "min", digits: 0 },
  { key: "battery_soc_min", label: "Battery state of charge (daily min)", unit: "%", digits: 0 },
  { key: "temp_c_max", label: "Device temperature (daily max)", unit: "°C", digits: 1 },
  { key: "motor_current_ma_avg", label: "Motor current (daily avg)", unit: "mA", digits: 0 },
  { key: "pressure_kpa_max", label: "Line pressure (daily max)", unit: "kPa", digits: 1 },
  { key: "lead_impedance_kohm_avg", label: "Lead impedance (daily avg)", unit: "kΩ", digits: 1 },
  { key: "alarm_count", label: "Alarms per day", unit: "alarms", digits: 0 },
];

/** Metrics with at least one numeric value in the health rows (default = first: battery voltage when present). */
export function availableMetrics(rows: Row[]) {
  return HEALTH_METRICS.filter((m) => rows.some((r) => toNum(r[m.key]) !== undefined));
}

/** The battery-sag threshold the stream rule used (from the device's BATTERY_SAG alerts), if any. */
export function sagThreshold(alerts: Row[]): number | undefined {
  const a = alerts.find((x) => str(x.rule_code) === "BATTERY_SAG" && toNum(x.threshold) !== undefined);
  return a ? toNum(a.threshold) : undefined;
}

/** Recall links that were missed by the QMS-declared scope (genealogy-only): the S1 scope-gap story on one unit. */
export function missedByQms(recalls: Row[]): Row[] {
  return recalls.filter((r) => r.in_qms_scope !== undefined && r.in_qms_scope !== null && !flag(r.in_qms_scope));
}

/** Recall ids for the device: recall rows ∪ device.recall_ids. */
export function recallIds(device: Row, recalls: Row[]): string[] {
  return Array.from(new Set([...recalls.map((r) => str(r.recall_id)).filter(Boolean), ...splitList(device.recall_ids)]));
}

/** Top risk drivers of a failure_risk row. */
export const drivers = parseDrivers;
