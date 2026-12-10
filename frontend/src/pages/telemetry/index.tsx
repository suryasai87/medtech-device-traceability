// /telemetry — Live Telemetry (CONTRACT §11 page 7): the alert feed from the Structured Streaming job (Lakebase
// live_device_alerts ⋈ latest triage, auto-refresh every 15 s) with triage actions written to the app's own Lakebase
// table, the stream panel (batches, input rows, latency, last event, job state) and the admin-only "Advance telemetry
// +6 h" that runs the stream-cycle job and polls until it finishes.
import { Activity, BellRing, Clock3, FastForward, Pause, Play, RefreshCw, Rows3, Timer } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Tooltip, XAxis, YAxis } from "recharts";
import {
  AXIS, ChartCard, ChartFrame, DomainHeader, EntityChip, ErrorCard, GRID, KpiRow, KpiTile, PRODUCT_ORDER, SeverityChip, SimpleTable, TOOLTIP, TriageChip, cardState, chartAnim, fmtInt, fmtNum, fmtSec, fmtTs, labelOf, listOf, useChartColors, useInterval, useMe, useWrite, type Col, selectCls,
} from "@/components/domain";
import { Button, Chip, Modal, Segmented, cx, inputCls } from "@/components/ui";
import { api, qs, useApi } from "@/lib/api";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { DECISIONS, asStream, isFailed, isTerminal, jobState, tickFinished, triageOf, type Decision } from "./model";

