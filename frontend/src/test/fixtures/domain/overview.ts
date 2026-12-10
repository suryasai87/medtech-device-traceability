// GET /api/overview (CONTRACT §10 Command Center) — synthetic values drawn from CONTRACT §3 (S1 IP400 battery lot,
// S2 PP20 seal drift, S3 CM7 firmware 3.8.0, RCL-2026-007 with the FL-VT3-26-0018 scope gap).
const PRODUCTS: [string, string, number, number][] = [
  // code, family, installed base, baseline complaints / month
  ["IP400", "Volumetric Infusion Pump IP-400", 10400, 9],
  ["VT3", "Portable Ventilator VT-3", 1200, 2],
  ["PP20", "Insulin Patch Pump PP-20", 17800, 12],
  ["CM7", "Wearable Cardiac Monitor CM-7", 13500, 8],
  ["TK9", "Total Knee Tibial Tray TK-9", 6400, 2],
  ["SS60", "Powered Surgical Stapler SS-60", 4800, 3],
];

const MONTHS = ["2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01", "2026-05-01", "2026-06-01", "2026-07-01", "2026-08-01", "2026-09-01", "2026-10-01", "2026-11-01", "2026-12-01"];

function complaintsFor(code: string, base: number, m: string): number {
  if (code === "IP400" && m >= "2026-09-01") return base + (m === "2026-09-01" ? 9 : m === "2026-10-01" ? 31 : m === "2026-11-01" ? 44 : 12);
  if (code === "PP20" && m >= "2026-10-01") return base + (m === "2026-10-01" ? 14 : m === "2026-11-01" ? 22 : 6);
  if (code === "CM7" && m >= "2026-10-01") return base + (m === "2026-10-01" ? 26 : m === "2026-11-01" ? 30 : 4);
  return base;
}

function fpyFor(code: string, m: string): number {
  if (code === "PP20" && m >= "2026-09-01" && m <= "2026-10-01") return m === "2026-09-01" ? 0.951 : 0.938;
  return { IP400: 0.982, VT3: 0.975, PP20: 0.979, CM7: 0.985, TK9: 0.991, SS60: 0.978 }[code] ?? 0.98;
}

export const monthly = PRODUCTS.flatMap(([code, family, base, b]) => MONTHS.map((m) => {
  const complaints = complaintsFor(code, b, m);
  return {
    month: m, product_code: code, product_family: family, units_built: Math.round(base / 18), units_failed_final_test: 14,
    first_pass_yield: fpyFor(code, m), ncr_count: code === "PP20" && m >= "2026-09-01" ? 11 : 2, units_shipped: Math.round(base / 20),
    installed_base: base, complaints, complaints_per_1k_installed: Number(((1000 * complaints) / base).toFixed(3)),
    reportable_complaints: code === "IP400" && m >= "2026-10-01" ? 6 : 0, serious_injury_complaints: 0, reports_on_time_pct: 0.96,
    capa_opened: 0, capa_closed: 0, avg_capa_cycle_days: 64.5, open_field_actions: code === "IP400" && m >= "2026-11-01" ? 1 : 0,
  };
}));

export const signals = [
  { week_start: "2026-11-30", product_code: "IP400", failure_mode_code: "BATT-SHUTDOWN", observed: 14, expected: 1.2, z_score: 10.8, cusum: 31.4, signal: true, first_signal_week: "2026-09-21", lot_concentration: 0.71, top_lots: "FL-IP400-26-0143,FL-IP400-26-0146,FL-IP400-26-0141", firmware_concentration: 0.34, top_firmware: "4.3.0", classification: "LOT_RELATED" },
  { week_start: "2026-11-30", product_code: "CM7", failure_mode_code: "FW-FALSE-ALARM", observed: 9, expected: 1.1, z_score: 7.5, cusum: 22.8, signal: true, first_signal_week: "2026-09-28", lot_concentration: 0.12, top_lots: "FL-CM7-26-0077,FL-CM7-26-0080", firmware_concentration: 0.93, top_firmware: "3.8.0", classification: "FIRMWARE_RELATED" },
  { week_start: "2026-11-30", product_code: "PP20", failure_mode_code: "LEAK-SEAL", observed: 6, expected: 0.9, z_score: 5.4, cusum: 14.2, signal: true, first_signal_week: "2026-10-19", lot_concentration: 0.64, top_lots: "FL-PP20-26-0098,FL-PP20-26-0101,FL-PP20-26-0103", firmware_concentration: 0.41, top_firmware: "2.1.4", classification: "LOT_RELATED" },
];

