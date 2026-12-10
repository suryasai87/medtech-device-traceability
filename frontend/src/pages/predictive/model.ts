// Pure shaping for Predictive Failure (GET /api/predictive/summary, GET /api/predictive/devices).
import { PRODUCT_ORDER, median, rowsOf } from "@/components/domain";
import { toNum } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

export interface Summary {
  champion: Row;
  metrics: Row[];
  importance: Row[];
  leadSummary: Row;
  leadRows: Row[];
  distribution: Row[];
}

export function asSummary(d: unknown): Summary {
  const o = asObject(d);
  const lt = o.lead_time;
  const lto = asObject(lt);
  return {
    champion: asObject(o.champion),
    metrics: rowsOf(o.metrics),
    importance: rowsOf(o.importance).sort((a, b) => (toNum(a.rank) ?? 999) - (toNum(b.rank) ?? 999) || (toNum(b.importance) ?? 0) - (toNum(a.importance) ?? 0)),
    leadSummary: asObject(lto.summary),
    leadRows: Array.isArray(lt) ? rowsOf(lt) : rowsOf(lto.rows),
    distribution: rowsOf(o.distribution),
  };
}

export type MetricKind = "roc_auc" | "pr_auc" | "precision_at_k";

export function metricKind(name: string): MetricKind | undefined {
  const n = name.toLowerCase();
  if (/roc/.test(n)) return "roc_auc";
  if (/pr_auc|average_precision|aucpr|pr-auc/.test(n)) return "pr_auc";
  if (/precision_at|precision@|p_at_/.test(n)) return "precision_at_k";
  return undefined;
}

/** "precision_at_100" → 100. */
export function kOf(name: string): string | undefined {
  const m = /(\d+)\s*$/.exec(name);
  return m ? m[1] : undefined;
}

/** Metric value for a kind + split (test by default). */
export function metric(rows: Row[], kind: MetricKind, split = "test"): { value: number | undefined; name: string } {
  const r = rows.find((x) => metricKind(str(x.metric)) === kind && str(x.split, "test").toLowerCase() === split);
  return { value: toNum(r?.value), name: str(r?.metric) };
}

export interface BandRow { product: string; HIGH: number; MEDIUM: number; LOW: number; total: number; highShare: number }

export function bandMatrix(rows: Row[]): BandRow[] {
  const by = new Map<string, BandRow>();
  rows.forEach((r) => {
    const p = str(r.product_code);
    const b = str(r.risk_band).toUpperCase();
    const n = toNum(r.devices) ?? toNum(r.count) ?? 0;
    if (!p || !["HIGH", "MEDIUM", "LOW"].includes(b)) return;
    const row = by.get(p) ?? { product: p, HIGH: 0, MEDIUM: 0, LOW: 0, total: 0, highShare: 0 };
    row[b as "HIGH" | "MEDIUM" | "LOW"] += n;
    row.total += n;
    by.set(p, row);
  });
  const out = Array.from(by.values());
  out.forEach((r) => {
    r.highShare = r.total ? r.HIGH / r.total : 0;
  });
  const idx = (p: string) => ((PRODUCT_ORDER as readonly string[]).indexOf(p) + 100) % 100;
  return out.sort((a, b) => idx(a.product) - idx(b.product) || a.product.localeCompare(b.product));
}

export interface Bin { label: string; from: number; to: number; n: number }

/** Weekly lead-time bins (days from first HIGH-risk week to the failure); the last bin is open-ended. */
export function leadBins(rows: Row[], width = 7, count = 7): Bin[] {
  const bins: Bin[] = Array.from({ length: count }, (_, i) => ({
    label: i === count - 1 ? `${i * width}+ d` : `${i * width}–${(i + 1) * width - 1} d`, from: i * width, to: i === count - 1 ? Infinity : (i + 1) * width, n: 0,
  }));
  rows.forEach((r) => {
    const d = toNum(r.lead_days);
    if (d === undefined || d < 0) return;
    const b = bins.find((x) => d >= x.from && d < x.to) ?? bins[bins.length - 1];
    b.n += 1;
  });
  return bins;
}

/** A value the server reports in percent (0–100) → share (0–1). */
function pct(v: unknown): number | undefined {
  const n = toNum(v);
  return n === undefined ? undefined : n / 100;
}

export function leadStats(summary: Row, rows: Row[]) {
  const days = rows.map((r) => toNum(r.lead_days)).filter((x): x is number => x !== undefined && x >= 0);
  const med = toNum(summary.median_lead_days) ?? toNum(summary.median_days) ?? median(days);
  const n = toNum(summary.failed_devices) ?? toNum(summary.devices) ?? toNum(summary.n) ?? days.length;
  const share7 = pct(summary.pct_lead_ge_7d) ?? toNum(summary.flagged_7d_share) ?? (days.length ? days.filter((d) => d >= 7).length / days.length : undefined);
  return {
    median: med, n, share7,
    s1Failed: toNum(summary.s1_failed), s1Median: toNum(summary.s1_median_lead_days), s1Share7: pct(summary.s1_pct_high_ge_7d),
  };
}

/** HIGH first, then by score (descending). */
export function sortDevices(rows: Row[]): Row[] {
  const rank: Record<string, number> = { HIGH: 0, MEDIUM: 1, LOW: 2 };
  return [...rows].sort((a, b) => (rank[str(a.risk_band).toUpperCase()] ?? 3) - (rank[str(b.risk_band).toUpperCase()] ?? 3) || (toNum(b.risk_score) ?? 0) - (toNum(a.risk_score) ?? 0));
}
