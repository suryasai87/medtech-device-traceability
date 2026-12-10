// Live Telemetry (CONTRACT §10): live_device_alerts ⋈ latest triage, stream progress and the stream-cycle job run.
export const alerts = [
  { alert_id: "a1f0c9", serial_number: "IP400-260143-0042", product_code: "IP400", finished_lot_id: "FL-IP400-26-0143", country_code: "DE", rule_code: "BATTERY_SAG", severity: "HIGH", window_start: "2026-12-06T00:00:00Z", window_end: "2026-12-07T00:00:00Z", metric_value: 10.52, threshold: 10.8, event_count: 4, first_event_ts: "2026-12-06T00:00:00Z", last_event_ts: "2026-12-06T18:00:00Z", detected_at: "2026-12-07T00:41:00Z", batch_id: 412, triage_state: "OPEN", triage_decision: null, triage_note: null, triage_actor: null, triage_at: null },
  { alert_id: "b7c311", serial_number: "CM7-260080-0311", product_code: "CM7", finished_lot_id: "FL-CM7-26-0080", country_code: "GB", rule_code: "LEAD_OFF_BURST", severity: "MEDIUM", window_start: "2026-12-06T00:00:00Z", window_end: "2026-12-07T00:00:00Z", metric_value: 7, threshold: 5, event_count: 7, first_event_ts: "2026-12-06T02:00:00Z", last_event_ts: "2026-12-06T20:00:00Z", detected_at: "2026-12-07T00:41:00Z", batch_id: 412, triage_state: "OPEN", triage_decision: null, triage_note: null, triage_actor: null, triage_at: null },
  { alert_id: "c9e002", serial_number: "PP20-260101-0907", product_code: "PP20", finished_lot_id: "FL-PP20-26-0101", country_code: "FR", rule_code: "OCCLUSION_BURST", severity: "LOW", window_start: "2026-12-05T00:00:00Z", window_end: "2026-12-06T00:00:00Z", metric_value: 3, threshold: 3, event_count: 3, first_event_ts: "2026-12-05T04:00:00Z", last_event_ts: "2026-12-05T22:00:00Z", detected_at: "2026-12-06T00:39:00Z", batch_id: 408, triage_state: "ACKNOWLEDGED", triage_decision: "ACKNOWLEDGE", triage_note: "Customer contacted; line flushed.", triage_actor: "qa.reviewer@example.com", triage_at: "2026-12-06T09:12:00Z" },
  { alert_id: "d4a810", serial_number: "IP400-260146-0118", product_code: "IP400", finished_lot_id: "FL-IP400-26-0146", country_code: "US", rule_code: "BATTERY_ALARM_BURST", severity: "MEDIUM", window_start: "2026-12-04T00:00:00Z", window_end: "2026-12-05T00:00:00Z", metric_value: 4, threshold: 3, event_count: 4, first_event_ts: "2026-12-04T00:00:00Z", last_event_ts: "2026-12-04T18:00:00Z", detected_at: "2026-12-05T00:40:00Z", batch_id: 404, triage_state: "ESCALATED", triage_decision: "ESCALATE_COMPLAINT", triage_note: "Unexpected shutdown reported by the site.", triage_actor: "qa.reviewer@example.com", triage_at: "2026-12-05T08:00:00Z" },
];

/** GET /api/telemetry/alerts → {alerts, counts, filters, live_table, ms} (app/mdt/core/telemetry.py). */
export const alertFeed = {
  alerts,
  counts: { total: 4, open: 3, by_state: { ACKNOWLEDGED: 1, ESCALATED: 1, OPEN: 2 }, open_by_severity: { HIGH: 1, LOW: 1, MEDIUM: 1 }, open_by_rule: {}, open_by_product: {} },
  filters: { status: "all", severity: null, product_code: null, serial_number: null, limit: 200 }, live_table: true, ms: 18.4,
};

export const stream = {
  progress: Array.from({ length: 8 }, (_, i) => ({
    query_name: "telemetry_alerts", batch_id: 405 + i, input_rows: 6000 + (i % 3) * 12, alerts_upserted: 20 + (i % 4) * 3,
    max_event_ts: new Date(Date.UTC(2026, 11, 6, i * 3)).toISOString(), processed_at: new Date(Date.UTC(2026, 11, 6, i * 3, 41)).toISOString(),
    latency_sec: 38 + (i % 5) * 4.5,
  })).reverse(),
  last_event_ts: "2026-12-07T18:00:00Z",
  batches: 8,
  avg_latency_sec: 46.1,
  job: { run_id: 778812, state: "TERMINATED", life_cycle_state: "TERMINATED", result_state: "SUCCESS", started_at: "2026-12-07T00:30:00Z" },
};

export const running = { ...stream, job: { run_id: 778900, state: "RUNNING", started_at: "2026-12-08T09:00:00Z" } };
export const finished = {
  ...stream,
  progress: [{ query_name: "telemetry_alerts", batch_id: 413, input_rows: 6012, alerts_upserted: 24, max_event_ts: "2026-12-08T00:00:00Z", processed_at: "2026-12-08T09:06:00Z", latency_sec: 36.2 }, ...stream.progress],
  last_event_ts: "2026-12-08T00:00:00Z",
  job: { run_id: 778900, state: "TERMINATED", result_state: "SUCCESS", started_at: "2026-12-08T09:00:00Z" },
};