export const recalls = [
  { recall_id: "RCL-2026-007", title: "IP-400 battery pack replacement (cell lot CL-24117)", classification: "CLASS_II", action_type: "CORRECTION", status: "OPEN", initiated_date: "2026-11-12", product_codes: "IP400", trigger_lots: "CL-24117", qms_scope_lots: 9, genealogy_scope_lots: 10, missed_lots: 1, affected_units: 1812, units_in_dc: 118, units_shipped: 214, units_installed: 1480, units_implanted: 0, customers: 163, countries: 14, country_list: "US,CA,DE,FR,GB,IE,IT,ES,NL,JP,AU,SG,KR,BR", patients: 0, complaints: 167, reportable_complaints: 12, capa_id: "CAPA-2026-031" },
  { recall_id: "FSN-2026-011", title: "CM-7 firmware 3.8.1 field safety notice (lead-off false alarms)", classification: "CLASS_II", action_type: "FSN_SOFTWARE", status: "OPEN", initiated_date: "2026-11-20", product_codes: "CM7", trigger_lots: "", qms_scope_lots: 0, genealogy_scope_lots: 0, missed_lots: 0, affected_units: 1050, units_in_dc: 0, units_shipped: 0, units_installed: 1050, units_implanted: 0, customers: 121, countries: 16, country_list: "US,CA,MX,GB,IE,DE,FR,IT,ES,NL,SE,CH,JP,AU,SG,KR", patients: 0, complaints: 61, reportable_complaints: 0, capa_id: "" },
];

export const market = [
  { country_code: "US", country_name: "United States", region: "NA", gdpr_scope: false, units_in_market: 18240, units_under_recall: 702, complaints_12m: 188, complaints_per_1k: 10.31 },
  { country_code: "DE", country_name: "Germany", region: "EU", gdpr_scope: true, units_in_market: 4410, units_under_recall: 214, complaints_12m: 52, complaints_per_1k: 11.79 },
  { country_code: "GB", country_name: "United Kingdom", region: "UK", gdpr_scope: true, units_in_market: 3320, units_under_recall: 151, complaints_12m: 37, complaints_per_1k: 11.14 },
  { country_code: "JP", country_name: "Japan", region: "APAC", gdpr_scope: false, units_in_market: 2960, units_under_recall: 120, complaints_12m: 25, complaints_per_1k: 8.45 },
  { country_code: "FR", country_name: "France", region: "EU", gdpr_scope: true, units_in_market: 2580, units_under_recall: 96, complaints_12m: 24, complaints_per_1k: 9.3 },
  { country_code: "CH", country_name: "Switzerland", region: "CH", gdpr_scope: true, units_in_market: 610, units_under_recall: 0, complaints_12m: 4, complaints_per_1k: 6.56 },
  { country_code: "BR", country_name: "Brazil", region: "LATAM", gdpr_scope: false, units_in_market: 1220, units_under_recall: 38, complaints_12m: 11, complaints_per_1k: 9.02 },
];

export const suppliers = [
  { supplier_id: "SUP-VOLT", supplier_name: "Voltacell Energy", country_code: "KR", materials: 2, lots_received: 48, coa_fail: 0, coa_concession: 0, ncr_count: 3, downstream_complaints: 171, downstream_units_under_recall: 1812, risk_tier: "HIGH" },
  { supplier_id: "SUP-ALTI", supplier_name: "Alpine Titanium", country_code: "CH", materials: 1, lots_received: 22, coa_fail: 0, coa_concession: 1, ncr_count: 1, downstream_complaints: 2, downstream_units_under_recall: 0, risk_tier: "HIGH" },
  { supplier_id: "SUP-POLY", supplier_name: "Polymer Path Materials", country_code: "IE", materials: 3, lots_received: 64, coa_fail: 1, coa_concession: 0, ncr_count: 4, downstream_complaints: 12, downstream_units_under_recall: 0, risk_tier: "MEDIUM" },
  { supplier_id: "SUP-SENS", supplier_name: "Sensora Microsystems", country_code: "DE", materials: 4, lots_received: 71, coa_fail: 0, coa_concession: 0, ncr_count: 2, downstream_complaints: 6, downstream_units_under_recall: 0, risk_tier: "LOW" },
  { supplier_id: "SUP-MOTR", supplier_name: "Motiva Drives", country_code: "JP", materials: 2, lots_received: 39, coa_fail: 0, coa_concession: 0, ncr_count: 1, downstream_complaints: 3, downstream_units_under_recall: 0, risk_tier: "LOW" },
];

export const overview = {
  kpis: {
    units_in_market: 47820, monitored_devices: 6000, complaints_12m: 612, complaints_per_1k: 12.8, reportable_12m: 19,
    open_capas: 4, open_field_actions: 2, high_risk_devices: 148, open_alerts: 37,
  },
  monthly, signals, recalls, market, suppliers,
};
