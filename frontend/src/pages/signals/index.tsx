// /signals — Quality Signals (CONTRACT §11 page 5): an SPC control chart for a selected MES series with rule-violation
// markers and the "SPC flagged on <date> — N weeks before the complaint signal" callout (S2: PP20 · IE1-L2 · SEAL ·
// seal_temp_c), the complaint-signal table (observed vs expected, z, CUSUM, classification, top lots / firmware) with a
// weekly series for the selected row, the NCR Pareto and supplier quality.
import { Radar, TimerReset } from "lucide-react";
import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { Bar, CartesianGrid, ComposedChart, Line, Tooltip, XAxis, YAxis } from "recharts";
import {
  AXIS, BarList, ChartCard, ChartFrame, ClassificationChip, DomainHeader, EntityChip, GRID, PRODUCT_ORDER, RiskTierChip, SimpleTable, Swatches, TOOLTIP, cardState, chartAnim, fmtDay, fmtInt, fmtNum, fmtShare, flag, isoDay, listOf, rowsOf, shortDay, splitList, useChartColors, type Col, selectCls,
} from "@/components/domain";
import { cx } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { firstViolation, pareto, parseSeriesKey, serverLead, seriesKey, seriesLabel, sortCatalog, sortSignals, spcLead, spcPoints } from "./model";
import { SpcChart } from "./SpcChart";

