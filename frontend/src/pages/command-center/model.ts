// Pure shaping for the Quality Command Center (GET /api/overview). Everything tolerates missing fields.
import { PRODUCT_ORDER, flag, isoDay, rowsOf } from "@/components/domain";
import { toNum } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

export interface Overview {
  kpis: Row;
  monthly: Row[];
  signals: Row[];
  recalls: Row[];
  market: Row[];
  suppliers: Row[];
}

export function asOverview(d: unknown): Overview {
  const o = asObject(d);
  return {
    kpis: asObject(o.kpis),
    monthly: rowsOf(o.monthly),
    signals: rowsOf(o.signals),
    recalls: rowsOf(o.recalls),
    market: rowsOf(o.market),
    suppliers: rowsOf(o.suppliers),
  };
}

export type Metric = "complaints_per_1k_installed" | "first_pass_yield";

/** Products present in the monthly rows, in CONTRACT §3 order (unknown codes appended). */
export function productsOf(rows: Row[]): string[] {
  const seen = Array.from(new Set(rows.map((r) => str(r.product_code)).filter(Boolean)));
  const known = (PRODUCT_ORDER as readonly string[]).filter((p) => seen.includes(p));
  return [...known, ...seen.filter((p) => !known.includes(p)).sort()];
}

/** Month-of the envelope's as_of ("2026-12-01") — that month is still open and is not plotted. */
export function openMonth(asOf: unknown): string | undefined {
  const d = isoDay(asOf);
  return d ? `${d.slice(0, 7)}-01` : undefined;
}

/** Pivot monthly rows → [{month, <product>: value}] sorted by month; drops the still-open month. */
export function pivot(rows: Row[], metric: Metric, open?: string): Row[] {
  const by = new Map<string, Row>();
  rows.forEach((r) => {
    const m = isoDay(r.month);
    const p = str(r.product_code);
    const v = toNum(r[metric]);
    if (!m || !p || v === undefined) return;
    if (open && m >= open) return;
    const row = by.get(m) ?? { month: m };
    row[p] = metric === "first_pass_yield" && v > 1.000001 ? v / 100 : v;
    by.set(m, row);
  });
  return Array.from(by.values()).sort((a, b) => String(a.month).localeCompare(String(b.month)));
}

/** Recalls with a scope gap first (the story), then by initiated date (newest first). */
export function sortRecalls(rows: Row[]): Row[] {
  return [...rows].sort((a, b) => (toNum(b.missed_lots) ?? 0) - (toNum(a.missed_lots) ?? 0) || str(b.initiated_date).localeCompare(str(a.initiated_date)));
}

/** Active signal rows (signal flag true, or any row when the server already filtered), strongest z first. */
export function activeSignals(rows: Row[]): Row[] {
  const flagged = rows.filter((r) => r.signal === undefined || flag(r.signal));
  return flagged.sort((a, b) => (toNum(b.z_score) ?? 0) - (toNum(a.z_score) ?? 0));
}

/** Market rows by units in market (descending). */
export function sortMarket(rows: Row[]): Row[] {
  return [...rows].sort((a, b) => (toNum(b.units_in_market) ?? 0) - (toNum(a.units_in_market) ?? 0));
}
