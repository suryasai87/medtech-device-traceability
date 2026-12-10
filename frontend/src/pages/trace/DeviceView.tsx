// One device's digital thread: header (UDI, class, lifecycle, risk, real-time lookup badge), under-recall / scope-gap
// banners, the vertical thread timeline, upstream component genealogy with supplier + CoA, 30-day health, complaints
// and alerts. Patients appear ONLY as their keyed-hash token.
import {
  Activity, BadgeCheck, BellRing, Building2, CircleDot, ClipboardCheck, Cpu, Factory, FileWarning, FlaskConical, HeartPulse,
  ShieldAlert, Timer, Truck, Undo2, Zap, type LucideIcon,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, Tooltip, XAxis, YAxis } from "recharts";
import {
  AXIS, ChartCard, ChartFrame, CoaChip, EntityChip, GRID, GdprChip, HealthChip, LifecycleChip, RiskBandChip, SeverityChip, SimpleTable, Swatches, TOOLTIP, chartAnim, flag, fmtDay, fmtMs, fmtNum, fmtTs, labelOf, shortDay, useChartColors, type Col, selectCls,
} from "@/components/domain";
import { sourceMeta } from "@/components/shell/SourcePill";
import { Card, Chip, cx, type Tone } from "@/components/ui";
import { toNum } from "@/lib/format";
import { str } from "@/lib/safe";
import type { Envelope, Row } from "@/lib/types";
import {
  availableMetrics, countTree, drivers, kindOf, missedByQms, recallIds, sagThreshold, upstreamTree, type DeviceTrace, type Kind, type LotNode,
} from "./model";

const KIND: Record<Kind, { icon: LucideIcon; tone: Tone; label: string }> = {
  mfg: { icon: Factory, tone: "neutral", label: "Manufacturing" },
  test: { icon: FlaskConical, tone: "neutral", label: "Final test" },
  ship: { icon: Truck, tone: "azure", label: "Shipment" },
  install: { icon: Building2, tone: "teal", label: "Installation" },
  implant: { icon: HeartPulse, tone: "primary", label: "Implant" },
  telemetry: { icon: Activity, tone: "teal", label: "Telemetry" },
  alert: { icon: BellRing, tone: "warning", label: "Telemetry alert" },
  complaint: { icon: FileWarning, tone: "danger", label: "Complaint" },
  recall: { icon: ShieldAlert, tone: "lava", label: "Recall" },
  capa: { icon: ClipboardCheck, tone: "info", label: "CAPA" },
  firmware: { icon: Cpu, tone: "info", label: "Firmware" },
  return: { icon: Undo2, tone: "neutral", label: "Return" },
  risk: { icon: Timer, tone: "warning", label: "Risk prediction" },
  other: { icon: CircleDot, tone: "neutral", label: "Event" },
};

