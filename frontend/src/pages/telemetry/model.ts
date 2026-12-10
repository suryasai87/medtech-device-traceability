// Pure shaping for Live Telemetry (GET /api/telemetry/alerts, GET /api/telemetry/stream).
import { rowsOf } from "@/components/domain";
import { toNum } from "@/lib/format";
import { asObject, pick, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

export type Decision = "ACKNOWLEDGE" | "ESCALATE_COMPLAINT" | "DISMISS_FALSE_POSITIVE";

export const DECISIONS: { value: Decision; label: string; hint: string; noteRequired: boolean }[] = [
  { value: "ACKNOWLEDGE", label: "Acknowledge", hint: "Seen and being handled by field service.", noteRequired: false },
  { value: "ESCALATE_COMPLAINT", label: "Escalate to complaint", hint: "Propose this device for QMS complaint intake. Recorded in the app only; nothing is written to the QMS.", noteRequired: false },
  { value: "DISMISS_FALSE_POSITIVE", label: "Dismiss as false positive", hint: "The alert does not reflect a device problem. A reason is required.", noteRequired: true },
];

/** Latest triage of an alert row (the backend joins live_device_alerts with the latest alert_triage row). */
export function triageOf(r: Row): { decision: string; note: string; actor: string; at: string } {
  const t = asObject(r.triage);
  return {
    decision: str(pick(r, "triage_decision", "decision") ?? t.decision),
    note: str(pick(r, "triage_note", "note") ?? t.note),
    actor: str(pick(r, "triaged_by", "triage_actor", "actor") ?? t.actor),
    at: str(pick(r, "triaged_at", "triage_at") ?? t.at),
  };
}

export interface Stream { progress: Row[]; lastEventTs: string; job: Row; avgLatency: number | undefined }

export function asStream(d: unknown): Stream {
  const o = asObject(d);
  const progress = rowsOf(o.progress).sort((a, b) => Number(b.batch_id ?? 0) - Number(a.batch_id ?? 0));
  return { progress, lastEventTs: str(o.last_event_ts), job: asObject(o.job), avgLatency: toNum(o.avg_latency_sec) };
}

const TERMINAL = /^(TERMINATED|SUCCESS|SUCCEEDED|FAILED|FAILURE|CANCELED|CANCELLED|SKIPPED|INTERNAL_ERROR|TIMEDOUT|TIMED_OUT|ERROR|DONE|COMPLETED)$/;
const FAILED = /^(FAILED|FAILURE|CANCELED|CANCELLED|INTERNAL_ERROR|TIMEDOUT|TIMED_OUT|ERROR|SKIPPED)$/;

export function jobState(job: Row): string {
  return str(job.state, str(job.life_cycle_state)).toUpperCase();
}

export function isTerminal(job: Row): boolean {
  return TERMINAL.test(jobState(job));
}

/** Failed when the state or the result state says so. */
export function isFailed(job: Row): boolean {
  return FAILED.test(jobState(job)) || FAILED.test(str(job.result_state).toUpperCase());
}

/**
 * Has the run the tick started finished? With a run id from the tick response: that run is terminal. Without one:
 * a run newer than the one seen before the tick is terminal.
 */
export function tickFinished(job: Row, tickRunId: string, prevRunId: string): boolean {
  const id = str(job.run_id);
  if (!id) return false;
  if (tickRunId) return id === tickRunId && isTerminal(job);
  return id !== prevRunId && isTerminal(job);
}