export default function QualitySignals() {
  const [params, setParams] = useSearchParams();
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    setParams(next, { replace: true });
  };

  const cat = useApi<unknown>("/api/signals/spc/catalog");
  const catalog = useMemo(() => sortCatalog(rowsOf(cat.data)), [cat.data]);
  const selKey = params.get("series") ?? (catalog[0] ? seriesKey(catalog[0]) : null);
  const sel = parseSeriesKey(selKey);
  const selRow = catalog.find((r) => seriesKey(r) === selKey);
  const spc = useApi<unknown>(sel ? `/api/signals/spc${qs({ ...sel })}` : null);
  const spcRows = useMemo(() => listOf(spc.data, "points"), [spc.data]);
  const spcSeries = asObject(asObject(spc.data).series);
  const pts = useMemo(() => spcPoints(spcRows), [spcRows]);
  const fv = isoDay(spcSeries.first_violation_date) ?? firstViolation(spcRows, pts);
  const uom = str(spcSeries.uom, str(spcRows[0]?.uom, str(selRow?.uom)));
  const product = str(spcSeries.product_code, str(spcRows[0]?.product_code, str(selRow?.product_code)));

  const sig = useApi<unknown>("/api/signals/complaints");
  const signals = useMemo(() => sortSignals(rowsOf(sig.data)), [sig.data]);
  const fromServer = serverLead(spc.data, product);
  const lead = fromServer === undefined ? spcLead(product, fv, signals) : fromServer ?? undefined;

  const pick = params.get("signal");
  const selSignal = signals.find((s) => `${str(s.product_code)}|${str(s.failure_mode_code)}` === pick) ?? signals.find((s) => flag(s.signal));
  const series = useApi<unknown>(selSignal ? `/api/signals/complaints/series${qs({ product_code: str(selSignal.product_code), failure_mode_code: str(selSignal.failure_mode_code) })}` : null);
  const seriesRows = useMemo(() => rowsOf(series.data).sort((a, b) => str(a.week_start).localeCompare(str(b.week_start))), [series.data]);

  const plants = useMemo(() => Array.from(new Set(catalog.map((r) => str(r.plant_id)).filter(Boolean))).sort(), [catalog]);
  const ncrPlant = params.get("ncr_plant") ?? str(selRow?.plant_id);
  const ncrProduct = params.get("ncr_product") ?? str(selRow?.product_code);
  const ncr = useApi<unknown>(cat.data !== undefined || cat.error ? `/api/signals/ncr-pareto${qs({ plant_id: ncrPlant === "all" ? "" : ncrPlant, product_code: ncrProduct === "all" ? "" : ncrProduct })}` : null);
  const bars = useMemo(() => pareto(listOf(ncr.data, "pareto")), [ncr.data]);
  const sup = useApi<unknown>("/api/signals/suppliers");
  const suppliers = useMemo(() => rowsOf(sup.data), [sup.data]);
  const c = useChartColors();

  return (
    <div className="space-y-5" data-testid="page-signals">
      <DomainHeader eyebrow="Quality Intelligence" title="Quality Signals" envelopes={[cat.envelope, spc.envelope, sig.envelope, ncr.envelope, sup.envelope]}
        purpose="Catch quality issues before customers do: SPC on MES process data, complaint signal detection, NCR Pareto and supplier quality — signals to investigate, not confirmed causes." />

      <ChartCard title="SPC control chart" envelopes={[cat.envelope, spc.envelope]} {...cardState(cat, spc)} height={300}
        empty={!pts.length} emptyTitle={catalog.length ? "No points for this series" : "No SPC series"} testId="spc-card"
        subtitle={selRow ? `${seriesLabel(selRow)} · ${str(selRow.plant_id)} · ${fmtInt(selRow.violations)} violating days` : "Daily subgroup means of an MES process parameter against limits from its first 90 days."}
        actions={catalog.length > 0 && (
          <>
            <label htmlFor="spc-series" className="sr-only">SPC series</label>
            <select id="spc-series" name="spc-series" value={selKey ?? ""} onChange={(e) => set({ series: e.target.value, ncr_plant: null, ncr_product: null })} className={selectCls}>
              {catalog.map((r) => <option key={seriesKey(r)} value={seriesKey(r)}>{seriesLabel(r)} · {fmtInt(r.violations)} violations</option>)}
            </select>
          </>
        )}>
        {fv && (
          <div data-testid="spc-lead-callout" className={cx("mb-3 flex items-start gap-2 rounded-lg border px-3 py-2", lead ? "border-success/45 bg-success/10" : "border-warning/45 bg-warning/10")}>
            <TimerReset size={16} className={cx("mt-0.5 shrink-0", lead ? "text-success" : "text-warning")} aria-hidden />
            <div className="min-w-0 text-ui-sm">
              {lead ? (
                <>
                  <div className="font-semibold">SPC flagged on {fmtDay(fv)} — {lead.weeks} week{lead.weeks === 1 ? "" : "s"} before the complaint signal</div>
                  <div className="text-ui-xs text-muted-foreground">
                    The first rule violation on this series came {fmtInt(lead.days)} days before {str(lead.signal.product_code)} · {str(lead.signal.failure_mode_code)} complaints first signalled (week of {fmtDay(lead.signalWeek)}).
                    Acting on the SPC signal is the proactive path; the link between the two is a suspected one to investigate.
                  </div>
                </>
              ) : (
                <div className="font-semibold">SPC flagged on {fmtDay(fv)} — no later complaint signal for {product || "this product"} yet</div>
              )}
            </div>
          </div>
        )}
        <SpcChart points={pts} uom={uom} firstViolation={fv} />
      </ChartCard>

      <ChartCard title="Complaint signals" envelopes={[sig.envelope]} {...cardState(sig)} empty={!signals.length} emptyTitle="No complaint signal rows" testId="signals-table"
        subtitle="Latest week per product × failure mode: observed complaints vs the expected rate (z-score) with a CUSUM accumulator. Classification shows where complaints concentrate — lots, a firmware version, or neither. Select a row for its weekly series.">
        <SimpleTable rows={signals} caption="Complaint signals" rowKey={(r) => `${str(r.product_code)}|${str(r.failure_mode_code)}`}
          rowTestId={(r) => `signal-${str(r.product_code)}-${str(r.failure_mode_code)}`}
          onRowClick={(r) => set({ signal: `${str(r.product_code)}|${str(r.failure_mode_code)}` })}
          rowClass={(r) => selSignal === r && "bg-accent/50"} cols={SIGNAL_COLS} />
      </ChartCard>

      {selSignal && (
        <ChartCard title={`Weekly complaints · ${str(selSignal.product_code)} · ${str(selSignal.failure_mode_code)}`} envelopes={[series.envelope]} {...cardState(series)}
          empty={!seriesRows.length} height={220} testId="signal-series"
          subtitle="Observed complaints per week (bars) against the expected count (line) on the same scale; weeks flagged as a signal are darker.">
          <Swatches items={[{ label: "observed (signal week)", color: c.series[1] }, { label: "observed", color: c.muted }, { label: "expected", color: c.series[0], kind: "line" }]} />
          <ChartFrame height={220} label="Weekly observed vs expected complaints">
            {(w) => (
              <ComposedChart width={w} height={220} data={seriesRows} margin={{ top: 8, right: 12, left: -8, bottom: 0 }} barCategoryGap="22%">
                <CartesianGrid {...GRID} vertical={false} />
                <XAxis dataKey="week_start" tickFormatter={shortDay} {...AXIS} minTickGap={20} />
                <YAxis {...AXIS} width={40} allowDecimals={false} />
                <Tooltip {...TOOLTIP} labelFormatter={(l) => `Week of ${fmtDay(String(l))}`} formatter={(v, name) => [fmtNum(v, String(name) === "expected" ? 1 : 0), String(name)]} />
                <Bar dataKey="observed" name="observed" isAnimationActive={chartAnim()} radius={[4, 4, 0, 0]} maxBarSize={24}
                  shape={(p: unknown) => {
                    const b = p as { x: number; y: number; width: number; height: number; payload?: Row; index?: number };
                    return <rect key={`b${b.index}`} x={b.x} y={b.y} width={b.width} height={Math.max(0, b.height)} rx={3} fill={flag(b.payload?.signal) ? c.series[1] : c.muted} />;
                  }} />
                <Line dataKey="expected" name="expected" stroke={c.series[0]} strokeWidth={2} dot={false} isAnimationActive={chartAnim()} />
              </ComposedChart>
            )}
          </ChartFrame>
        </ChartCard>
      )}

      <div className="grid gap-5 xl:grid-cols-[1fr_1.2fr]">
        <ChartCard title="NCR Pareto" envelopes={[ncr.envelope]} {...cardState(ncr)} empty={!bars.length} emptyTitle="No NCRs for this selection" testId="ncr-pareto"
          subtitle="Nonconformance reports by defect code, largest first, with the cumulative share."
          actions={(
            <>
              <label htmlFor="ncr-plant" className="sr-only">NCR plant</label>
              <select id="ncr-plant" name="ncr-plant" value={ncrPlant || "all"} onChange={(e) => set({ ncr_plant: e.target.value })} className={selectCls}>
                <option value="all">All plants</option>
                {plants.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
              <label htmlFor="ncr-product" className="sr-only">NCR product</label>
              <select id="ncr-product" name="ncr-product" value={ncrProduct || "all"} onChange={(e) => set({ ncr_product: e.target.value })} className={selectCls}>
                <option value="all">All products</option>
                {PRODUCT_ORDER.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </>
          )}>
          <BarList testId="pareto" labelRender={(k) => <span className="num">{k}</span>}
            items={bars.map((b) => ({
              key: b.defect, value: b.ncrs, display: `${fmtInt(b.ncrs)} · cum ${fmtShare(b.cumShare, 0)}`,
              hint: `${b.defect}: ${fmtInt(b.ncrs)} NCRs, ${fmtInt(b.qty)} units affected, cumulative ${fmtShare(b.cumShare, 0)}`,
            }))} />
        </ChartCard>
        <ChartCard title="Supplier quality" envelopes={[sup.envelope]} {...cardState(sup)} empty={!suppliers.length} testId="supplier-quality"
          subtitle="Incoming CoA results, NCRs and downstream impact traced back through genealogy, with the risk tier.">
          <SimpleTable rows={suppliers} caption="Supplier quality" rowKey={(r) => str(r.supplier_id)} rowTestId={(r) => `supplier-${str(r.supplier_id)}`} cols={SUPPLIER_COLS} />
        </ChartCard>
      </div>
    </div>
  );
}

const SIGNAL_COLS: Col<Row>[] = [
  { key: "p", header: "Product · failure mode", render: (r) => <><div className="num font-semibold">{str(r.product_code)}</div><div className="num text-ui-2xs text-muted-foreground">{str(r.failure_mode_code)}</div></> },
  { key: "c", header: "Classification", render: (r) => (flag(r.signal) ? <ClassificationChip value={r.classification} /> : <span className="inline-flex items-center gap-1 text-ui-xs text-muted-foreground"><Radar size={11} aria-hidden /> below threshold</span>) },
  { key: "o", header: "Observed / expected", align: "right", render: (r) => `${fmtInt(r.observed)} / ${fmtNum(r.expected, 1)}` },
  { key: "z", header: "z", align: "right", render: (r) => fmtNum(r.z_score, 1) },
  { key: "cu", header: "CUSUM", align: "right", render: (r) => fmtNum(r.cusum, 1) },
  { key: "f", header: "First signal week", render: (r) => <span className="whitespace-nowrap">{fmtDay(r.first_signal_week)}</span> },
  { key: "t", header: "Concentration", render: (r) => {
    if (str(r.classification) === "FIRMWARE_RELATED") {
      return <span className="inline-flex flex-wrap items-center gap-1 text-ui-xs">firmware <EntityChip type="firmware" id={str(r.top_firmware)} link={false} /> {fmtShare(r.firmware_concentration, 0)}</span>;
    }
    const lots = splitList(r.top_lots).slice(0, 3);
    return lots.length
      ? <span className="inline-flex flex-wrap items-center gap-1 text-ui-xs">{lots.map((l) => <EntityChip key={l} type="lot" id={l} />)} {fmtShare(r.lot_concentration, 0)} in top lots</span>
      : <span className="text-muted-foreground">—</span>;
  } },
];

const SUPPLIER_COLS: Col<Row>[] = [
  { key: "s", header: "Supplier", render: (r) => <><div className="font-semibold">{str(r.supplier_name, str(r.supplier_id))}</div><div className="num text-ui-2xs text-muted-foreground">{str(r.supplier_id)} · {str(r.country_code)}</div></> },
  { key: "t", header: "Risk", render: (r) => <RiskTierChip value={r.risk_tier} /> },
  { key: "l", header: "Lots received", align: "right", render: (r) => fmtInt(r.lots_received) },
  { key: "f", header: "CoA fail", align: "right", render: (r) => fmtInt(r.coa_fail) },
  { key: "cc", header: "CoA concession", align: "right", render: (r) => fmtInt(r.coa_concession) },
  { key: "n", header: "NCRs", align: "right", render: (r) => fmtInt(r.ncr_count) },
  { key: "dc", header: "Downstream complaints", align: "right", render: (r) => fmtInt(r.downstream_complaints) },
  { key: "ur", header: "Units under recall", align: "right", render: (r) => fmtInt(r.downstream_units_under_recall) },
];
