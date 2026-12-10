// /pipeline — Pipeline & Data Quality (CONTRACT §11 page 9): the medallion layers with table and row counts, the
// Lakeflow expectation results of the latest update, quarantined records by rule (with a PII-masked sample from the
// warehouse), the verify job's DQ / truth / contract tests and the UC table inventory.
// Reads GET /api/pipeline/overview and GET /api/pipeline/quarantine?source_table=.
import { motion } from "framer-motion";
import { ArrowRight, CheckCircle2, CircleAlert, Clock, Filter, FlaskConical, Layers, ListChecks, Search, ShieldAlert, Table2, XCircle } from "lucide-react";
import { useMemo, useState } from "react";
import { Card, Chip, DataTable, Empty, ErrorState, Kpi, Loading, Segmented, cx, inputCls, stagger, staggerItem } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { DASH, fmtCount, fmtDate, fmtPct, humanize } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { ChipFor, PlatformHeader, firstNote, numOf, rowsFrom, selectCls, shortName, statusTone } from "./shared";

const LAYER_ORDER = ["bronze", "silver", "gold", "gov", "governance", "ml", "lakebase"];
const LAYER_HUE: Record<string, string> = {
  bronze: "hsl(var(--db-orange))", silver: "hsl(var(--azure))", gold: "hsl(var(--warning))", gov: "hsl(var(--db-teal))",
  governance: "hsl(var(--db-teal))", ml: "hsl(var(--success))", lakebase: "hsl(var(--db-teal))",
};

export interface LayerStat { layer: string; tables: number; rows: number | null }

export function layersOf(data: unknown): LayerStat[] {
  const d = asObject(data);
  let layers: LayerStat[] = rowsFrom(d.layers).map((r) => ({
    layer: str(r.layer) || str(r.name), tables: numOf(r, "tables", "table_count"),
    rows: r.rows === null || r.rows === undefined ? null : numOf(r, "rows", "row_count"),
  })).filter((l) => l.layer);
  if (!layers.length) {
    // derive from the inventory when the payload carries no layer roll-up
    const by = new Map<string, LayerStat>();
    for (const t of rowsFrom(d.tables)) {
      const k = str(t.layer) || "other";
      const cur = by.get(k) ?? { layer: k, tables: 0, rows: 0 };
      cur.tables += 1;
      cur.rows = (cur.rows ?? 0) + numOf(t, "rows", "row_count");
      by.set(k, cur);
    }
    layers = [...by.values()];
  }
  const idx = (l: string) => { const i = LAYER_ORDER.indexOf(l.toLowerCase()); return i < 0 ? 99 : i; };
  return layers.sort((a, b) => idx(a.layer) - idx(b.layer) || a.layer.localeCompare(b.layer));
}

/** Latest result per (dataset, expectation): the row with the newest update_ts (ties → last seen). */
export function latestExpectations(rows: Row[]): Row[] {
  const by = new Map<string, Row>();
  for (const r of rows) {
    const k = `${str(r.dataset)}|${str(r.expectation)}`;
    const cur = by.get(k);
    if (!cur || str(r.update_ts) >= str(cur.update_ts)) by.set(k, r);
  }
  return [...by.values()].sort((a, b) => numOf(b, "failed_records") - numOf(a, "failed_records") || str(a.dataset).localeCompare(str(b.dataset)));
}

/** Pass rate of a row: pass_rate when given (0–1 or 0–100), else passed / (passed + failed). */
export function passRate(r: Row): number | null {
  const pr = r.pass_rate;
  const n = typeof pr === "number" ? pr : typeof pr === "string" && pr.trim() ? Number(pr) : NaN;
  if (Number.isFinite(n)) return n > 1.0001 ? n / 100 : n;
  const p = numOf(r, "passed_records");
  const f = numOf(r, "failed_records");
  return p + f > 0 ? p / (p + f) : null;
}

/** Tests of the latest verify run only (max run_ts, else max run_id). */
export function latestTests(rows: Row[]): Row[] {
  if (!rows.length) return [];
  const key = (r: Row) => str(r.run_ts) || str(r.run_id);
  const last = rows.reduce((m, r) => (key(r) > m ? key(r) : m), "");
  const runs = rows.filter((r) => key(r) === last);
  return runs.length ? runs : rows;
}

export function testCounts(rows: Row[]): Record<"PASS" | "FAIL" | "WARN", number> {
  const out = { PASS: 0, FAIL: 0, WARN: 0 };
  for (const r of rows) {
    const s = str(r.status).toUpperCase();
    if (s === "PASS" || s === "FAIL" || s === "WARN") out[s] += 1;
  }
  return out;
}

