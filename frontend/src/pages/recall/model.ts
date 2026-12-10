// Pure shaping for Recall Impact: recall detail (QMS scope vs genealogy scope), simulator input + response, and the
// investigation record (scope snapshot, signatures, the two-person rule).
import { flag, parseJson, rowsOf, splitList } from "@/components/domain";
import { toNum } from "@/lib/format";
import { asObject, pick, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

export interface RecallDetail {
  summary: Row;
  scope: Row[];
  byStatus: unknown;
  byCountry: unknown;
  byCustomer: Row[];
  devices: Row[];
  devicesTotal: number | undefined;
}

export function asDetail(d: unknown): RecallDetail {
  const o = asObject(d);
  return {
    summary: asObject(o.summary),
    scope: rowsOf(o.scope).sort((a, b) => Number(str(b.scope_gap) === "MISSED_BY_QMS") - Number(str(a.scope_gap) === "MISSED_BY_QMS") || str(a.lot_id).localeCompare(str(b.lot_id))),
    byStatus: o.by_status,
    byCountry: o.by_country,
    byCustomer: rowsOf(o.by_customer),
    devices: rowsOf(o.devices),
    devicesTotal: toNum(o.devices_total),
  };
}

export function missedLots(scope: Row[]): Row[] {
  return scope.filter((r) => str(r.scope_gap).toUpperCase() === "MISSED_BY_QMS");
}

export function overScoped(scope: Row[]): Row[] {
  return scope.filter((r) => str(r.scope_gap).toUpperCase() === "OVER_SCOPED");
}

/** "CL-24117, TI-5531\nBP-26-0031" → ["CL-24117", "TI-5531", "BP-26-0031"] (deduped, order kept, ≤ 50). */
export function parseLots(text: string): string[] {
  const out: string[] = [];
  text.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean).forEach((s) => {
    if (!out.includes(s)) out.push(s);
  });
  return out.slice(0, 50);
}

export interface SimResult {
  triggerLots: string[];
  finishedLots: string[];
  units: number | undefined;
  byStatus: unknown;
  byCountry: unknown;
  customers: number | undefined;
  patients: number | undefined;
  complaints: number | undefined;
  devices: Row[];
  computeMs: number | undefined;
  raw: Row;
}

export function asSim(d: unknown): SimResult {
  const o = asObject(d);
  const fl = Array.isArray(o.finished_lots)
    ? (o.finished_lots as unknown[]).map((x) => (typeof x === "string" ? x : str(asObject(x).lot_id, str(asObject(x).finished_lot_id)))).filter(Boolean)
    : splitList(o.finished_lots);
  return {
    triggerLots: splitList(o.trigger_lots),
    finishedLots: fl,
    units: toNum(o.units),
    byStatus: o.by_status,
    byCountry: o.by_country,
    customers: toNum(o.customers),
    patients: toNum(o.patients),
    complaints: toNum(o.complaints),
    devices: rowsOf(o.devices),
    computeMs: toNum(o.compute_ms),
    raw: o,
  };
}

export interface Investigation {
  id: string;
  title: string;
  triggerLots: string[];
  hazardClass: string;
  rationale: string;
  status: string;
  scope: Row;
  scopeHash: string;
  createdBy: string;
  createdAt: string;
  version: number | undefined;
  signatures: Row[];
  devices: Row[];
  deviceCount: number | undefined;
  /** Live re-computation of the scope vs the snapshot (`drift` on the detail payload). */
  drift: { checked: boolean; drifted: boolean; currentUnits: number | undefined; currentHash: string };
}

/** GET /api/recall/investigations/{id}: `{investigation, signatures, devices?}` or a flat record with `signatures`. */
export function asInvestigation(d: unknown): Investigation {
  const o = asObject(d);
  const inv = Object.keys(asObject(o.investigation)).length ? asObject(o.investigation) : o;
  const scope = asObject(parseJson(inv.scope) ?? parseJson(o.scope));
  return {
    id: str(pick(inv, "investigation_id", "id")),
    title: str(inv.title),
    triggerLots: splitList(inv.trigger_lot_ids),
    hazardClass: str(inv.hazard_class),
    rationale: str(inv.rationale),
    status: str(inv.status),
    scope,
    scopeHash: str(inv.scope_hash),
    createdBy: str(inv.created_by),
    createdAt: str(inv.created_at),
    version: toNum(inv.version),
    signatures: rowsOf(o.signatures ?? inv.signatures).sort((a, b) => str(a.signed_at).localeCompare(str(b.signed_at))),
    devices: rowsOf(o.devices ?? inv.devices),
    deviceCount: toNum(o.device_count),
    drift: {
      checked: flag(asObject(o.drift).checked), drifted: flag(asObject(o.drift).drifted),
      currentUnits: toNum(asObject(o.drift).current_units), currentHash: str(asObject(o.drift).current_scope_hash),
    },
  };
}

/** Id of a created investigation from the POST response (flat or nested). */
export function createdId(d: unknown): string {
  const o = asObject(d);
  return str(pick(o, "investigation_id", "id") ?? pick(asObject(o.investigation), "investigation_id", "id"));
}

export function isApproved(inv: Investigation): boolean {
  return inv.status.toUpperCase() === "APPROVED" || inv.signatures.some((s) => str(s.meaning).toUpperCase() === "APPROVED");
}

/** Two-person rule: the approver must not be the creator (case-insensitive email compare). */
export function isCreator(inv: Investigation, email: string): boolean {
  return !!email && inv.createdBy.trim().toLowerCase() === email.trim().toLowerCase();
}

export function scopeUnits(scope: Row): number | undefined {
  return toNum(scope.units) ?? toNum(scope.affected_units);
}

export function inQms(r: Row): boolean {
  return flag(r.in_qms_scope);
}
