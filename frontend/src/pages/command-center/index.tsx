// /command-center — Quality Command Center (CONTRACT §11 page 2, GET /api/overview): KPI row, monthly complaints per
// 1,000 installed and first-pass yield by product (two charts, one measure each), active complaint signals with their
// classification, recalls with the QMS-vs-genealogy scope gap called out, market exposure by country (GDPR scope
// marked) and the top supplier risks.
import {
  Activity, AlertOctagon, BellRing, Boxes, ClipboardCheck, FileWarning, Gavel, ShieldAlert, Table2, Wifi,
} from "lucide-react";
import { useMemo, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import {
  ChartCard, ClassificationChip, DomainHeader, EntityChip, ErrorCard, GdprChip, KpiRow, KpiTile, RecallClassChip, RiskTierChip, SimpleTable, SkeletonKpis, Swatches, cardState, flag, fmtCompact, fmtDay, fmtInt, fmtMonth, fmtNum, fmtShare, labelOf, splitList, useChartColors, type Col, selectCls,
} from "@/components/domain";
import { Button, cx } from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtPct, toNum } from "@/lib/format";
import { str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { activeSignals, asOverview, openMonth, pivot, productsOf, sortMarket, sortRecalls } from "./model";
import { TrendChart } from "./TrendChart";

export default function CommandCenter() {
  const st = useApi<unknown>("/api/overview");
  const ov = useMemo(() => asOverview(st.data), [st.data]);
  const env = st.envelope;
  const c = useChartColors();
  const [highlight, setHighlight] = useState("all");
  const [showTable, setShowTable] = useState(false);
  const products = useMemo(() => productsOf(ov.monthly), [ov.monthly]);
  const open = openMonth(env?.as_of);
  const cpk = useMemo(() => pivot(ov.monthly, "complaints_per_1k_installed", open), [ov.monthly, open]);
  const fpy = useMemo(() => pivot(ov.monthly, "first_pass_yield", open), [ov.monthly, open]);
  const signals = useMemo(() => activeSignals(ov.signals), [ov.signals]);
  const recalls = useMemo(() => sortRecalls(ov.recalls), [ov.recalls]);
  const market = useMemo(() => sortMarket(ov.market), [ov.market]);
  const k = ov.kpis;
  const card = cardState(st);
  const has = st.data !== undefined;

  return (
    <div className="space-y-5" data-testid="page-command-center">
      <DomainHeader eyebrow="Overview" title="Quality Command Center" envelopes={[env]}
        purpose="Where quality stands across the six device families: complaint rates, yield, active signals, recalls and market exposure, from one governed lakehouse." />

      {!has && st.loading && <SkeletonKpis n={5} />}
      {!has && st.error !== undefined && <ErrorCard error={st.error} onRetry={st.reload} title="Could not load the command center" />}

      {has && (
        <KpiRow testId="cc-kpis">
          <KpiTile label="Units in market" icon={<Boxes size={14} aria-hidden />} value={fmtCompact(k.units_in_market)} testId="kpi-units"
            sub="Serialized units shipped, installed or implanted" />
          <KpiTile label="Monitored devices" icon={<Wifi size={14} aria-hidden />} value={fmtCompact(k.monitored_devices)} testId="kpi-monitored"
            sub="Connected units enrolled in remote monitoring" />
          <KpiTile label="Complaints, last 12 months" icon={<FileWarning size={14} aria-hidden />} value={fmtCompact(k.complaints_12m)} testId="kpi-complaints"
            sub={`${fmtNum(k.complaints_per_1k, 1)} per 1,000 units in market`} />
          <KpiTile label="Reportable (MDR / MIR), 12 months" icon={<Gavel size={14} aria-hidden />} value={fmtInt(k.reportable_12m)} testId="kpi-reportable"
            sub="21 CFR 803 / EU MDR vigilance" />
          <KpiTile label="Open CAPAs" icon={<ClipboardCheck size={14} aria-hidden />} value={fmtInt(k.open_capas)} testId="kpi-capas"
            sub={`${fmtInt(k.open_field_actions)} open field actions (recall / FSN)`} />
          <KpiTile label="High-risk devices" icon={<AlertOctagon size={14} aria-hidden />} value={fmtInt(k.high_risk_devices)} testId="kpi-high-risk"
            tone={(toNum(k.high_risk_devices) ?? 0) > 0 ? "danger" : "default"}
            sub={<Link to="/predictive" className="underline-offset-2 hover:underline">Failure model, latest scoring →</Link>} />
          <KpiTile label="Open telemetry alerts" icon={<BellRing size={14} aria-hidden />} value={fmtInt(k.open_alerts)} testId="kpi-alerts"
            tone={(toNum(k.open_alerts) ?? 0) > 0 ? "warning" : "default"}
            sub={<Link to="/telemetry" className="underline-offset-2 hover:underline">Triage in Live Telemetry →</Link>} />
          <KpiTile label="Active complaint signals" icon={<Activity size={14} aria-hidden />} value={fmtInt(signals.length)} testId="kpi-signals"
            sub={`${signals.filter((s) => str(s.classification) === "LOT_RELATED").length} lot-related · ${signals.filter((s) => str(s.classification) === "FIRMWARE_RELATED").length} firmware-related`} />
          <KpiTile label="Recalls with a scope gap" icon={<ShieldAlert size={14} aria-hidden />} testId="kpi-scope-gap"
            value={fmtInt(recalls.filter((r) => (toNum(r.missed_lots) ?? 0) > 0).length)}
            tone={recalls.some((r) => (toNum(r.missed_lots) ?? 0) > 0) ? "danger" : "default"}
            sub="Lots linked by genealogy but missing from the QMS scope" />
        </KpiRow>
      )}

      <div className="flex flex-wrap items-center gap-3" data-testid="cc-filters">
        <label htmlFor="cc-highlight" className="text-ui-xs font-semibold text-muted-foreground">Highlight product</label>
        <select id="cc-highlight" name="cc-highlight" value={highlight} onChange={(e) => setHighlight(e.target.value)} className={selectCls}>
          <option value="all">All products</option>
          {products.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <Button size="sm" onClick={() => setShowTable((s) => !s)} aria-pressed={showTable}>
          <Table2 size={12} aria-hidden /> {showTable ? "Show charts" : "Show table"}
        </Button>
        {products.length > 0 && (
          <Swatches items={products.map((p) => ({ label: p, color: highlight === "all" || highlight === p ? c.product(p) : c.muted, kind: "line" as const }))} />
        )}
      </div>

      {showTable ? (
        <ChartCard title="Monthly quality by product" subtitle="Complaints per 1,000 installed and first-pass yield (the table twin of the two trend charts)." envelopes={[env]}
          {...card} empty={!cpk.length && !fpy.length} testId="cc-trend-table">
          <TrendTable cpk={cpk} fpy={fpy} products={products} />
        </ChartCard>
      ) : (
        <div className="grid gap-5 xl:grid-cols-2">
          <ChartCard title="Complaints per 1,000 installed" subtitle="By product and month: a rising line is where to look first. Signals below say whether it is lot-related or firmware-related."
            envelopes={[env]} {...card} empty={!cpk.length} height={240}
            footer={open ? `${fmtMonth(open)} is still open (data as of ${fmtDay(env?.as_of)}) and is not plotted.` : undefined}>
            <TrendChart data={cpk} products={products} highlight={highlight} testId="cc-cpk" label="Complaints per 1,000 installed by product and month"
              format={(v) => fmtNum(v, 2)} axisFormat={(v) => fmtNum(v, 1)} />
          </ChartCard>
          <ChartCard title="First-pass yield" subtitle="Share of units passing final test first time, by product and month. A dip points at a line or lot to check in Quality Signals."
            envelopes={[env]} {...card} empty={!fpy.length} height={240}>
            <TrendChart data={fpy} products={products} highlight={highlight} testId="cc-fpy" label="First-pass yield by product and month"
              format={(v) => fmtPct(v, 1)} axisFormat={(v) => fmtPct(v, 0)} domain={["auto", 1]} />
          </ChartCard>
        </div>
      )}

      <div className="grid gap-5 xl:grid-cols-[1.25fr_1fr]">
        <ChartCard title="Active complaint signals" envelopes={[env]} {...card} empty={!signals.length} emptyTitle="No active complaint signal"
          subtitle="Latest week per product × failure mode where observed complaints exceed the expected rate. Classification says where the signal concentrates — a suspected cause to investigate, not a confirmed root cause."
          testId="cc-signals" actions={<Link to="/signals" className="text-ui-xs font-semibold text-primary hover:underline">Quality Signals →</Link>}>
          <ul className="space-y-2">
            {signals.map((s) => {
              const id = `${str(s.product_code)}-${str(s.failure_mode_code)}`;
              const lots = splitList(s.top_lots).slice(0, 3);
              return (
                <li key={id} className="rounded-lg border border-border bg-background/40 px-3 py-2" data-testid={`cc-signal-${id}`}>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="num text-ui-sm font-semibold">{str(s.product_code)}</span>
                    <span className="num text-ui-sm">{str(s.failure_mode_code)}</span>
                    <ClassificationChip value={s.classification} />
                    <span className="ml-auto text-ui-xs text-muted-foreground">first signal week {fmtDay(s.first_signal_week)}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ui-xs text-muted-foreground">
                    <span><span className="num font-semibold text-foreground">{fmtInt(s.observed)}</span> observed vs <span className="num">{fmtNum(s.expected, 1)}</span> expected</span>
                    <span>z <span className="num text-foreground">{fmtNum(s.z_score, 1)}</span></span>
                    {str(s.classification) === "FIRMWARE_RELATED" ? (
                      <span className="inline-flex items-center gap-1">firmware <EntityChip type="firmware" id={str(s.top_firmware)} link={false} /> · {fmtShare(s.firmware_concentration, 0)} of complaints</span>
                    ) : lots.length > 0 ? (
                      <span className="inline-flex flex-wrap items-center gap-1">top lots {lots.map((l) => <EntityChip key={l} type="lot" id={l} />)} · {fmtShare(s.lot_concentration, 0)} in top lots</span>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        </ChartCard>

        <ChartCard title="Recalls and field actions" envelopes={[env]} {...card} empty={!recalls.length} emptyTitle="No recall or field action"
          subtitle="QMS-declared scope compared with the genealogy blast radius from the trigger lots." testId="cc-recalls"
          actions={<Link to="/recall" className="text-ui-xs font-semibold text-primary hover:underline">Recall Impact →</Link>}>
          <ul className="space-y-2">
            {recalls.map((r) => <RecallItem key={str(r.recall_id)} r={r} />)}
          </ul>
        </ChartCard>
      </div>

      <div className="grid gap-5 xl:grid-cols-[1.4fr_1fr]">
        <ChartCard title="Market exposure by country" envelopes={[env]} {...card} empty={!market.length} testId="cc-market"
          subtitle="Units in market, units under recall and complaint rate per country. Shading = magnitude within the column (darker = more). GDPR marks EEA, UK GDPR and Swiss FADP scope.">
          <MarketTable rows={market} />
        </ChartCard>
        <ChartCard title="Top supplier risks" envelopes={[env]} {...card} empty={!ov.suppliers.length} testId="cc-suppliers"
          subtitle="Suppliers ranked by downstream impact: CoA results, NCRs, complaints and units under recall traced back through genealogy.">
          <SimpleTable rows={ov.suppliers} rowKey={(r) => str(r.supplier_id)} caption="Top supplier risks" rowTestId={(r) => `cc-supplier-${str(r.supplier_id)}`}
            cols={SUPPLIER_COLS} />
        </ChartCard>
      </div>
    </div>
  );
}

const SUPPLIER_COLS: Col<Row>[] = [
  { key: "s", header: "Supplier", render: (r) => <><div className="font-semibold">{str(r.supplier_name, str(r.supplier_id))}</div><div className="num text-ui-2xs text-muted-foreground">{str(r.supplier_id)} · {str(r.country_code)}</div></> },
  { key: "t", header: "Risk", render: (r) => <RiskTierChip value={r.risk_tier} /> },
  { key: "coa", header: "CoA fail / conc.", align: "right", render: (r) => `${fmtInt(r.coa_fail)} / ${fmtInt(r.coa_concession)}` },
  { key: "c", header: "Complaints", align: "right", render: (r) => fmtInt(r.downstream_complaints) },
  { key: "u", header: "Under recall", align: "right", render: (r) => fmtInt(r.downstream_units_under_recall) },
];

function RecallItem({ r }: { r: Row }) {
  const missed = toNum(r.missed_lots) ?? 0;
  const id = str(r.recall_id);
  return (
    <li className={cx("rounded-lg border px-3 py-2", missed > 0 ? "border-destructive/50 bg-destructive/5" : "border-border bg-background/40")} data-testid={`cc-recall-${id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <EntityChip type="recall" id={id} />
        <RecallClassChip value={r.classification} />
        <span className="text-ui-xs text-muted-foreground">{labelOf(r.action_type)} · {labelOf(r.status)} · initiated {fmtDay(r.initiated_date)}</span>
      </div>
      <div className="mt-1 text-ui-sm font-semibold">{str(r.title)}</div>
      <div className="mt-1 text-ui-xs text-muted-foreground">
        <span className="num text-foreground">{fmtInt(r.affected_units)}</span> affected units · {fmtInt(r.customers)} customers · {fmtInt(r.countries)} countries ·
        QMS scope <span className="num text-foreground">{fmtInt(r.qms_scope_lots)}</span> lots vs genealogy <span className="num text-foreground">{fmtInt(r.genealogy_scope_lots)}</span>
      </div>
      {missed > 0 && (
        <Link to={`/recall?recall=${encodeURIComponent(id)}`} data-testid="cc-scope-gap"
          className="mt-2 flex items-center gap-2 rounded-md border border-destructive/50 bg-destructive/10 px-2.5 py-1.5 text-ui-sm font-semibold text-destructive hover:bg-destructive/15">
          <ShieldAlert size={14} aria-hidden /> {missed === 1 ? "1 lot" : `${fmtInt(missed)} lots`} missed by the QMS scope — review the gap →
        </Link>
      )}
    </li>
  );
}

function heat(v: unknown, max: number): CSSProperties | undefined {
  const n = toNum(v);
  if (n === undefined || max <= 0 || n <= 0) return undefined;
  return { background: `rgba(57, 135, 229, ${(0.08 + 0.42 * (n / max)).toFixed(3)})` };
}

function MarketTable({ rows }: { rows: Row[] }) {
  const maxRecall = Math.max(0, ...rows.map((r) => toNum(r.units_under_recall) ?? 0));
  const maxRate = Math.max(0, ...rows.map((r) => toNum(r.complaints_per_1k) ?? 0));
  const cols: Col<Row>[] = [
    { key: "c", header: "Country", render: (r) => (
      <span className="inline-flex items-center gap-1.5 whitespace-nowrap" title={str(r.region) ? `Region ${str(r.region)}` : undefined}>
        <span className="num font-semibold">{str(r.country_code)}</span>
        <span className="text-muted-foreground">{str(r.country_name)}</span>
        <GdprChip on={flag(r.gdpr_scope)} />
      </span>
    ) },
    { key: "u", header: "In market", align: "right", render: (r) => fmtInt(r.units_in_market) },
    { key: "ur", header: "Under recall", align: "right", render: (r) => <span className="block rounded px-1.5" style={heat(r.units_under_recall, maxRecall)}>{fmtInt(r.units_under_recall)}</span> },
    { key: "c12", header: "Compl. 12 m", align: "right", render: (r) => fmtInt(r.complaints_12m) },
    { key: "pk", header: "Per 1,000", align: "right", render: (r) => <span className="block rounded px-1.5" style={heat(r.complaints_per_1k, maxRate)}>{fmtNum(r.complaints_per_1k, 1)}</span> },
  ];
  return <SimpleTable rows={rows} cols={cols} rowKey={(r) => str(r.country_code)} caption="Market exposure by country" rowTestId={(r) => `cc-market-${str(r.country_code)}`} maxHeight={380} />;
}

function TrendTable({ cpk, fpy, products }: { cpk: Row[]; fpy: Row[]; products: string[] }) {
  const months = Array.from(new Set([...cpk, ...fpy].map((r) => str(r.month)))).sort();
  const at = (rows: Row[], m: string) => rows.find((r) => r.month === m) ?? {};
  return (
    <div className="scroll-y max-h-[420px] overflow-x-auto rounded-lg border border-border">
      <table className="w-full border-collapse text-left text-ui-sm">
        <caption className="sr-only">Complaints per 1,000 installed and first-pass yield by month and product</caption>
        <thead className="sticky top-0 bg-muted text-ui-xs uppercase tracking-wide text-muted-foreground">
          <tr>
            <th scope="col" className="px-3 py-2 font-semibold">Month</th>
            {products.map((p) => <th key={p} scope="col" className="whitespace-nowrap px-3 py-2 text-right font-semibold">{p} · per 1k / FPY</th>)}
          </tr>
        </thead>
        <tbody>
          {months.map((m) => (
            <tr key={m} className="border-t border-border">
              <td className="whitespace-nowrap px-3 py-1.5">{fmtMonth(m)}</td>
              {products.map((p) => (
                <td key={p} className="num whitespace-nowrap px-3 py-1.5 text-right">{fmtNum(at(cpk, m)[p], 2)} / {fmtShare(at(fpy, m)[p], 1)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