/** Last pipeline update: `last_update` (ISO string or {update_ts, state, update_id}) + the Pipelines API `pipeline` state. */
export function lastUpdateText(v: unknown, pipeline?: unknown): { when: string; detail: string } {
  const pl = asObject(pipeline);
  const lu = asObject(pl.latest_update);
  const plState = [str(lu.state), str(pl.state)].filter(Boolean)[0] ?? "";
  if (typeof v === "string" || typeof v === "number") return { when: fmtDate(v), detail: plState ? `pipeline ${plState.toLowerCase()}` : "" };
  const o = asObject(v);
  const when = str(o.update_ts) || str(o.timestamp) || str(o.ts) || str(o.at) || str(o.end_time) || str(lu.creation_time);
  const state = str(o.state) || str(o.status) || plState;
  const id = str(o.update_id) || str(lu.update_id);
  return { when: when ? fmtDate(when) : DASH, detail: [state ? state.toLowerCase() : "", id ? `update ${id.slice(0, 8)}` : ""].filter(Boolean).join(" · ") };
}

function RateBar({ rate }: { rate: number | null }) {
  if (rate === null) return <span className="text-muted-foreground">{DASH}</span>;
  const pct = Math.max(0, Math.min(1, rate));
  const tone = pct >= 0.999 ? "bg-success" : pct >= 0.99 ? "bg-warning" : "bg-destructive";
  return (
    <span className="inline-flex items-center gap-2" title={`${fmtPct(rate, 2)} passed`}>
      <span className="relative h-1.5 w-20 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span className={cx("absolute inset-y-0 left-0 rounded-full", tone)} style={{ width: `${pct * 100}%` }} />
      </span>
      <span className="num text-ui-xs">{fmtPct(rate, pct >= 0.999 && pct < 1 ? 2 : 1)}</span>
    </span>
  );
}

function LayerFlow({ layers }: { layers: LayerStat[] }) {
  return (
    <motion.ol variants={stagger} initial="initial" animate="animate" className="flex flex-wrap items-stretch gap-2" data-testid="pipeline-layers">
      {layers.map((l, i) => (
        <motion.li key={l.layer} variants={staggerItem} className="flex items-center gap-2" data-testid={`layer-${l.layer}`}>
          <div className="glass min-w-[150px] rounded-xl px-3.5 py-3" style={{ borderTop: `3px solid ${LAYER_HUE[l.layer.toLowerCase()] ?? "hsl(var(--border))"}` }}>
            <div className="text-ui-xs font-semibold uppercase tracking-[0.1em] text-muted-foreground">{humanize(l.layer)}</div>
            <div className="num mt-1 text-ui-xl font-medium">{fmtCount(l.tables)} <span className="text-ui-xs font-normal text-muted-foreground">tables</span></div>
            <div className="num text-ui-xs text-muted-foreground">{l.rows === null ? `${DASH} rows` : `${fmtCount(l.rows)} rows`}</div>
          </div>
          {i < layers.length - 1 && <ArrowRight size={16} className="shrink-0 text-muted-foreground" aria-hidden />}
        </motion.li>
      ))}
    </motion.ol>
  );
}

function RecordCell({ v }: { v: unknown }) {
  const text = typeof v === "string" ? v : v == null ? "" : JSON.stringify(v);
  return <code className="num block max-w-[46rem] truncate text-ui-2xs" title={text}>{text || DASH}</code>;
}

function QuarantineSample({ table }: { table: string }) {
  const s = useApi<unknown>(`/api/pipeline/quarantine${qs({ source_table: table })}`);
  const rows = rowsFrom(s.data, "quarantine", "records");
  return (
    <div className="mt-3 rounded-lg border border-border bg-background/40 p-3" data-testid="quarantine-sample">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="text-ui-sm font-bold">Sample of quarantined records · <span className="num">{shortName(table)}</span></span>
        <Chip tone="teal" icon={<ShieldAlert size={11} aria-hidden />}>PII masked</Chip>
        <span className="ml-auto"><ChipFor state={s} /></span>
      </div>
      {s.error && !s.data ? <ErrorState error={s.error} onRetry={s.reload} title="Could not load the quarantine sample" />
        : s.loading && !s.data ? <Loading label="Reading silver_quarantine…" className="py-3" />
        : !rows.length ? <Empty title="No sample rows">{firstNote(s) ?? "The sample is read live from the warehouse; it is not part of the snapshot."}</Empty>
        : (
          <DataTable rows={rows} dense max={50} caption={`Quarantined records of ${table}`}
            columns={["rule_name", "quarantined_at", "_ingest_file", "record", "record_json"].filter((c) => rows.some((r) => c in r))}
            labels={{ record: "Record (masked)", record_json: "Record (masked)" }}
            formatters={{
              quarantined_at: (v) => fmtDate(v),
              _ingest_file: (v) => <span className="num break-all text-ui-2xs" title={str(v)}>{str(v).split("/").filter(Boolean).pop() ?? DASH}</span>,
              record: (v) => <RecordCell v={v} />,
              record_json: (v) => <RecordCell v={v} />,
            }} />
        )}
    </div>
  );
}

