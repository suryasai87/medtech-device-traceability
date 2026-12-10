// Predictive Failure (CONTRACT §10): champion model card, test metrics (ROC-AUC ≥ 0.80), permutation importance,
// risk distribution by band × product, the at-risk device list (HIGH first) and S1 lead times (median ≥ 14 days).
export const summary = {
  champion: { model_name: "main.mdt_gold.device_failure_model", model_version: "3" },
  metrics: [
    { model_version: "3", split: "test", metric: "roc_auc", value: 0.874, trained_at: "2026-12-07T01:40:00Z" },
    { model_version: "3", split: "test", metric: "pr_auc", value: 0.412, trained_at: "2026-12-07T01:40:00Z" },
    { model_version: "3", split: "test", metric: "precision_at_100", value: 0.63, trained_at: "2026-12-07T01:40:00Z" },
    { model_version: "3", split: "train", metric: "roc_auc", value: 0.912, trained_at: "2026-12-07T01:40:00Z" },
    { model_version: "3", split: "train", metric: "pr_auc", value: 0.47, trained_at: "2026-12-07T01:40:00Z" },
    { model_version: "3", split: "test", metric: "positives", value: 214, trained_at: "2026-12-07T01:40:00Z" },
  ],
  importance: [
    { model_version: "3", feature: "battery_v_min_slope_28d", importance: 0.142, rank: 1 },
    { model_version: "3", feature: "bat_alarm_count_7d", importance: 0.098, rank: 2 },
    { model_version: "3", feature: "runtime_on_battery_min_avg_7d", importance: 0.071, rank: 3 },
    { model_version: "3", feature: "lot_complaints_per_1k", importance: 0.044, rank: 4 },
    { model_version: "3", feature: "lead_off_alarm_count_7d", importance: 0.031, rank: 5 },
    { model_version: "3", feature: "device_age_days", importance: 0.018, rank: 6 },
    { model_version: "3", feature: "supplier_coa_concession", importance: 0.009, rank: 7 },
  ],
  distribution: [
    { risk_band: "HIGH", product_code: "IP400", devices: 121 }, { risk_band: "MEDIUM", product_code: "IP400", devices: 310 }, { risk_band: "LOW", product_code: "IP400", devices: 1969 },
    { risk_band: "HIGH", product_code: "VT3", devices: 9 }, { risk_band: "MEDIUM", product_code: "VT3", devices: 31 }, { risk_band: "LOW", product_code: "VT3", devices: 560 },
    { risk_band: "HIGH", product_code: "PP20", devices: 6 }, { risk_band: "MEDIUM", product_code: "PP20", devices: 88 }, { risk_band: "LOW", product_code: "PP20", devices: 1406 },
    { risk_band: "HIGH", product_code: "CM7", devices: 12 }, { risk_band: "MEDIUM", product_code: "CM7", devices: 201 }, { risk_band: "LOW", product_code: "CM7", devices: 1287 },
  ],
  lead_time: {
    summary: { failed_devices: 96, with_lead: 90, median_lead_days: 21, pct_lead_ge_7d: 73.0, pct_lead_ge_14d: 61.5, s1_failed: 61, s1_median_lead_days: 24, s1_pct_high_ge_7d: 78.7 },
    rows: [3, 5, 9, 11, 12, 14, 14, 16, 18, 19, 20, 21, 21, 21, 22, 24, 25, 27, 28, 30, 33, 35, 38, 41].map((d, i) => ({
      serial_number: `IP400-2601${41 + (i % 9)}-${String(100 + i).padStart(4, "0")}`, product_code: "IP400", finished_lot_id: `FL-IP400-26-01${41 + (i % 9)}`,
      first_high_risk_week: "2026-10-18", failure_date: "2026-11-08", lead_days: d, s1_affected: true,
    })),
  },
};

export const devices = [
  { serial_number: "IP400-260143-0042", product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", country_code: "DE", risk_score: 0.91, risk_band: "HIGH", top_drivers: JSON.stringify([{ feature: "battery_v_min_slope_28d", value: -0.052, direction: "up" }, { feature: "bat_alarm_count_7d", value: 6, direction: "up" }]), week_end: "2026-12-06", model_name: "main.mdt_gold.device_failure_model", model_version: "3", scored_at: "2026-12-07T02:10:00Z", has_failed: false, first_high_risk_week: "2026-11-15" },
  { serial_number: "IP400-260146-0118", product_code: "IP400", finished_lot_id: "FL-IP400-26-0146", country_code: "US", risk_score: 0.88, risk_band: "HIGH", top_drivers: JSON.stringify([{ feature: "runtime_on_battery_min_avg_7d", value: 151, direction: "down" }]), week_end: "2026-12-06", model_name: "main.mdt_gold.device_failure_model", model_version: "3", scored_at: "2026-12-07T02:10:00Z", has_failed: true, first_high_risk_week: "2026-11-01" },
  { serial_number: "CM7-260080-0311", product_code: "CM7", finished_lot_id: "FL-CM7-26-0080", country_code: "GB", risk_score: 0.52, risk_band: "MEDIUM", top_drivers: "[]", week_end: "2026-12-06", model_name: "main.mdt_gold.device_failure_model", model_version: "3", scored_at: "2026-12-07T02:10:00Z", has_failed: false, first_high_risk_week: null },
];
