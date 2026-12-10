// Quality Signals (CONTRACT §10): SPC catalog + points for S2 (PP20, IE1-L2, SEAL, seal_temp_c: target 182, LSL 176,
// USL 188; drift +0.15 °C/day from 2026-08-18; first Western Electric violation 2026-08-27), complaint signals
// (S1 lot-related, S2 lot-related, S3 firmware-related), NCR Pareto and supplier quality.
import { signals as latestSignals, suppliers as supplierRows } from "./overview";

export const FIRST_VIOLATION = "2026-08-27";

export const catalog = [
  { plant_id: "PLT-IE1", line_id: "IE1-L2", product_code: "PP20", step: "SEAL", parameter: "seal_temp_c", uom: "°C", points: 153, violations: 41, first_violation_date: FIRST_VIOLATION },
  { plant_id: "PLT-US1", line_id: "US1-L1", product_code: "IP400", step: "FINAL_TEST", parameter: "flow_accuracy_pct", uom: "%", points: 153, violations: 0, first_violation_date: null },
  { plant_id: "PLT-PR1", line_id: "PR1-L1", product_code: "TK9", step: "MACHINE", parameter: "surface_ra_um", uom: "µm", points: 153, violations: 2, first_violation_date: "2026-05-14" },
];

function day(i: number): string {
  return new Date(Date.UTC(2026, 5, 1 + i)).toISOString().slice(0, 10);
}

/** 153 daily points 2026-06-01 → 2026-10-31; deterministic small noise. */
export const spcPoints = Array.from({ length: 153 }, (_, i) => {
  const d = day(i);
  const drift = d >= "2026-08-18" ? (Date.parse(d) - Date.parse("2026-08-18")) / 86_400_000 * 0.15 : 0;
  const noise = (((i * 37) % 11) - 5) * 0.09;
  const mean = Number((182 + drift + noise).toFixed(3));
  const r1 = mean > 184.7 || mean < 179.3;
  const r2 = d >= FIRST_VIOLATION && d < "2026-09-05";
  const r3 = d >= "2026-09-01" && d <= "2026-09-03";
  return {
    plant_id: "PLT-IE1", line_id: "IE1-L2", product_code: "PP20", step: "SEAL", parameter: "seal_temp_c", uom: "°C", sample_date: d, n: 24,
    mean_value: mean, center_line: 182.02, sigma: 0.9, ucl: 184.72, lcl: 179.32, lsl: 176, usl: 188,
    rule_1: r1, rule_2: r2, rule_3: r3, rule_any: r1 || r2 || r3, first_violation_date: FIRST_VIOLATION,
  };
});

export const complaintSignals = [
  ...latestSignals,
  { week_start: "2026-11-30", product_code: "SS60", failure_mode_code: "MISFIRE", observed: 2, expected: 1.6, z_score: 0.3, cusum: 0.4, signal: false, first_signal_week: null, lot_concentration: 0.18, top_lots: "FL-SS60-26-0044", firmware_concentration: null, top_firmware: null, classification: "NONE" },
  { week_start: "2026-11-30", product_code: "TK9", failure_mode_code: "LOOSENING", observed: 3, expected: 1.0, z_score: 2.0, cusum: 3.1, signal: true, first_signal_week: "2026-11-16", lot_concentration: 0.21, top_lots: "FL-TK9-26-0207,FL-TK9-26-0190", firmware_concentration: null, top_firmware: null, classification: "DIFFUSE" },
];

export const complaintSeries = Array.from({ length: 20 }, (_, i) => {
  const d = new Date(Date.UTC(2026, 6, 20 + i * 7)).toISOString().slice(0, 10);
  const observed = d >= "2026-10-19" ? 3 + (i % 3) * 2 : i % 4 === 0 ? 1 : 0;
  const expected = 0.9;
  return {
    week_start: d, product_code: "PP20", failure_mode_code: "LEAK-SEAL", observed, expected, z_score: Number(((observed - expected) / Math.sqrt(expected)).toFixed(2)),
    cusum: Math.max(0, i - 12) * 1.8, signal: d >= "2026-10-19", first_signal_week: "2026-10-19", lot_concentration: 0.64,
    top_lots: "FL-PP20-26-0098,FL-PP20-26-0101", firmware_concentration: 0.41, top_firmware: "2.1.4", classification: d >= "2026-10-19" ? "LOT_RELATED" : "NONE",
  };
});

const DEFECTS: [string, number][] = [["SEAL-LEAK", 38], ["COSMETIC", 14], ["LABEL-MISPRINT", 9], ["SOLDER-BRIDGE", 7], ["DIM-OOT", 4], ["PARTICULATE", 2]];
export const ncrPareto = DEFECTS.flatMap(([defect, n]) => ["2026-09-01", "2026-10-01"].map((m, j) => ({
  month: m, plant_id: "PLT-IE1", product_code: "PP20", defect_code: defect, ncr_count: Math.round(n / 2) + j, qty_affected: n * 14,
})));

export const suppliers = supplierRows;

/** GET /api/signals/spc → {series, points, violations, lead} (app/mdt/core/signals.py; the lead is server-computed). */
export const spcPayload = {
  series: { plant_id: "PLT-IE1", line_id: "IE1-L2", step: "SEAL", parameter: "seal_temp_c", product_code: "PP20", uom: "°C", center_line: 182.02, sigma: 0.9, ucl: 184.72, lcl: 179.32, lsl: 176, usl: 188, first_violation_date: FIRST_VIOLATION, points: spcPoints.length },
  points: spcPoints,
  violations: spcPoints.filter((p) => p.rule_any).map((p) => ({ sample_date: p.sample_date, mean_value: p.mean_value, rules: ["rule_1", "rule_2", "rule_3"].filter((k) => p[k as "rule_1"]) })),
  lead: { first_violation_date: FIRST_VIOLATION, first_signal_week: "2026-10-19", failure_mode_code: "LEAK-SEAL", classification: "LOT_RELATED", lead_days: 53, lead_weeks: 7.6 },
};

/** GET /api/signals/ncr-pareto → {pareto, monthly, filters}. */
export const ncrPayload = {
  pareto: Object.values(ncrPareto.reduce<Record<string, { defect_code: string; ncr_count: number; qty_affected: number }>>((acc, r) => {
    const a = (acc[r.defect_code] ??= { defect_code: r.defect_code, ncr_count: 0, qty_affected: 0 });
    a.ncr_count += r.ncr_count;
    a.qty_affected += r.qty_affected;
    return acc;
  }, {})).sort((a, b) => b.ncr_count - a.ncr_count),
  monthly: ncrPareto,
  filters: { plant_id: "PLT-IE1", product_code: "PP20" },
};