function QuarantinePanel({ rows }: { rows: Row[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const sorted = [...rows].sort((a, b) => numOf(b, "rejected_records") - numOf(a, "rejected_records"));
  const max = Math.max(1, ...sorted.map((r) => numOf(r, "rejected_records")));
  if (!sorted.length) return <Empty title="Nothing quarantined">Every silver expectation passed on the latest update.</Empty>;
  return (
    <>
      <ul className="space-y-1.5" data-testid="quarantine-rules">
        {sorted.map((r, i) => {
          const table = str(r.source_table);
          const n = numOf(r, "rejected_records");
          const active = open === table;
          return (
            <li key={`${table}-${str(r.rule_name)}-${i}`}>
              <button type="button" onClick={() => setOpen(active ? null : table)} aria-expanded={active} aria-label={`Show quarantined records of ${shortName(table)} (${str(r.rule_name)})`}
                className={cx("grid w-full grid-cols-[minmax(0,1.3fr)_minmax(0,2fr)_auto] items-center gap-3 rounded-lg border px-3 py-2 text-left hover:bg-accent/60",
                  active ? "border-primary/50 bg-accent/50" : "border-border")}
                title={`${fmtCount(n)} rejected · first ${fmtDate(r.first_seen)} · last ${fmtDate(r.last_seen)}`}>
                <span className="min-w-0">
                  <span className="num block truncate text-ui-sm font-medium">{str(r.rule_name) || DASH}</span>
                  <span className="num block truncate text-ui-2xs text-muted-foreground">{shortName(table)}{str(r.source_system) ? ` · ${str(r.source_system)}` : ""}</span>
                </span>
                <span className="relative h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
                  <span className="absolute inset-y-0 left-0 rounded-full bg-warning" style={{ width: `${(n / max) * 100}%` }} />
                </span>
                <span className="num text-right text-ui-sm">{fmtCount(n)}</span>
              </button>
            </li>
          );
        })}
      </ul>
      {open && <QuarantineSample key={open} table={open} />}
    </>
  );
}

function ExpectationsPanel({ rows }: { rows: Row[] }) {
  const [failingOnly, setFailingOnly] = useState(false);
  const latest = useMemo(() => latestExpectations(rows), [rows]);
  const shown = failingOnly ? latest.filter((r) => numOf(r, "failed_records") > 0) : latest;
  if (!latest.length) return <Empty title="No expectation results yet">They are read from the published pipeline event log after the first update.</Empty>;
  return (
    <div className="space-y-2">
      <label className="inline-flex items-center gap-2 text-ui-sm">
        <input type="checkbox" checked={failingOnly} onChange={(e) => setFailingOnly(e.target.checked)} className="h-4 w-4 accent-[hsl(var(--primary))]" />
        Only expectations with failed records
      </label>
      {!shown.length ? <Empty title="No expectation dropped records on the latest update" /> : (
        <DataTable rows={shown} dense max={120} caption="Expectation results of the latest pipeline update"
          columns={["dataset", "expectation", "passed_records", "failed_records", "pass_rate"]}
          formatters={{
            dataset: (v) => <span className="num text-ui-xs">{shortName(v)}</span>,
            expectation: (v) => <span className="num text-ui-xs">{str(v)}</span>,
            failed_records: (_v, r) => <span className={cx("num", numOf(r, "failed_records") > 0 && "font-semibold text-warning")}>{fmtCount(numOf(r, "failed_records"))}</span>,
            pass_rate: (_v, r) => <RateBar rate={passRate(r)} />,
          }} />
      )}
    </div>
  );
}

type TestFilter = "all" | "FAIL" | "WARN" | "PASS";

function TestsPanel({ rows }: { rows: Row[] }) {
  const latest = useMemo(() => latestTests(rows), [rows]);
  const counts = testCounts(latest);
  const [f, setF] = useState<TestFilter>("all");
  const shown = f === "all" ? latest : latest.filter((r) => str(r.status).toUpperCase() === f);
  const cats = [...new Set(latest.map((r) => str(r.category)).filter(Boolean))];
  if (!latest.length) return <Empty title="No verify run recorded yet">The setup job's verify task writes these results.</Empty>;
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented<TestFilter> label="Test status" value={f} onChange={setF}
          options={[{ value: "all", label: `All ${latest.length}` }, { value: "FAIL", label: `Fail ${counts.FAIL}` }, { value: "WARN", label: `Warn ${counts.WARN}` }, { value: "PASS", label: `Pass ${counts.PASS}` }]} />
        <span className="flex flex-wrap gap-1">{cats.map((c) => <Chip key={c}>{c} · {latest.filter((r) => str(r.category) === c).length}</Chip>)}</span>
      </div>
      {!shown.length ? <Empty title={`No ${f.toLowerCase()} tests`} /> : (
        <DataTable rows={shown} dense max={200} caption="DQ, truth, contract, governance and Lakebase tests of the latest verify run"
          columns={["status", "test_id", "category", "description", "observed", "expected"]}
          formatters={{
            status: (v) => <Chip tone={statusTone(v)} icon={str(v).toUpperCase() === "PASS" ? <CheckCircle2 size={11} aria-hidden /> : str(v).toUpperCase() === "FAIL" ? <XCircle size={11} aria-hidden /> : <CircleAlert size={11} aria-hidden />}>{str(v) || DASH}</Chip>,
            test_id: (v) => <span className="num text-ui-xs">{str(v)}</span>,
            observed: (v) => <span className="num text-ui-xs">{str(v) || DASH}</span>,
            expected: (v) => <span className="num text-ui-xs">{str(v) || DASH}</span>,
          }} />
      )}
    </div>
  );
}

function InventoryPanel({ rows, layers }: { rows: Row[]; layers: string[] }) {
  const [q, setQ] = useState("");
  const [layer, setLayer] = useState("all");
  const needle = q.trim().toLowerCase();
  const shown = rows.filter((r) => (layer === "all" || str(r.layer) === layer)
    && (!needle || [r.full_name, r.comment, r.source_system].some((v) => str(v).toLowerCase().includes(needle))));
  if (!rows.length) return <Empty title="No table inventory yet">The verify task records every table with its row count.</Empty>;
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search size={13} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <label htmlFor="inv-filter" className="sr-only">Filter tables</label>
          <input id="inv-filter" name="inv-filter" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter tables, comments…" className={cx(inputCls, "w-64 py-1.5 pl-8")} />
        </div>
        <label htmlFor="inv-layer" className="sr-only">Layer</label>
        <select id="inv-layer" name="inv-layer" value={layer} onChange={(e) => setLayer(e.target.value)} className={selectCls}>
          <option value="all">All layers</option>
          {layers.map((l) => <option key={l} value={l}>{humanize(l)}</option>)}
        </select>
        <span className="text-ui-xs text-muted-foreground">{shown.length} of {rows.length} tables</span>
      </div>
      <DataTable rows={shown} dense max={150} caption="Unity Catalog table inventory"
        columns={["full_name", "layer", "source_system", "table_type", "rows", "last_modified", "comment"]}
        formatters={{
          full_name: (v) => <span className="num text-ui-xs">{shortName(v)}</span>,
          layer: (v) => <Chip>{str(v) || DASH}</Chip>,
          table_type: (v) => <span className="text-ui-xs">{humanize(str(v).toLowerCase())}</span>,
          last_modified: (v) => fmtDate(v),
          comment: (v) => <span className="line-clamp-2 text-ui-xs text-muted-foreground">{str(v)}</span>,
        }} />
    </div>
  );
}

