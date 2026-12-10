// /predictive — Predictive Failure (CONTRACT §11 page 6): the champion model card (UC model + version, test ROC-AUC,
// PR-AUC, precision@k), permutation feature importance, risk distribution by band × product, the at-risk device list
// (HIGH first, linking to Device Trace) and the lead-time histogram ("flagged N days before the complaint").
import { BrainCircuit, Crosshair, Gauge, Target, Timer } from "lucide-react";
import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, LabelList, Tooltip, XAxis, YAxis } from "recharts";
import {
  AXIS, BarList, ChartCard, ChartFrame, DomainHeader, EntityChip, ErrorCard, GRID, KpiRow, KpiTile, PRODUCT_ORDER, RiskBandChip, SimpleTable, SkeletonKpis, TOOLTIP, cardState, chartAnim, flag, fmtDay, fmtInt, fmtNum, fmtShare, fmtTs, parseDrivers, rowsOf, useChartColors, type Col, selectCls,
} from "@/components/domain";
import { Chip } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { toNum } from "@/lib/format";
import { str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { asSummary, bandMatrix, kOf, leadBins, leadStats, metric, sortDevices } from "./model";

const BANDS = ["HIGH", "MEDIUM", "LOW"] as const;

export default function PredictiveFailure() {
  const [params, setParams] = useSearchParams();
  const band = params.get("band") ?? "HIGH";
  const product = params.get("product") ?? "";
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };

  const sum = useApi<unknown>("/api/predictive/summary");
  const s = useMemo(() => asSummary(sum.data), [sum.data]);
  const dev = useApi<unknown>(`/api/predictive/devices${qs({ risk_band: band === "all" ? "" : band, product_code: product, limit: 200 })}`);
  const devices = useMemo(() => sortDevices(rowsOf(dev.data)), [dev.data]);
  const roc = metric(s.metrics, "roc_auc");
  const pr = metric(s.metrics, "pr_auc");
  const pk = metric(s.metrics, "precision_at_k");
  const rocTrain = metric(s.metrics, "roc_auc", "train");
  const prTrain = metric(s.metrics, "pr_auc", "train");
  const matrix = useMemo(() => bandMatrix(s.distribution), [s.distribution]);
  const maxShare = Math.max(0, ...matrix.map((r) => r.highShare));
  const bins = useMemo(() => leadBins(s.leadRows), [s.leadRows]);
  const stats = leadStats(s.leadSummary, s.leadRows);
  const trainedAt = s.metrics.map((m) => str(m.trained_at)).find(Boolean);
  const modelName = str(s.champion.model_name);
  const has = sum.data !== undefined;
  const c = useChartColors();
  const anim = chartAnim();

  return (
    <div className="space-y-5" data-testid="page-predictive">
      <DomainHeader eyebrow="Quality Intelligence" title="Predictive Failure" envelopes={[sum.envelope, dev.envelope]}
        purpose="A failure model on telemetry + manufacturing features (MLflow, Unity Catalog champion alias) scores every monitored device weekly, so field service can act before a device fails." />

      {!has && sum.loading && <SkeletonKpis n={4} />}
      {!has && sum.error !== undefined && <ErrorCard error={sum.error} onRetry={sum.reload} title="Could not load the model summary" />}

      {has && (
        <section className="glass rounded-xl p-4" data-testid="model-card" aria-label="Model card">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground"><BrainCircuit size={14} aria-hidden /> Champion model</div>
              <div className="num mt-1 break-all text-ui-lg font-semibold" data-testid="model-name">{modelName || "—"}</div>
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-ui-xs text-muted-foreground">
                <Chip tone="teal">version {str(s.champion.model_version, "—")}</Chip>
                <Chip tone="success">alias champion</Chip>
                {trainedAt && <span>trained {fmtTs(trainedAt)}</span>}
                <span>· time-based split: the test set is the most recent weeks, never seen in training</span>
              </div>
            </div>
          </div>
          <KpiRow className="mt-3" cols={4}>
            <KpiTile compact label="Test ROC-AUC" icon={<Gauge size={13} aria-hidden />} value={fmtNum(roc.value, 3)} testId="metric-roc" sub={`train ${fmtNum(rocTrain.value, 3)}`} />
            <KpiTile compact label="Test PR-AUC" icon={<Crosshair size={13} aria-hidden />} value={fmtNum(pr.value, 3)} testId="metric-pr" sub={`train ${fmtNum(prTrain.value, 3)} · failures are rare, so PR-AUC is the stricter score`} />
            <KpiTile compact label={`Test precision@${kOf(pk.name) ?? "k"}`} icon={<Target size={13} aria-hidden />} value={fmtShare(pk.value, 0)} testId="metric-pk"
              sub={`of the ${kOf(pk.name) ?? "k"} highest-risk devices, the share that failed within 30 days`} />
            <KpiTile compact label="Median lead time" icon={<Timer size={13} aria-hidden />} value={stats.median !== undefined ? `${fmtInt(stats.median)} days` : "—"} testId="metric-lead"
              sub={`${fmtShare(stats.share7, 0)} of failed devices were HIGH risk ≥ 7 days ahead`} />
          </KpiRow>
        </section>
      )}

      <div className="grid gap-5 xl:grid-cols-2">
        <ChartCard title="Feature importance" envelopes={[sum.envelope]} {...cardState(sum)} empty={!s.importance.length} testId="importance"
          subtitle="Permutation importance on the test split: how much the score drops when a feature is shuffled.">
          <BarList testId="importance-bars" wideLabels labelRender={(k) => <span className="num" title={k}>{k}</span>}
            items={s.importance.slice(0, 12).map((r) => ({ key: str(r.feature), value: toNum(r.importance) ?? 0, display: fmtNum(r.importance, 3) }))} />
        </ChartCard>

        <ChartCard title="Lead time before failure" envelopes={[sum.envelope]} {...cardState(sum)} empty={!s.leadRows.length} testId="lead-time"
          subtitle="Days from a device's first HIGH-risk week to its recorded failure, for failed devices (S1 battery units included).">
          <div data-testid="lead-callout" className="mb-2 flex items-center gap-2 rounded-lg border border-success/45 bg-success/10 px-3 py-2 text-ui-sm">
            <Timer size={15} className="text-success" aria-hidden />
            <span><span className="font-semibold">Median: flagged {fmtInt(stats.median)} days before the failure complaint</span> <span className="text-muted-foreground">· {fmtInt(stats.n)} failed devices</span></span>
          </div>
          {stats.s1Failed !== undefined && stats.s1Failed > 0 && (
            <p className="mb-2 text-ui-xs text-muted-foreground" data-testid="lead-s1">
              Battery cell-lot units (S1): {fmtInt(stats.s1Failed)} failed · median lead {fmtInt(stats.s1Median)} days · {fmtShare(stats.s1Share7, 0)} were HIGH risk at least 7 days before their complaint.
            </p>
          )}
          <ChartFrame height={200} testId="lead-histogram" label="Histogram of lead days">
            {(w) => (
              <BarChart width={w} height={200} data={bins} margin={{ top: 18, right: 8, left: -12, bottom: 0 }} barCategoryGap="18%">
                <CartesianGrid {...GRID} vertical={false} />
                <XAxis dataKey="label" {...AXIS} interval={0} />
                <YAxis {...AXIS} width={40} allowDecimals={false} />
                <Tooltip {...TOOLTIP} formatter={(v) => [`${fmtInt(v)} devices`, "failed devices"]} />
                <Bar dataKey="n" name="failed devices" fill={c.series[0]} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={anim}>
                  <LabelList dataKey="n" position="top" fill="hsl(var(--muted-foreground))" fontSize={10} formatter={(v: unknown) => ((toNum(v) ?? 0) > 0 ? String(v) : "")} />
                </Bar>
              </BarChart>
            )}
          </ChartFrame>
        </ChartCard>
      </div>

      <ChartCard title="Risk distribution" envelopes={[sum.envelope]} {...cardState(sum)} empty={!matrix.length} testId="risk-distribution"
        subtitle="Monitored devices by risk band and product at the latest scoring week. The bar compares each product's HIGH-risk share (longest = highest share).">
        <SimpleTable rows={matrix} caption="Devices by risk band and product" rowKey={(r) => r.product} rowTestId={(r) => `band-${r.product}`}
          cols={[
            { key: "p", header: "Product", render: (r) => <span className="num font-semibold">{r.product}</span> },
            ...BANDS.map((b) => ({ key: b, header: <RiskBandChip value={b} />, align: "right" as const, render: (r: (typeof matrix)[number]) => fmtInt(r[b]) })),
            { key: "t", header: "Devices", align: "right", render: (r) => fmtInt(r.total) },
            { key: "s", header: "HIGH share", render: (r) => (
              <span className="flex items-center gap-2">
                <span className="h-[10px] rounded-r-[4px]" style={{ width: `${maxShare > 0 ? Math.max(1.5, (100 * r.highShare) / maxShare) : 0}%`, background: c.status.critical }} aria-hidden />
                <span className="num text-ui-xs">{fmtShare(r.highShare, 1)}</span>
              </span>
            ) },
          ]} />
      </ChartCard>

      <ChartCard title="At-risk devices" envelopes={[dev.envelope]} {...cardState(dev)} empty={!devices.length} emptyTitle="No device in this band" testId="risk-devices"
        subtitle="Latest score per device, HIGH first. Open a serial for its full thread and telemetry."
        actions={(
          <>
            <label htmlFor="risk-band" className="sr-only">Risk band</label>
            <select id="risk-band" name="risk-band" value={band} onChange={(e) => set("band", e.target.value)} className={selectCls}>
              <option value="HIGH">High risk</option>
              <option value="MEDIUM">Medium risk</option>
              <option value="LOW">Low risk</option>
              <option value="all">All bands</option>
            </select>
            <label htmlFor="risk-product" className="sr-only">Product</label>
            <select id="risk-product" name="risk-product" value={product} onChange={(e) => set("product", e.target.value)} className={selectCls}>
              <option value="">All products</option>
              {PRODUCT_ORDER.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </>
        )}>
        <SimpleTable rows={devices} caption="At-risk devices" rowKey={(r) => str(r.serial_number)} rowTestId={(r) => `risk-${str(r.serial_number)}`} cols={DEVICE_COLS} maxHeight={460} />
      </ChartCard>
    </div>
  );
}

const DEVICE_COLS: Col<Row>[] = [
  { key: "s", header: "Serial", render: (r) => <EntityChip type="serial" id={str(r.serial_number)} /> },
  { key: "p", header: "Product · lot", render: (r) => <><div className="num">{str(r.product_code)}</div><div className="num text-ui-2xs text-muted-foreground">{str(r.finished_lot_id)}</div></> },
  { key: "c", header: "Country", render: (r) => <span className="num">{str(r.country_code, "—")}</span> },
  { key: "b", header: "Band", render: (r) => <RiskBandChip value={r.risk_band} /> },
  { key: "sc", header: "Score", align: "right", render: (r) => fmtNum(r.risk_score, 2) },
  { key: "d", header: "Top drivers", render: (r) => {
    const ds = parseDrivers(r.top_drivers).slice(0, 2);
    return ds.length ? <span className="num text-ui-2xs">{ds.map((d) => `${d.feature} ${d.direction === "down" ? "↓" : "↑"}`).join(" · ")}</span> : <span className="text-muted-foreground">—</span>;
  } },
  { key: "f", header: "First HIGH week", render: (r) => <span className="whitespace-nowrap">{fmtDay(r.first_high_risk_week)}</span> },
  { key: "x", header: "Outcome", render: (r) => (flag(r.has_failed) ? <Chip tone="danger">failed</Chip> : <span className="text-ui-xs text-muted-foreground">in service</span>) },
];