export function DeviceView({ t, envelope }: { t: DeviceTrace; envelope?: Envelope<unknown> }) {
  const d = t.device;
  const serial = str(d.serial_number);
  const recIds = recallIds(d, t.recalls);
  const missed = missedByQms(t.recalls);
  const underRecall = flag(d.under_recall) || t.recalls.some((r) => flag(r.in_qms_scope));
  return (
    <div className="space-y-5" data-testid="device-view" data-serial={serial}>
      <DeviceHeader t={t} envelope={envelope} />

      {underRecall && (
        <div role="alert" data-testid="under-recall-banner" className="flex flex-wrap items-center gap-2 rounded-xl border border-destructive/50 bg-destructive/10 px-4 py-3">
          <ShieldAlert size={18} className="text-destructive" aria-hidden />
          <span className="text-ui-md font-bold text-destructive">Under recall</span>
          {recIds.map((id) => <EntityChip key={id} type="recall" id={id} />)}
          <span className="text-ui-sm text-muted-foreground">
            {t.recalls.filter((r) => flag(r.in_qms_scope)).map((r) => `${labelOf(r.lifecycle_status)} at ${str(r.customer_name, str(r.customer_id))} (${str(r.country_code)})`).slice(0, 1).join("")}
          </span>
        </div>
      )}
      {missed.length > 0 && (
        <div role="alert" data-testid="missed-scope-banner" className="rounded-xl border border-destructive/60 bg-destructive/10 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <ShieldAlert size={18} className="text-destructive" aria-hidden />
            <span className="text-ui-md font-bold text-destructive">Missed by the QMS-declared recall scope</span>
            {missed.map((r) => <EntityChip key={str(r.recall_id)} type="recall" id={str(r.recall_id)} />)}
          </div>
          <p className="mt-1 text-ui-sm text-muted-foreground">
            Genealogy links this unit's lot <span className="num text-foreground">{str(d.finished_lot_id)}</span> to the recall's trigger component lot, but the lot is
            not in the scope the QMS declared. This is a suspected scope gap to review in Recall Impact, not an automatic recall decision.
          </p>
        </div>
      )}

      <div className="grid gap-5 xl:grid-cols-[1.1fr_1fr]">
        <Card title="Digital thread" subtitle="Every event for this unit, oldest first: manufacturing → test → shipment → installation / implant → telemetry → complaints → recall.">
          <Timeline rows={t.timeline} />
        </Card>
        <div className="space-y-5">
          <Card title="Component genealogy" subtitle="Upstream lots this unit was built from (sub-assemblies, then purchased components) with supplier and CoA result.">
            <Genealogy rows={t.upstream} rootLot={str(d.finished_lot_id)} />
          </Card>
          <RiskCard risk={t.risk} />
        </div>
      </div>

      <HealthCard t={t} envelope={envelope} />

      <div className="grid gap-5 xl:grid-cols-2">
        <ChartCard title="Complaints" subtitle="QMS complaints linked to this unit by serial (or by its lot when the serial was not reported)." envelopes={[envelope]}
          empty={!t.complaints.length} emptyTitle="No complaint linked to this unit" testId="device-complaints">
          <SimpleTable rows={t.complaints} rowKey={(r) => str(r.complaint_id)} caption="Complaints for this device" rowTestId={(r) => `complaint-${str(r.complaint_id)}`}
            cols={COMPLAINT_COLS} />
        </ChartCard>
        <ChartCard title="Telemetry alerts" subtitle="Rule-based alerts from the streaming job for this unit." envelopes={[envelope]}
          empty={!t.alerts.length} emptyTitle={flag(d.monitored) ? "No alert for this unit" : "Not enrolled in remote monitoring"} testId="device-alerts">
          <SimpleTable rows={t.alerts} rowKey={(r) => str(r.alert_id)} caption="Telemetry alerts for this device" cols={ALERT_COLS} />
        </ChartCard>
      </div>
    </div>
  );
}

const COMPLAINT_COLS: Col<Row>[] = [
  { key: "id", header: "Complaint", render: (r) => <><div className="num whitespace-nowrap font-semibold">{str(r.complaint_id)}</div><div className="text-ui-2xs text-muted-foreground">received {fmtDay(r.received_date)} · linked by {labelOf(r.linked_by)}</div></> },
  { key: "fm", header: "Failure mode", render: (r) => <><div className="num">{str(r.failure_mode_code)}</div><div className="text-ui-2xs text-muted-foreground">{str(r.failure_mode_desc)}</div></> },
  { key: "p", header: "Patient involvement", render: (r) => labelOf(r.patient_involvement) },
  { key: "rep", header: "Report", render: (r) => flag(r.reportable) ? <Chip tone="warning">{str(r.report_type, "reportable")} · due {fmtDay(r.report_due_date)}</Chip> : <span className="text-muted-foreground">not reportable</span> },
  { key: "s", header: "Investigation", render: (r) => <span className="text-ui-xs">{labelOf(r.investigation_status)}{str(r.capa_id) ? ` · ${str(r.capa_id)}` : ""}</span> },
];

const ALERT_COLS: Col<Row>[] = [
  { key: "rule", header: "Rule", render: (r) => <><div className="font-semibold">{labelOf(r.rule_code)}</div><div className="text-ui-2xs text-muted-foreground">{fmtTs(r.window_start)}</div></> },
  { key: "sev", header: "Severity", render: (r) => <SeverityChip value={r.severity} /> },
  { key: "v", header: "Value / threshold", align: "right", render: (r) => `${fmtNum(r.metric_value, 2)} / ${fmtNum(r.threshold, 2)}` },
  { key: "n", header: "Events", align: "right", render: (r) => str(r.event_count, "—") },
];