export default function Pipeline() {
  const state = useApi<unknown>("/api/pipeline/overview");
  const d = asObject(state.data);
  const layers = useMemo(() => layersOf(state.data), [state.data]);
  const tables = rowsFrom(d.tables);
  const expectations = rowsFrom(d.expectations);
  const quarantine = rowsFrom(d.quarantine);
  const tests = rowsFrom(d.tests);
  const latestExp = latestExpectations(expectations);
  const passed = latestExp.reduce((n, r) => n + numOf(r, "passed_records"), 0);
  const failed = latestExp.reduce((n, r) => n + numOf(r, "failed_records"), 0);
  const counts = testCounts(latestTests(tests));
  const rejected = quarantine.reduce((n, r) => n + numOf(r, "rejected_records"), 0);
  const totalRows = layers.every((l) => l.rows === null) ? null : layers.reduce((n, l) => n + (l.rows ?? 0), 0);
  const upd = lastUpdateText(d.last_update, d.pipeline);
  const empty = state.data !== undefined && !layers.length && !tables.length && !expectations.length && !quarantine.length && !tests.length;

  return (
    <div className="space-y-5" data-testid="pipeline-page">
      <PlatformHeader title="Pipeline & Data Quality"
        subtitle="What the Lakeflow medallion pipeline built, which rows its expectations quarantined and why, and whether every data-quality and truth test passed."
        actions={<ChipFor state={state} />} />
      {state.error && !state.data ? <ErrorState error={state.error} onRetry={state.reload} title="Could not load the pipeline overview" />
        : state.data === undefined ? <Loading label="Loading the pipeline overview…" />
        : empty ? <Empty title="No pipeline results yet">{firstNote(state) ?? "Run the setup job: the pipeline and the verify task populate this page."}</Empty>
        : (
          <>
            <motion.div variants={stagger} initial="initial" animate="animate" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" data-testid="pipeline-kpis">
              <Kpi label="Tables in Unity Catalog" icon={<Table2 size={13} aria-hidden />} value={fmtCount(tables.length || layers.reduce((n, l) => n + l.tables, 0))}
                sub={totalRows === null ? "row counts unavailable" : `${fmtCount(totalRows)} rows across ${layers.length} layers`} />
              <Kpi label="Expectation pass rate" icon={<ListChecks size={13} aria-hidden />} tone={failed > 0 ? "warning" : "success"}
                value={passed + failed > 0 ? fmtPct(passed / (passed + failed), 2) : DASH} sub={`${latestExp.length} expectations · latest update`} />
              <Kpi label="Quarantined records" icon={<Filter size={13} aria-hidden />} tone={rejected > 0 ? "warning" : "default"}
                value={fmtCount(rejected)} sub={`${quarantine.length} rules with rejects`} />
              <Kpi label="Verify tests" icon={<FlaskConical size={13} aria-hidden />} tone={counts.FAIL > 0 ? "danger" : counts.WARN > 0 ? "warning" : "success"}
                value={<span data-testid="tests-kpi">{counts.FAIL > 0 ? `${counts.FAIL} FAIL` : `${counts.PASS} PASS`}</span>}
                sub={`${counts.PASS} pass · ${counts.WARN} warn · ${counts.FAIL} fail`} />
              <Kpi label="Last pipeline update" icon={<Clock size={13} aria-hidden />} value={<span className="text-ui-md">{upd.when}</span>} sub={upd.detail || "from the pipeline event log"} />
            </motion.div>

            <Card title={<span className="inline-flex items-center gap-2"><Layers size={15} aria-hidden className="text-primary" /> Medallion layers</span>}
              subtitle="Bronze lands every source as-is; silver conforms, dedupes, validates and masks; gold holds one computation path per number.">
              {layers.length ? <LayerFlow layers={layers} /> : <Empty title="No layer counts reported" />}
            </Card>

            <div className="grid gap-4 2xl:grid-cols-2">
              <Card title="Expectations" subtitle="Lakeflow expectation results of the latest update, worst first. Failed rows are dropped from silver and kept in the quarantine table."
                actions={<ChipFor state={state} />}>
                <div data-testid="expectations"><ExpectationsPanel rows={expectations} /></div>
              </Card>
              <Card title="Quarantine" subtitle="Rejected records by rule. Select a rule to read a PII-masked sample of the rejected rows."
                actions={<ChipFor state={state} />}>
                <QuarantinePanel rows={quarantine} />
              </Card>
            </div>

            <Card title="Verify tests" subtitle="Data-quality, planted-signal truth, contract, governance and Lakebase-parity checks from the latest verify run. Any FAIL fails the setup job."
              actions={<ChipFor state={state} />}>
              <div data-testid="tests"><TestsPanel rows={tests} /></div>
            </Card>

            <Card title="Table inventory" subtitle="Every table the pipeline and jobs publish, with its layer, source system and row count."
              actions={<ChipFor state={state} />}>
              <div data-testid="inventory"><InventoryPanel rows={tables} layers={layers.map((l) => l.layer)} /></div>
            </Card>
          </>
        )}
    </div>
  );
}
