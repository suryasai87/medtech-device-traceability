// Recall Impact (CONTRACT §10): RCL-2026-007 with the FL-VT3-26-0018 scope gap (S1), the simulator for CL-24117 / the
// S4 implant what-if TI-5531, and an investigation with its e-signature history.
import { recalls } from "./overview";

export const list = recalls;

const scopeLots = [
  ...Array.from({ length: 9 }, (_, i) => ({ lot_id: `FL-IP400-26-01${41 + i}`, product_code: "IP400", in_qms_scope: true, in_genealogy_scope: true, scope_gap: "MATCH", units: 180 + i * 3, units_in_field: 166 + i * 3 })),
  { lot_id: "FL-VT3-26-0018", product_code: "VT3", in_qms_scope: false, in_genealogy_scope: true, scope_gap: "MISSED_BY_QMS", units: 26, units_in_field: 25 },
].map((r) => ({ recall_id: "RCL-2026-007", recall_title: recalls[0].title, classification: "CLASS_II", action_type: "CORRECTION", status: "OPEN", initiated_date: "2026-11-12", trigger_lots: "CL-24117", ...r }));

/** by_country rows as app/mdt/core/recall.py counts them: (country_code, region) → units. */
const byCountry = [
  { country_code: "US", region: "NA", units: 702 },
  { country_code: "DE", region: "EU", units: 214 },
  { country_code: "GB", region: "UK", units: 151 },
  { country_code: "JP", region: "APAC", units: 120 },
  { country_code: "IE", region: "EU", units: 61 },
];

const SCOPE_HASH = "4f1c9e2ab07d5e6c3b8a9f0e1d2c3b4a5f6e7d8c9b0a1f2e3d4c5b6a7f8e9d0c";

export const detail = {
  summary: recalls[0],
  scope: scopeLots,
  by_status: [{ lifecycle_status: "IN_DC", units: 118 }, { lifecycle_status: "SHIPPED", units: 214 }, { lifecycle_status: "INSTALLED", units: 1480 }],
  by_country: byCountry,
  by_customer: [
    { customer_id: "C100318", customer_name: "Klinikum Nordhafen", country_code: "DE", units: 42 },
    { customer_id: "C100245", customer_name: "St. Brigid Regional", country_code: "NL", units: 25 },
    { customer_id: "C100012", customer_name: "Lakeshore Health IDN", country_code: "US", units: 118 },
  ],
  scope_gap: { missed_lots: ["FL-VT3-26-0018"], over_scoped_lots: [], units_missed: 26, units_in_field_missed: 25, devices_outside_qms_scope: 26 },
  devices_total: 1812,
  patients: 0,
  devices: [
    { recall_id: "RCL-2026-007", serial_number: "IP400-260143-0042", product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", lifecycle_status: "INSTALLED", customer_id: "C100318", customer_name: "Klinikum Nordhafen", country_code: "DE", region: "EU", install_account_id: "001DE0000318", patient_token: null, complaint_count: 1, in_qms_scope: true, scope_basis: "GENEALOGY" },
    { recall_id: "RCL-2026-007", serial_number: "VT3-260018-0007", product_code: "VT3", finished_lot_id: "FL-VT3-26-0018", lifecycle_status: "INSTALLED", customer_id: "C100245", customer_name: "St. Brigid Regional", country_code: "NL", region: "EU", install_account_id: "001IE0000245", patient_token: null, complaint_count: 0, in_qms_scope: false, scope_basis: "GENEALOGY" },
  ],
};

/** POST /api/recall/simulate → app/mdt/core/recall.py aggregate(): finished_lots are {lot_id, product_code, units}. */
export const simulateCell = {
  trigger_lots: ["CL-24117"],
  finished_lots: [...Array.from({ length: 9 }, (_, i) => ({ lot_id: `FL-IP400-26-01${41 + i}`, product_code: "IP400", units: 177 + i })), { lot_id: "FL-VT3-26-0018", product_code: "VT3", units: 26 }],
  units: 1812, by_status: [{ lifecycle_status: "IN_DC", units: 118 }, { lifecycle_status: "SHIPPED", units: 214 }, { lifecycle_status: "INSTALLED", units: 1480 }],
  by_country: byCountry, by_product: [{ product_code: "IP400", units: 1786 }, { product_code: "VT3", units: 26 }],
  customers: 163, countries: 5, patients: 0, complaints: 167, devices: detail.devices, devices_truncated: true,
  scope_hash: SCOPE_HASH, compute_ms: 46.7, sql_ms: 39.2,
};

export const simulateImplant = {
  trigger_lots: ["TI-5531"],
  finished_lots: ["FL-TK9-26-0210", "FL-TK9-26-0211", "FL-TK9-26-0212", "FL-TK9-26-0213", "FL-TK9-26-0214", "FL-TK9-26-0215"],
  units: 304, by_status: [{ lifecycle_status: "IN_DC", units: 41 }, { lifecycle_status: "SHIPPED", units: 41 }, { lifecycle_status: "IMPLANTED", units: 222 }],
  by_country: [{ country_code: "US", region: "NA", units: 131 }, { country_code: "DE", region: "EU", units: 74 }, { country_code: "GB", region: "UK", units: 58 }, { country_code: "JP", region: "APAC", units: 41 }],
  customers: 27, countries: 4, patients: 222, complaints: 2,
  devices: [{ serial_number: "TK9-260212-0031", product_code: "TK9", finished_lot_id: "FL-TK9-26-0212", lifecycle_status: "IMPLANTED", customer_id: "C100410", customer_name: "Fernhill University Hospital", country_code: "US", patient_token: "pt_5c1e9a7b3f2d4e8a9b0c", complaint_count: 0 }],
  compute_ms: 31.9,
};

export const INV_ID = "9b2f5c1e-7a44-4d0e-9a51-3c2b1f0e8d77";

export const investigation = {
  investigation_id: INV_ID, title: "Cell lot CL-24117 what-if", trigger_lot_ids: ["CL-24117"], hazard_class: "CLASS_II",
  rationale: "Battery sag signal on IP400 + VT3 units built from CL-24117 packs.", status: "IN_REVIEW",
  scope: { trigger_lots: ["CL-24117"], finished_lots: simulateCell.finished_lots, units: 1812, by_status: simulateCell.by_status, by_country: byCountry, customers: 163, countries: 5, patients: 0, complaints: 167, scope_hash: SCOPE_HASH, source: "lakebase" },
  scope_hash: SCOPE_HASH, created_by: "creator@example.com", created_at: "2026-12-08T10:02:00Z", updated_at: "2026-12-08T10:02:00Z", version: 1,
};

export const investigationDetail = {
  investigation,
  signatures: [
    { signature_id: "s-1", investigation_id: INV_ID, signer: "qa.reviewer@example.com", meaning: "REVIEWED", reason: "Scope reviewed against genealogy.", scope_hash: SCOPE_HASH, two_person_rule: "MET", signed_at: "2026-12-08T10:05:00Z", seal: "9c0f", seal_verified: true },
  ],
  devices: detail.devices,
  device_count: 1812,
  drift: { checked: true, source: "lakebase", current_scope_hash: SCOPE_HASH, current_units: 1812, drifted: false },
};

export const driftedDetail = { ...investigationDetail, drift: { checked: true, source: "lakebase", current_scope_hash: "0".repeat(64), current_units: 1838, drifted: true } };

/** POST /api/recall/investigations → 201 {investigation, devices}. */
export const created = { investigation: { ...investigation, status: "DRAFT" }, devices: 1812 };

export { SCOPE_HASH };

export const investigations = [investigation];