function DeviceHeader({ t, envelope }: { t: DeviceTrace; envelope?: Envelope<unknown> }) {
  const d = t.device;
  const src = sourceMeta(envelope?.source);
  const implanted = str(d.patient_token);
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{str(d.product_family, str(d.product_code))}</div>
          <h2 className="num mt-0.5 break-all text-ui-2xl font-semibold" data-testid="device-serial">{str(d.serial_number)}</h2>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <LifecycleChip value={d.lifecycle_status} />
            <HealthChip value={d.health_status} />
            {t.risk && <RiskBandChip value={t.risk.risk_band} />}
            <Chip tone="neutral" title="US FDA class / EU MDR class">Class {str(d.us_class, "—")} US · {str(d.eu_class, "—")} EU</Chip>
            {d.udi_valid !== undefined && d.udi_valid !== null && (
              flag(d.udi_valid)
                ? <Chip tone="success" icon={<BadgeCheck size={11} aria-hidden />}>UDI valid</Chip>
                : <Chip tone="danger" icon={<ShieldAlert size={11} aria-hidden />}>UDI check digit invalid</Chip>
            )}
          </div>
        </div>
        <div data-testid="lookup-badge" className="inline-flex items-center gap-1.5 rounded-full border border-teal/40 bg-teal/10 px-3 py-1 text-ui-xs font-semibold text-teal"
          title="Server-side time to assemble this whole thread (all joins), from the tier that served it">
          <Zap size={12} aria-hidden /> real-time lookup · <span className="num">{fmtMs(t.lookupMs)}</span> · {src.label}
        </div>
      </div>
      <dl className="mt-4 grid gap-x-6 gap-y-2 text-ui-sm sm:grid-cols-2 xl:grid-cols-4">
        <Fact label="UDI-DI (GTIN)"><span className="num">{str(d.udi_di, "—")}</span></Fact>
        <Fact label="UDI-PI"><span className="num break-all">{str(d.udi_pi, "—")}</span></Fact>
        <Fact label="Finished lot">{str(d.finished_lot_id) ? <EntityChip type="lot" id={str(d.finished_lot_id)} /> : "—"}</Fact>
        <Fact label="Plant · line">{str(d.plant_id, "—")} · {str(d.line_id, "—")}</Fact>
        <Fact label="Manufactured · expiry">{fmtDay(d.mfg_date)} · {fmtDay(d.expiry_date)}</Fact>
        <Fact label="Firmware (shipped → current)"><span className="num">{str(d.shipped_firmware, "—")} → {str(d.current_firmware, "—")}</span></Fact>
        <Fact label="Customer">
          <span className="inline-flex flex-wrap items-center gap-1">{str(d.customer_name, str(d.customer_id, "—"))} <span className="num text-muted-foreground">{str(d.country_code)}</span> <GdprChip on={flag(d.gdpr_scope)} /></span>
        </Fact>
        <Fact label={implanted ? "Implanted" : "Installed"}>
          {implanted ? <span className="inline-flex flex-wrap items-center gap-1">{fmtDay(d.implant_date)} <EntityChip type="patient" id={implanted} link={false} /></span> : fmtDay(d.install_date)}
        </Fact>
      </dl>
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 min-w-0">{children}</dd>
    </div>
  );
}

