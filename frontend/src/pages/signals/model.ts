// Pure shaping for Quality Signals: SPC series identity, the "SPC flagged N weeks before the complaint signal" lead,
// complaint-signal ordering, and the NCR Pareto (by defect, with cumulative share).
import { daysBetween, flag, isoDay } from "@/components/domain";
import { toNum } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

export interface SeriesKey { plant_id: string; line_id: string; step: string; parameter: string }

export function seriesKey(r: Row): string {
  return [str(r.plant_id), str(r.line_id), str(r.step), str(r.parameter)].join("|");
}

export function parseSeriesKey(k: string | null): SeriesKey | undefined {
  if (!k) return undefined;
  const [plant_id, line_id, step, parameter] = k.split("|");
  return plant_id && line_id && step && parameter ? { plant_id, line_id, step, parameter } : undefined;
}

/** Catalog sorted by violations (most first), then earliest first violation; the default series is the first. */
export function sortCatalog(rows: Row[]): Row[] {
  return [...rows].sort((a, b) =>
    (toNum(b.violations) ?? 0) - (toNum(a.violations) ?? 0)
    || (isoDay(a.first_violation_date) ?? "9999").localeCompare(isoDay(b.first_violation_date) ?? "9999")
    || seriesKey(a).localeCompare(seriesKey(b)));
}

export function seriesLabel(r: Row): string {
  return `${str(r.product_code) ? `${str(r.product_code)} · ` : ""}${str(r.line_id)} · ${str(r.step)} · ${str(r.parameter)}`;
}

export interface SpcPoint {
  date: string; mean?: number; cl?: number; ucl?: number; lcl?: number; lsl?: number; usl?: number;
  r1: boolean; r2: boolean; r3: boolean; any: boolean;
}

export function spcPoints(rows: Row[]): SpcPoint[] {
  return rows
    .map((r) => {
      const r1 = flag(r.rule_1);
      const r2 = flag(r.rule_2);
      const r3 = flag(r.rule_3);
      return {
        date: isoDay(r.sample_date) ?? "", mean: toNum(r.mean_value), cl: toNum(r.center_line), ucl: toNum(r.ucl), lcl: toNum(r.lcl),
        lsl: toNum(r.lsl), usl: toNum(r.usl), r1, r2, r3, any: flag(r.rule_any) || r1 || r2 || r3,
      };
    })
    .filter((p) => p.date)
    .sort((a, b) => a.date.localeCompare(b.date));
}

/** First violation date of a series: the column when present, else the first point with a rule violation. */
export function firstViolation(rows: Row[], pts: SpcPoint[]): string | undefined {
  const col = rows.map((r) => isoDay(r.first_violation_date)).find(Boolean);
  return col ?? pts.find((p) => p.any)?.date;
}

export interface Lead { spcDate: string; signal: Row; signalWeek: string; days: number; weeks: number }

/**
 * The complaint signal an SPC violation preceded: same product, first_signal_week on or after the SPC date; a
 * lot-related signal wins (SPC drift implicates lots), then the earliest.
 */
export function spcLead(productCode: string, spcDate: string | undefined, signals: Row[]): Lead | undefined {
  if (!spcDate || !productCode) return undefined;
  const c = signals
    .filter((s) => str(s.product_code) === productCode)
    .map((s) => ({ s, w: isoDay(s.first_signal_week) }))
    .filter((x): x is { s: Row; w: string } => !!x.w && x.w >= spcDate)
    .sort((a, b) => Number(str(b.s.classification) === "LOT_RELATED") - Number(str(a.s.classification) === "LOT_RELATED") || a.w.localeCompare(b.w));
  const top = c[0];
  if (!top) return undefined;
  const days = daysBetween(spcDate, top.w) ?? 0;
  return { spcDate, signal: top.s, signalWeek: top.w, days, weeks: Math.floor(days / 7) };
}

/**
 * The lead the server computed for this series (GET /api/signals/spc → `lead`: one computation path). `undefined` when
 * the payload carries no `lead` key at all (then the caller may fall back to spcLead); `null` = the server found none.
 */
export function serverLead(payload: unknown, productCode: string): Lead | null | undefined {
  const o = asObject(payload);
  if (!("lead" in o)) return undefined;
  const l = asObject(o.lead);
  const spcDate = isoDay(l.first_violation_date);
  const signalWeek = isoDay(l.first_signal_week);
  if (!spcDate || !signalWeek) return null;
  const days = toNum(l.lead_days) ?? daysBetween(spcDate, signalWeek) ?? 0;
  return {
    spcDate, signalWeek, days, weeks: Math.floor(days / 7),
    signal: { product_code: productCode, failure_mode_code: l.failure_mode_code, classification: l.classification },
  };
}

/** Signal rows first (strongest z), then the rest. */
export function sortSignals(rows: Row[]): Row[] {
  return [...rows].sort((a, b) => Number(flag(b.signal)) - Number(flag(a.signal)) || (toNum(b.z_score) ?? 0) - (toNum(a.z_score) ?? 0));
}

export interface ParetoBar { defect: string; ncrs: number; qty: number; cumShare: number }

export function pareto(rows: Row[]): ParetoBar[] {
  const by = new Map<string, { ncrs: number; qty: number }>();
  rows.forEach((r) => {
    const d = str(r.defect_code);
    if (!d) return;
    const cur = by.get(d) ?? { ncrs: 0, qty: 0 };
    cur.ncrs += toNum(r.ncr_count) ?? 0;
    cur.qty += toNum(r.qty_affected) ?? 0;
    by.set(d, cur);
  });
  const bars = Array.from(by.entries()).map(([defect, v]) => ({ defect, ...v, cumShare: 0 })).sort((a, b) => b.ncrs - a.ncrs || a.defect.localeCompare(b.defect));
  const total = bars.reduce((s, b) => s + b.ncrs, 0);
  let run = 0;
  bars.forEach((b) => {
    run += b.ncrs;
    b.cumShare = total ? run / total : 0;
  });
  return bars;
}
