// GET /api/trace/search + GET /api/trace/device/{serial} (CONTRACT §10 Device Trace). The device is an S1-affected
// IP400 unit (cell lot CL-24117 → pack BP-26-0032 → FL-IP400-26-0143) with battery sag alerts and a BATT-SHUTDOWN
// complaint; vt3Device is a unit of FL-VT3-26-0018, the lot the QMS-declared scope of RCL-2026-007 missed.
export const SERIAL = "IP400-260143-0042";
export const UDI = "(01)00850012340010(11)260305(17)310305(10)FL-IP400-26-0143(21)IP400-260143-0042";
export const VT3_SERIAL = "VT3-260018-0007";

const serialRows = [
  { serial_number: SERIAL, product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", lifecycle_status: "INSTALLED", country_code: "DE" },
];

const lotRows = [
  { serial_number: "IP400-260143-0041", product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", lifecycle_status: "INSTALLED", country_code: "US" },
  { serial_number: SERIAL, product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", lifecycle_status: "INSTALLED", country_code: "DE" },
  { serial_number: "IP400-260143-0043", product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", lifecycle_status: "IN_DC", country_code: "NL" },
];

/** GET /api/trace/search → {query, kind, udi, results, ms} (app/mdt/core/trace.py). */
export const searchSerial = { query: SERIAL, kind: "text", udi: null, results: serialRows, ms: 9.8 };
export const searchLot = { query: "FL-IP400-26-0143", kind: "text", udi: null, results: lotRows, ms: 14.2 };

const health = Array.from({ length: 30 }, (_, i) => {
  const day = new Date(Date.UTC(2026, 10, 8 + i)).toISOString().slice(0, 10);
  const sag = i > 10 ? (i - 10) * 0.055 : 0;
  return {
    serial_number: SERIAL, day, product_code: "IP400", firmware_version: "4.3.0", readings: 4,
    battery_v_min: Number((11.62 - sag - (i % 3) * 0.02).toFixed(3)), battery_v_avg: Number((12.1 - sag * 0.6).toFixed(3)),
    battery_soc_min: 78 - Math.round(sag * 20), temp_c_max: 31.2 + (i % 4) * 0.3, motor_current_ma_avg: 212 + (i % 5),
    pressure_kpa_max: 41.5, lead_impedance_kohm_avg: null, runtime_on_battery_min_avg: Math.round(236 - sag * 70),
    alarm_count: i > 22 ? 2 : 0, bat_alarm_count: i > 22 ? 2 : 0, lead_off_alarm_count: 0, occlusion_alarm_count: 0,
    health_status: i > 22 ? "ALERT" : i > 16 ? "WATCH" : "OK",
  };
});

export const device = {
  device: {
    serial_number: SERIAL, udi_di: "00850012340010", udi_pi: "(11)260305(17)310305(10)FL-IP400-26-0143(21)IP400-260143-0042", udi_valid: true,
    product_code: "IP400", product_family: "Volumetric Infusion Pump IP-400", us_class: "II", eu_class: "IIb", connected: true,
    material_id: "FG-IP400-STD", finished_lot_id: "FL-IP400-26-0143", plant_id: "PLT-US1", line_id: "US1-L1", mfg_date: "2026-03-05",
    expiry_date: "2031-03-05", final_test_result: "PASS", shipped_firmware: "4.2.2", current_firmware: "4.3.0",
    component_lots: "BP-26-0032,CL-24117,PCB-26-0210,MC-7781,PS-3310,HS-1102", supplier_ids: "SUP-VOLT,SUP-SENS,SUP-POLY",
    delivery_id: "80041277", ship_date: "2026-03-24", ship_from_dc: "DC-NL-VNL", customer_id: "C100318", customer_name: "Klinikum Nordhafen",
    customer_type: "HOSP", country_code: "DE", region: "EU", gdpr_scope: true, install_account_id: "001DE0000318", install_date: "2026-04-09",
    implant_date: null, patient_token: null, lifecycle_status: "INSTALLED", complaint_count: 1, last_complaint_date: "2026-12-03",
    recall_ids: "RCL-2026-007", under_recall: true, monitored: true, last_telemetry_ts: "2026-12-07T18:00:00Z", health_status: "ALERT",
  },
  risk: {
    serial_number: SERIAL, product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", country_code: "DE", risk_score: 0.91, risk_band: "HIGH",
    top_drivers: JSON.stringify([
      { feature: "battery_v_min_slope_28d", value: -0.052, direction: "up" },
      { feature: "bat_alarm_count_7d", value: 6, direction: "up" },
      { feature: "lot_complaints_per_1k", value: 18.4, direction: "up" },
    ]),
    week_end: "2026-12-06", model_name: "main.mdt_gold.device_failure_model", model_version: "3", scored_at: "2026-12-07T02:10:00Z",
    has_failed: false, first_high_risk_week: "2026-11-15",
  },
  lot: {
    lot_id: "FL-IP400-26-0143", material_id: "FG-IP400-STD", material_desc: "IP-400 infusion pump, standard", material_type: "FERT", product_code: "IP400",
    supplier_id: null, supplier_name: null, plant_id: "PLT-US1", line_id: "US1-L1", mfg_date: "2026-03-05", expiry_date: "2031-03-05",
    batch_status: "UNRESTRICTED", qty_produced: 184, units_serialized: 184, units_shipped: 176, units_in_field: 170, ncr_count: 0,
    complaint_count: 21, complaints_per_1k: 123.5, spc_violation_count: 0, coa_status: "NA", capa_ids: "CAPA-2026-031", recall_ids: "RCL-2026-007",
    downstream_finished_lots: 0, downstream_units: 0,
  },
  upstream: [
    { upstream_lot_id: "FL-IP400-26-0143", upstream_material_id: "FG-IP400-STD", upstream_material_type: "FERT", upstream_supplier_id: null, downstream_lot_id: "FL-IP400-26-0143", downstream_material_id: "FG-IP400-STD", downstream_material_type: "FERT", downstream_product_code: "IP400", depth: 0, path: "FL-IP400-26-0143" },
    { upstream_lot_id: "BP-26-0032", upstream_material_id: "HALB-BP-IP400", upstream_material_type: "HALB", upstream_supplier_id: null, downstream_lot_id: "FL-IP400-26-0143", downstream_material_id: "FG-IP400-STD", downstream_material_type: "FERT", downstream_product_code: "IP400", depth: 1, path: "BP-26-0032>FL-IP400-26-0143", coa_status: "NA" },
    { upstream_lot_id: "CL-24117", upstream_material_id: "MAT-CELL-18650", upstream_material_type: "ROH", upstream_supplier_id: "SUP-VOLT", supplier_name: "Voltacell Energy", downstream_lot_id: "FL-IP400-26-0143", downstream_material_id: "FG-IP400-STD", downstream_material_type: "FERT", downstream_product_code: "IP400", depth: 2, path: "CL-24117>BP-26-0032>FL-IP400-26-0143", coa_status: "PASS" },
    { upstream_lot_id: "PCB-26-0210", upstream_material_id: "HALB-PCB-IP400", upstream_material_type: "HALB", upstream_supplier_id: null, downstream_lot_id: "FL-IP400-26-0143", downstream_material_id: "FG-IP400-STD", downstream_material_type: "FERT", downstream_product_code: "IP400", depth: 1, path: "PCB-26-0210>FL-IP400-26-0143" },
    { upstream_lot_id: "MC-7781", upstream_material_id: "MAT-MCU-32", upstream_material_type: "ROH", upstream_supplier_id: "SUP-SENS", supplier_name: "Sensora Microsystems", downstream_lot_id: "FL-IP400-26-0143", downstream_material_id: "FG-IP400-STD", downstream_material_type: "FERT", downstream_product_code: "IP400", depth: 2, path: "MC-7781>PCB-26-0210>FL-IP400-26-0143", coa_status: "PASS" },
    { upstream_lot_id: "PS-3310", upstream_material_id: "MAT-PSENS-40K", upstream_material_type: "ROH", upstream_supplier_id: "SUP-SENS", downstream_lot_id: "FL-IP400-26-0143", downstream_material_id: "FG-IP400-STD", downstream_material_type: "FERT", downstream_product_code: "IP400", depth: 1, path: "PS-3310>FL-IP400-26-0143" },
    { upstream_lot_id: "HS-1102", upstream_material_id: "MAT-HOUS-PC", upstream_material_type: "ROH", upstream_supplier_id: "SUP-POLY", supplier_name: "Polymer Path Materials", downstream_lot_id: "FL-IP400-26-0143", downstream_material_id: "FG-IP400-STD", downstream_material_type: "FERT", downstream_product_code: "IP400", depth: 1, path: "HS-1102>FL-IP400-26-0143", coa_status: "CONCESSION" },
  ],
  complaints: [
    { complaint_id: "QC-2026-004811", sf_case_id: "500DE0000481", received_date: "2026-12-03", event_date: "2026-12-02", product_code: "IP400", serial_number: SERIAL, lot_id: "FL-IP400-26-0143", linked_by: "SERIAL", country_code: "DE", region: "EU", failure_mode_code: "BATT-SHUTDOWN", failure_mode_desc: "Unexpected shutdown on battery", patient_involvement: "NO_INJURY", reportable: true, report_type: "MIR", report_due_date: "2026-12-18", report_submitted_date: null, report_on_time: null, days_to_report: null, investigation_status: "OPEN", capa_id: "CAPA-2026-031", recall_id: "RCL-2026-007", firmware_version: "4.3.0", plant_id: "PLT-US1", description_redacted: "Pump shut down while on battery during transport; infusion restarted on mains. [REDACTED]" },
  ],
  alerts: [
    { alert_id: "a1f0c9", serial_number: SERIAL, product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", country_code: "DE", rule_code: "BATTERY_SAG", severity: "HIGH", window_start: "2026-12-06T00:00:00Z", window_end: "2026-12-07T00:00:00Z", metric_value: 10.52, threshold: 10.8, event_count: 4, first_event_ts: "2026-12-06T00:00:00Z", last_event_ts: "2026-12-06T18:00:00Z", detected_at: "2026-12-07T00:41:00Z", batch_id: 412 },
    { alert_id: "a1f0d2", serial_number: SERIAL, product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", country_code: "DE", rule_code: "BATTERY_ALARM_BURST", severity: "MEDIUM", window_start: "2026-12-01T00:00:00Z", window_end: "2026-12-02T00:00:00Z", metric_value: 3, threshold: 3, event_count: 3, first_event_ts: "2026-12-01T06:00:00Z", last_event_ts: "2026-12-01T18:00:00Z", detected_at: "2026-12-02T00:38:00Z", batch_id: 391 },
  ],
  health,
  recalls: [
    { recall_id: "RCL-2026-007", serial_number: SERIAL, product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", lifecycle_status: "INSTALLED", customer_id: "C100318", customer_name: "Klinikum Nordhafen", country_code: "DE", region: "EU", install_account_id: "001DE0000318", patient_token: null, complaint_count: 1, in_qms_scope: true, scope_basis: "GENEALOGY" },
  ],
  timeline: [
    { ts: "2026-03-05", kind: "MANUFACTURED", title: "Built in lot FL-IP400-26-0143", detail: "PLT-US1 US1-L1 · final test PASS" },
    { ts: "2026-03-05T16:20:00Z", kind: "FINAL_TEST", title: "Final test PASS", detail: "score 0.97" },
    { ts: "2026-03-24T09:00:00Z", kind: "SHIP", title: "Shipped from DC-NL-VNL", detail: "delivery 80041277 → Klinikum Nordhafen (DE)" },
    { ts: "2026-04-09T10:00:00Z", kind: "INSTALL", title: "Installed", detail: "account 001DE0000318" },
    { ts: "2026-12-02T00:38:00Z", kind: "ALERT", title: "Battery alarm burst (E-BAT-201)", detail: "3 alarms in 24 h" },
    { ts: "2026-12-03T08:15:00Z", kind: "COMPLAINT", title: "Complaint QC-2026-004811 · BATT-SHUTDOWN", detail: "MIR reportable · NO_INJURY" },
    { ts: "2026-12-07T00:41:00Z", kind: "ALERT", title: "Battery sag: 10.52 V under load (threshold 10.8 V)", detail: "4 readings" },
    { ts: "2026-11-12", kind: "RECALL", title: "RCL-2026-007 · CLASS_II", detail: "IP-400 battery pack replacement (cell lot CL-24117) (scope basis GENEALOGY)" },
    { ts: "2026-11-15", kind: "RISK", title: "Predicted HIGH failure risk", detail: "score 0.91 · model v3" },
  ],
  lookup_ms: 38.4,
};

export const vt3Device = {
  ...device,
  device: {
    ...device.device, serial_number: VT3_SERIAL, udi_di: "00850012340027", product_code: "VT3", product_family: "Portable Ventilator VT-3",
    material_id: "FG-VT3-STD", finished_lot_id: "FL-VT3-26-0018", customer_name: "St. Brigid Regional", country_code: "IE",
    recall_ids: "", under_recall: false, health_status: "WATCH", complaint_count: 0,
  },
  complaints: [],
  alerts: [],
  recalls: [
    { recall_id: "RCL-2026-007", serial_number: VT3_SERIAL, product_code: "VT3", finished_lot_id: "FL-VT3-26-0018", lifecycle_status: "INSTALLED", customer_id: "C100245", customer_name: "St. Brigid Regional", country_code: "IE", region: "EU", install_account_id: "001IE0000245", patient_token: null, complaint_count: 0, in_qms_scope: false, scope_basis: "GENEALOGY" },
  ],
  risk: null,
  lookup_ms: 41.2,
};

export const implantDevice = {
  ...device,
  device: {
    ...device.device, serial_number: "TK9-260212-0031", product_code: "TK9", product_family: "Total Knee Tibial Tray TK-9", connected: false,
    us_class: "III", eu_class: "III", finished_lot_id: "FL-TK9-26-0212", lifecycle_status: "IMPLANTED", implant_date: "2026-07-14",
    patient_token: "pt_5c1e9a7b3f2d4e8a9b0c", under_recall: false, recall_ids: "", monitored: false, health_status: "NO_DATA", current_firmware: null, shipped_firmware: null,
  },
  risk: null, alerts: [], health: [], recalls: [], complaints: [],
  timeline: [{ ts: "2026-07-14T00:00:00Z", kind: "IMPLANT", title: "Implanted", detail: "patient token pt_5c1e…0c" }],
  lookup_ms: 22.0,
};