function Timeline({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="text-ui-sm text-muted-foreground">No events recorded for this unit.</p>;
  return (
    <ol className="relative ml-2 border-l border-border" data-testid="timeline">
      {rows.map((r, i) => {
        const k = kindOf(r.kind);
        const m = KIND[k];
        const Icon = m.icon;
        return (
          <li key={i} className="relative pb-4 pl-6 last:pb-0" data-testid={`timeline-${k}`}>
            <span className={cx("absolute -left-[11px] top-0 grid h-[22px] w-[22px] place-items-center rounded-full border bg-card",
              m.tone === "danger" ? "border-destructive text-destructive" : m.tone === "warning" ? "border-warning text-warning" : m.tone === "lava" ? "border-lava text-lava" : "border-border text-muted-foreground")}>
              <Icon size={12} aria-hidden />
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <Chip tone={m.tone}>{m.label}</Chip>
              <span className="num text-ui-xs text-muted-foreground">{fmtTs(r.ts)}</span>
            </div>
            <div className="mt-1 text-ui-sm font-semibold">{str(r.title)}</div>
            {str(r.detail) && <div className="text-ui-xs text-muted-foreground">{str(r.detail)}</div>}
          </li>
        );
      })}
    </ol>
  );
}

function Genealogy({ rows, rootLot }: { rows: Row[]; rootLot: string }) {
  const tree = useMemo(() => upstreamTree(rows, rootLot), [rows, rootLot]);
  if (!rootLot) return <p className="text-ui-sm text-muted-foreground">No finished lot on this unit.</p>;
  const n = countTree(tree);
  return (
    <div data-testid="genealogy-tree">
      <div className="mb-2 flex flex-wrap items-center gap-2 text-ui-xs text-muted-foreground">
        <EntityChip type="lot" id={rootLot} /> built from <span className="num text-foreground">{n}</span> upstream lot{n === 1 ? "" : "s"}
      </div>
      {n === 0 ? <p className="text-ui-sm text-muted-foreground">No upstream genealogy recorded for this lot.</p> : <TreeList nodes={tree.children} />}
    </div>
  );
}

function TreeList({ nodes }: { nodes: LotNode[] }) {
  return (
    <ul className="space-y-1.5 border-l border-border pl-3">
      {nodes.map((c) => (
        <li key={c.id} data-testid={`upstream-${c.id}`}>
          <div className="flex flex-wrap items-center gap-1.5 text-ui-xs">
            <EntityChip type="lot" id={c.id} />
            <span className="num text-muted-foreground">{c.material}</span>
            {c.type && <Chip tone="neutral">{c.type === "ROH" ? "component" : c.type === "HALB" ? "sub-assembly" : c.type}</Chip>}
            {c.supplier && <span className="inline-flex items-center gap-1"><Building2 size={11} aria-hidden className="text-muted-foreground" />{c.supplierName || c.supplier}</span>}
            {c.coa && c.coa.toUpperCase() !== "NA" && <CoaChip value={c.coa} />}
          </div>
          {c.children.length > 0 && <div className="mt-1.5"><TreeList nodes={c.children} /></div>}
        </li>
      ))}
    </ul>
  );
}

function RiskCard({ risk }: { risk: Row | null }) {
  if (!risk) {
    return (
      <Card title="Failure risk" subtitle="Champion model score for connected, monitored units.">
        <p className="text-ui-sm text-muted-foreground" data-testid="risk-none">No failure-risk score for this unit (not monitored, or not scored yet).</p>
      </Card>
    );
  }
  const ds = drivers(risk.top_drivers);
  return (
    <Card title="Failure risk" subtitle={`Model ${str(risk.model_name).split(".").pop() ?? ""} v${str(risk.model_version, "—")} · week ending ${fmtDay(risk.week_end)}`}>
      <div className="flex flex-wrap items-center gap-3" data-testid="risk-card">
        <RiskBandChip value={risk.risk_band} />
        <span className="text-ui-xl font-semibold">{fmtNum(risk.risk_score, 2)}</span>
        <span className="text-ui-xs text-muted-foreground">probability of failure in the next 30 days{str(risk.first_high_risk_week) ? ` · first high-risk week ${fmtDay(risk.first_high_risk_week)}` : ""}</span>
        {flag(risk.has_failed) && <Chip tone="danger">failure recorded</Chip>}
      </div>
      {ds.length > 0 && (
        <ul className="mt-3 space-y-1 text-ui-xs" aria-label="Top risk drivers">
          {ds.map((x) => (
            <li key={x.feature} className="flex items-center gap-2">
              <Timer size={11} aria-hidden className="text-muted-foreground" />
              <span className="num">{x.feature}</span>
              <span className="num text-muted-foreground">= {typeof x.value === "number" ? fmtNum(x.value, Math.abs(x.value) < 1 ? 3 : 1) : str(x.value)}</span>
              <span className={cx("ml-auto font-semibold", x.direction === "down" ? "text-success" : "text-warning")}>{x.direction === "down" ? "lowers" : "raises"} risk</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function HealthCard({ t, envelope }: { t: DeviceTrace; envelope?: Envelope<unknown> }) {
  const metrics = useMemo(() => availableMetrics(t.health), [t.health]);
  const [sel, setSel] = useState<string>("");
  const metric = metrics.find((m) => m.key === sel) ?? metrics[0];
  const c = useChartColors();
  const anim = chartAnim();
  const threshold = metric?.key === "battery_v_min" ? sagThreshold(t.alerts) : undefined;
  const data = t.health.map((r) => ({ day: str(r.day), v: toNum(r[metric?.key ?? ""]), alarms: toNum(r.alarm_count) ?? 0 }));
  const alarmDays = data.filter((p) => p.alarms > 0).length;
  return (
    <ChartCard title="Device health — last 30 days" envelopes={[envelope]} testId="device-health" empty={!metrics.length}
      emptyTitle={flag(t.device.monitored) ? "No telemetry in the last 30 days" : "Not enrolled in remote monitoring"}
      subtitle={metric ? `${metric.label}, one point per day${threshold !== undefined ? `; dashed line = battery-sag alert threshold ${fmtNum(threshold, 1)} V` : ""}. Days with alarms are marked.` : undefined}
      actions={metrics.length > 1 ? (
        <>
          <label htmlFor="health-metric" className="sr-only">Health metric</label>
          <select id="health-metric" name="health-metric" value={metric?.key} onChange={(e) => setSel(e.target.value)} className={selectCls}>
            {metrics.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
          </select>
        </>
      ) : undefined}
      footer={metric ? `${data.length} days · ${alarmDays} day${alarmDays === 1 ? "" : "s"} with alarms` : undefined}>
      {metric && (
        <>
          <Swatches items={[
            { label: metric.label, color: c.series[0], kind: "line" },
            { label: "day with alarms", color: c.status.critical, kind: "dot" },
            ...(threshold !== undefined ? [{ label: "alert threshold", color: c.status.critical, kind: "dash" as const }] : []),
          ]} />
          <ChartFrame height={220} testId="health-chart" label={`${metric.label} over the last 30 days`}>
            {(w) => (
              <LineChart width={w} height={220} data={data} margin={{ top: 10, right: 16, left: 0, bottom: 0 }}>
                <CartesianGrid {...GRID} vertical={false} />
                <XAxis dataKey="day" tickFormatter={shortDay} {...AXIS} minTickGap={22} />
                <YAxis {...AXIS} width={48} domain={["auto", "auto"]} tickFormatter={(v: number) => fmtNum(v, metric.digits > 1 ? 1 : metric.digits)} />
                <Tooltip {...TOOLTIP} labelFormatter={(l) => fmtDay(String(l))}
                  formatter={(v) => [`${fmtNum(v, metric.digits)} ${metric.unit}`, metric.label]} />
                {threshold !== undefined && <ReferenceLine y={threshold} stroke={c.status.critical} strokeDasharray="4 3" ifOverflow="extendDomain" />}
                <Line dataKey="v" name={metric.label} stroke={c.series[0]} strokeWidth={2} isAnimationActive={anim} animationDuration={600} connectNulls
                  dot={(p: { cx?: number; cy?: number; index?: number; payload?: { alarms: number } }) => (
                    (p.payload?.alarms ?? 0) > 0 && p.cx !== undefined && p.cy !== undefined
                      ? <circle key={`d${p.index}`} cx={p.cx} cy={p.cy} r={4} fill={c.status.critical} stroke={c.surface} strokeWidth={2} data-testid="alarm-dot" />
                      : <g key={`d${p.index}`} />
                  )}
                  activeDot={{ r: 4, stroke: c.surface, strokeWidth: 2 }} />
              </LineChart>
            )}
          </ChartFrame>
          <details className="mt-2 text-ui-xs">
            <summary className="cursor-pointer text-muted-foreground hover:text-foreground">Table view</summary>
            <div className="mt-2">
              <SimpleTable rows={data as unknown as Row[]} rowKey={(r) => str(r.day)} caption={`${metric.label} by day`} maxHeight={240} dense
                cols={[
                  { key: "d", header: "Day", render: (r) => fmtDay(r.day) },
                  { key: "v", header: `${metric.label} (${metric.unit})`, align: "right", render: (r) => fmtNum(r.v, metric.digits) },
                  { key: "a", header: "Alarms", align: "right", render: (r) => str(r.alarms, "0") },
                ]} />
            </div>
          </details>
        </>
      )}
    </ChartCard>
  );
}