export default function LiveTelemetry({ refreshMs = 15_000, pollMs = 5_000, pollTimeoutMs = 20 * 60_000 }: {
  refreshMs?: number; pollMs?: number; pollTimeoutMs?: number;
}) {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") === "all" ? "all" : "open";
  const severity = params.get("severity") ?? "";
  const product = params.get("product") ?? "";
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };

  const me = useMe();
  const alertsSt = useApi<unknown>(`/api/telemetry/alerts${qs({ status, severity, product_code: product, limit: 200 })}`);
  const alerts = useMemo(() => listOf(alertsSt.data, "alerts"), [alertsSt.data]);
  const counts = asObject(asObject(alertsSt.data).counts);
  const openBySev = asObject(counts.open_by_severity);
  const streamSt = useApi<unknown>("/api/telemetry/stream");
  const stream = useMemo(() => asStream(streamSt.data), [streamSt.data]);
  const [live, setLive] = useState(true);
  const [refreshedAt, setRefreshedAt] = useState<string>("");
  const reloadAll = useCallback(() => {
    alertsSt.reload();
    streamSt.reload();
  }, [alertsSt, streamSt]);
  useInterval(reloadAll, refreshMs, live);
  useEffect(() => {
    if (alertsSt.data !== undefined && !alertsSt.loading) setRefreshedAt(new Date().toISOString());
  }, [alertsSt.data, alertsSt.loading]);

  // ── admin tick: POST /api/telemetry/tick, then poll the stream until the stream-cycle run finishes ─────────────
  const tickW = useWrite();
  const [tick, setTick] = useState<{ runId: string; prevRunId: string; startedAt: number; url: string } | null>(null);
  const [runUrl, setRunUrl] = useState("");
  const [tickNote, setTickNote] = useState<{ tone: "success" | "danger" | "warning"; text: string } | null>(null);
  useInterval(() => streamSt.reload(), pollMs, !!tick);
  const finishing = useRef(false);
  useEffect(() => {
    if (!tick || finishing.current) return;
    if (tickFinished(stream.job, tick.runId, tick.prevRunId)) {
      finishing.current = true;
      const failed = isFailed(stream.job);
      const latest = stream.progress[0];
      setTickNote(failed
        ? { tone: "danger", text: `The stream-cycle run ${str(stream.job.run_id)} ended ${labelOf(str(stream.job.result_state, jobState(stream.job)))}; the feed is unchanged.` }
        : { tone: "success", text: `Telemetry advanced 6 h: run ${str(stream.job.run_id)} finished${latest ? `, batch ${str(latest.batch_id)} processed ${fmtInt(latest.input_rows)} events` : ""}.` });
      setTick(null);
      alertsSt.reload();
      finishing.current = false;
    } else if (Date.now() - tick.startedAt > pollTimeoutMs) {
      setTickNote({ tone: "warning", text: "Still running after 20 minutes; stopped polling. Check the job in the workspace, then refresh." });
      setTick(null);
    }
  }, [tick, stream, alertsSt, pollTimeoutMs]);

  const advance = async () => {
    setTickNote(null);
    const prevRunId = str(stream.job.run_id);
    const r = await tickW.run(() => api.post<unknown>("/api/telemetry/tick", {}), "Stream cycle started: simulate 6 h → pipeline → alerts → Lakebase");
    if (r === undefined) return;
    const d = asObject(r.data);
    setTick({ runId: str(d.run_id, str(asObject(d.job).run_id)), prevRunId, startedAt: Date.now(), url: str(d.run_page_url) });
    setRunUrl(str(d.run_page_url));
    streamSt.reload();
  };

  // ── triage ──────────────────────────────────────────────────────────────────────────────────────────────────
  const [triage, setTriage] = useState<{ alert: Row; decision: Decision } | null>(null);
  const latest = stream.progress[0];
  const c = useChartColors();
  const anim = chartAnim();
  const latencyRows = useMemo(() => [...stream.progress].reverse().slice(-20), [stream.progress]);
  const state = jobState(stream.job);

  return (
    <div className="space-y-5" data-testid="page-telemetry">
      <DomainHeader eyebrow="Quality Intelligence" title="Live Telemetry" envelopes={[alertsSt.envelope, streamSt.envelope]}
        purpose="Rule-based device alerts from Structured Streaming over IoT telemetry, served from Lakebase; triage decisions are written to the app's own governed tables."
        actions={me.isAdmin ? (
          <Button variant="primary" onClick={advance} busy={tickW.busy || !!tick} data-testid="tick-button"
            title="Admin: run the stream-cycle job (simulate the next 6 h of telemetry → pipeline → streaming alerts → Lakebase)">
            <FastForward size={14} aria-hidden /> {tick ? "Advancing telemetry…" : "Advance telemetry +6 h"}
          </Button>
        ) : undefined} />

      {(tick || tickNote) && (
        <div role="status" data-testid="tick-status"
          className={cx("flex items-center gap-2 rounded-lg border px-3 py-2 text-ui-sm",
            tick ? "border-info/45 bg-info/10" : tickNote?.tone === "success" ? "border-success/45 bg-success/10" : tickNote?.tone === "danger" ? "border-destructive/45 bg-destructive/10" : "border-warning/45 bg-warning/10")}>
          {tick ? <RefreshCw size={14} className="animate-spin text-info" aria-hidden /> : <Activity size={14} aria-hidden />}
          <span className="min-w-0 flex-1">{tick ? `Stream cycle running${tick.runId ? ` (run ${tick.runId})` : ""} — job state ${state || "pending"}; the feed refreshes when it finishes.` : tickNote?.text}</span>
          {runUrl && <a href={runUrl} target="_blank" rel="noreferrer" className="shrink-0 text-ui-xs font-semibold text-primary hover:underline">Open the job run ↗</a>}
        </div>
      )}
      {tickW.error !== undefined && !tick && <ErrorCard error={tickW.error} compact title="Could not start the stream cycle" />}

      <ChartCard title="Streaming job" envelopes={[streamSt.envelope]} {...cardState(streamSt)} empty={!stream.progress.length && !str(stream.job.run_id)} testId="stream-panel"
        subtitle="foreachBatch progress of the telemetry alerts query: each batch MERGEs alerts into Delta and upserts them into Lakebase. Event-time lag = processing time − newest event time; the simulated fleet reports in 6-hour windows, so “Advance telemetry” catches its clock up with the wall clock.">
        <KpiRow className="xl:grid-cols-5">
          <KpiTile compact label="Latest batch" icon={<Rows3 size={13} aria-hidden />} value={latest ? `#${str(latest.batch_id)}` : "—"} testId="stream-batch"
            sub={latest ? `${fmtInt(latest.alerts_upserted)} alerts upserted` : undefined} />
          <KpiTile compact label="Input rows" icon={<Activity size={13} aria-hidden />} value={fmtInt(latest?.input_rows)} testId="stream-rows" sub="events in the latest batch" />
          <KpiTile compact label="Event-time lag" icon={<Timer size={13} aria-hidden />} value={fmtSec(latest?.latency_sec)} testId="stream-latency"
            sub={latest ? `processed ${fmtTs(latest.processed_at)}${stream.avgLatency !== undefined ? ` · avg ${fmtSec(stream.avgLatency)}` : ""}` : undefined} />
          <KpiTile compact label="Last event" icon={<Clock3 size={13} aria-hidden />} value={stream.lastEventTs ? fmtTs(stream.lastEventTs).replace(" UTC", "") : "—"} testId="stream-last-event" sub="newest telemetry event time (UTC)" />
          <KpiTile compact label="Stream-cycle job" icon={<RefreshCw size={13} aria-hidden />} testId="stream-job"
            value={<Chip tone={!state ? "neutral" : isFailed(stream.job) ? "danger" : isTerminal(stream.job) ? "success" : "info"}>{state ? labelOf(state) : "no run yet"}</Chip>}
            sub={str(stream.job.run_id) ? `run ${str(stream.job.run_id)} · started ${fmtTs(stream.job.started_at)}` : undefined} />
        </KpiRow>
        {latencyRows.length > 1 && (
          <div className="mt-3">
            <div className="mb-1 text-ui-xs text-muted-foreground">Latency per batch (seconds), last {latencyRows.length} batches</div>
            <ChartFrame height={140} label="Latency per streaming batch" testId="latency-chart">
              {(w) => (
                <BarChart width={w} height={140} data={latencyRows} margin={{ top: 6, right: 8, left: -12, bottom: 0 }} barCategoryGap="18%">
                  <CartesianGrid {...GRID} vertical={false} />
                  <XAxis dataKey="batch_id" {...AXIS} tickFormatter={(v) => `#${v}`} minTickGap={12} />
                  <YAxis {...AXIS} width={40} />
                  <Tooltip {...TOOLTIP} labelFormatter={(l) => `Batch #${l}`} formatter={(v, _n, item) => [`${fmtNum(v, 1)} s · ${fmtInt((item?.payload as Row | undefined)?.input_rows)} rows`, "latency"]} />
                  <Bar dataKey="latency_sec" name="latency" fill={c.series[2]} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={anim} />
                </BarChart>
              )}
            </ChartFrame>
          </div>
        )}
      </ChartCard>

      <ChartCard title="Alert feed" envelopes={[alertsSt.envelope]} {...cardState(alertsSt)} empty={!alerts.length}
        emptyTitle={status === "open" ? "No open alerts for this filter" : "No alerts for this filter"} testId="alert-feed"
        subtitle={`${counts.open !== undefined ? `${fmtInt(counts.open)} open (${["HIGH", "MEDIUM", "LOW"].map((s) => `${fmtInt(openBySev[s] ?? 0)} ${s.toLowerCase()}`).join(" · ")}) of ${fmtInt(counts.total)} · ` : ""}High severity first${live ? ` · refreshes every ${Math.round(refreshMs / 1000)} s` : " · auto-refresh paused"}${refreshedAt ? ` · updated ${fmtTs(refreshedAt)}` : ""}. Triage records a decision; it never writes back to the QMS.`}
        actions={(
          <>
            <Segmented label="Alert status" value={status} onChange={(v) => set("status", v === "open" ? "" : v)}
              options={[{ value: "open", label: "Open" }, { value: "all", label: "All" }]} />
            <label htmlFor="alert-severity" className="sr-only">Severity</label>
            <select id="alert-severity" name="alert-severity" value={severity} onChange={(e) => set("severity", e.target.value)} className={selectCls}>
              <option value="">All severities</option>
              <option value="HIGH">High</option>
              <option value="MEDIUM">Medium</option>
              <option value="LOW">Low</option>
            </select>
            <label htmlFor="alert-product" className="sr-only">Product</label>
            <select id="alert-product" name="alert-product" value={product} onChange={(e) => set("product", e.target.value)} className={selectCls}>
              <option value="">All products</option>
              {PRODUCT_ORDER.filter((p) => p !== "TK9" && p !== "SS60").map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            <Button size="sm" variant="ghost" onClick={() => setLive((l) => !l)} aria-pressed={!live} aria-label={live ? "Pause auto-refresh" : "Resume auto-refresh"}>
              {live ? <Pause size={12} aria-hidden /> : <Play size={12} aria-hidden />}
            </Button>
          </>
        )}>
        <SimpleTable rows={alerts} caption="Telemetry alerts" rowKey={(r) => str(r.alert_id)} rowTestId={(r) => `alert-${str(r.alert_id)}`} maxHeight={520}
          cols={alertCols((alert, decision) => setTriage({ alert, decision }))} />
      </ChartCard>

      <TriageDialog open={!!triage} alert={triage?.alert} initial={triage?.decision ?? "ACKNOWLEDGE"} onClose={() => setTriage(null)}
        onDone={() => {
          setTriage(null);
          alertsSt.reload();
        }} />
    </div>
  );
}

function alertCols(onTriage: (a: Row, d: Decision) => void): Col<Row>[] {
  return [
    { key: "t", header: "Detected", render: (r) => <span className="num whitespace-nowrap text-ui-xs">{fmtTs(r.detected_at)}</span> },
    { key: "s", header: "Device", render: (r) => <><EntityChip type="serial" id={str(r.serial_number)} /><div className="num mt-0.5 text-ui-2xs text-muted-foreground">{str(r.product_code)} · {str(r.finished_lot_id)} · {str(r.country_code)}</div></> },
    { key: "r", header: "Rule", render: (r) => <><div className="font-semibold">{labelOf(r.rule_code)}</div><div className="text-ui-2xs text-muted-foreground">window {fmtTs(r.window_start)}</div></> },
    { key: "sev", header: "Severity", render: (r) => <SeverityChip value={r.severity} /> },
    { key: "v", header: "Value / threshold", align: "right", render: (r) => `${fmtNum(r.metric_value, 2)} / ${fmtNum(r.threshold, 2)}` },
    { key: "n", header: "Events", align: "right", render: (r) => fmtInt(r.event_count) },
    { key: "tr", header: "Triage", render: (r) => {
      const t = triageOf(r);
      const decided = t.decision ? (
        <div className="min-w-[10rem]">
          <TriageChip value={t.decision} />
          <div className="mt-0.5 text-ui-2xs text-muted-foreground">{t.actor}{t.at ? ` · ${fmtTs(t.at)}` : ""}</div>
          {t.note && <div className="text-ui-2xs italic text-muted-foreground">“{t.note}”</div>}
        </div>
      ) : null;
      // an acknowledged alert stays open: it can still be escalated or dismissed; the other decisions close it
      if (t.decision && t.decision !== "ACKNOWLEDGE") return decided;
      return (
        <div className="flex flex-wrap items-start gap-1">
          {decided}
          {!t.decision && <Button size="sm" onClick={() => onTriage(r, "ACKNOWLEDGE")} aria-label={`Acknowledge alert ${str(r.alert_id)}`}>Acknowledge</Button>}
          <Button size="sm" variant="danger" onClick={() => onTriage(r, "ESCALATE_COMPLAINT")} aria-label={`Escalate alert ${str(r.alert_id)} to a complaint`}>Escalate</Button>
          <Button size="sm" variant="ghost" onClick={() => onTriage(r, "DISMISS_FALSE_POSITIVE")} aria-label={`Dismiss alert ${str(r.alert_id)} as a false positive`}>Dismiss</Button>
        </div>
      );
    } },
  ];
}

function TriageDialog({ open, alert, initial, onClose, onDone }: {
  open: boolean; alert?: Row; initial: Decision; onClose: () => void; onDone: () => void;
}) {
  const [decision, setDecision] = useState<Decision>(initial);
  const [note, setNote] = useState("");
  const [touched, setTouched] = useState(false);
  const w = useWrite();
  const { clear } = w;
  useEffect(() => {
    if (open) {
      setDecision(initial);
      setNote("");
      setTouched(false);
      clear();
    }
  }, [open, initial, alert, clear]);
  const current = alert ? triageOf(alert).decision : "";
  const options = DECISIONS.filter((d) => d.value !== current);
  const def = DECISIONS.find((d) => d.value === decision) ?? DECISIONS[0];
  const noteMissing = def.noteRequired && !note.trim();
  const id = str(alert?.alert_id);
  const submit = async () => {
    setTouched(true);
    if (noteMissing || !id) return;
    const r = await w.run(() => api.post<unknown>(`/api/telemetry/alerts/${encodeURIComponent(id)}/triage`, { decision, note: note.trim() }), `Triage recorded: ${def.label.toLowerCase()}`);
    if (r !== undefined) onDone();
  };
  return (
    <Modal open={open} onClose={onClose} title="Triage alert"
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant={decision === "ESCALATE_COMPLAINT" ? "danger" : "primary"} onClick={submit} busy={w.busy} data-testid="triage-submit">Record triage</Button>
      </>}>
      <div className="space-y-3 text-ui-sm" data-testid="triage-dialog">
        {alert && (
          <div className="rounded-lg border border-border bg-background/50 px-3 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">{labelOf(alert.rule_code)}</span>
              <SeverityChip value={alert.severity} />
              <span className="num text-ui-xs text-muted-foreground">{str(alert.serial_number)} · {fmtNum(alert.metric_value, 2)} vs {fmtNum(alert.threshold, 2)}</span>
            </div>
          </div>
        )}
        <fieldset>
          <legend className="mb-1 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Decision</legend>
          <div className="space-y-1.5">
            {options.map((d) => (
              <label key={d.value} className={cx("flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2", decision === d.value ? "border-primary bg-primary/10" : "border-border")}>
                <input type="radio" name="triage-decision" value={d.value} checked={decision === d.value} onChange={() => setDecision(d.value)} className="mt-1" />
                <span><span className="font-semibold">{d.label}</span><span className="block text-ui-xs text-muted-foreground">{d.hint}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        <div>
          <label htmlFor="triage-note" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Note{def.noteRequired ? " (required)" : " (optional)"}
          </label>
          <textarea id="triage-note" name="triage-note" rows={3} value={note} onChange={(e) => setNote(e.target.value)} className={inputCls}
            placeholder="What you checked and why" aria-invalid={touched && noteMissing} />
          {touched && noteMissing && <p className="mt-1 text-ui-xs text-destructive" role="alert">A reason is required to dismiss an alert as a false positive.</p>}
        </div>
        {w.error !== undefined && <ErrorCard error={w.error} compact testId="triage-error" />}
        <p className="flex items-center gap-1.5 text-ui-2xs text-muted-foreground"><BellRing size={11} aria-hidden /> Recorded with your identity and time in the app's audit trail.</p>
      </div>
    </Modal>
  );
}
