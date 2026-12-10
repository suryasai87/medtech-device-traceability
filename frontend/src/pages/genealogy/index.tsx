// /genealogy — Lot Genealogy (CONTRACT §11 page 4): search a lot (component, sub-assembly or finished), then a layered
// graph upstream ← lot → downstream with NCR / complaint / QUALITY_HOLD / CoA badges. Click any lot to re-centre;
// toggle the direction. A table twin lists every lot (keyboard + screen-reader path, and the overflow beyond the cap).
import { ArrowLeftRight, FlaskConical, GitFork, Search, ShieldAlert } from "lucide-react";
import { Suspense, lazy, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  BatchStatusChip, ChartCard, CoaChip, DomainHeader, EntityChip, SimpleTable, SkeletonBlock, Swatches, fmtDay, fmtInt, rowsOf,
  splitList, useChartColors, type Col,
} from "@/components/domain";
import { Button, Card, Chip, Segmented, cx, inputCls } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { toNum } from "@/lib/format";
import { str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { graphCounts, layoutGraph, typeLabel, type Direction, type GNode } from "./layout";

const GenealogyGraph = lazy(() => import("./GenealogyGraph"));

const EXAMPLES = [
  { q: "CL-24117", hint: "Li-ion cell lot behind recall RCL-2026-007" },
  { q: "TI-5531", hint: "titanium bar lot accepted under a CoA concession (implant what-if)" },
  { q: "FL-VT3-26-0018", hint: "VT3 finished lot missed by the QMS recall scope" },
];

const DIRS: { value: Direction; label: string }[] = [
  { value: "both", label: "Both" },
  { value: "up", label: "Upstream" },
  { value: "down", label: "Downstream" },
];

export default function LotGenealogy() {
  const [params, setParams] = useSearchParams();
  const lot = params.get("lot") ?? "";
  const q = params.get("q") ?? "";
  const dirParam = params.get("direction");
  const dir: Direction = dirParam === "up" || dirParam === "down" ? dirParam : "both";
  const [text, setText] = useState(lot || q);
  useEffect(() => {
    setText(lot || q);
  }, [lot, q]);

  const search = useApi<unknown>(q && !lot ? `/api/genealogy/search${qs({ q })}` : null);
  const hits = useMemo(() => rowsOf(search.data), [search.data]);
  const g = useApi<unknown>(lot ? `/api/genealogy/${encodeURIComponent(lot)}${qs({ direction: dir })}` : null);
  const graph = useMemo(() => (g.data !== undefined ? layoutGraph(g.data, lot) : undefined), [g.data, lot]);
  const counts = graph ? graphCounts(graph) : undefined;
  const allRows = useMemo(() => (g.data !== undefined ? tableRows(g.data, lot) : []), [g.data, lot]);
  const c = useChartColors();

  useEffect(() => {
    if (!q || lot || search.data === undefined) return;
    const exact = hits.find((r) => str(r.lot_id).toLowerCase() === q.trim().toLowerCase());
    const pick = exact ?? (hits.length === 1 ? hits[0] : undefined);
    if (pick) setParams({ lot: str(pick.lot_id) }, { replace: true });
  }, [q, lot, hits, search.data, setParams]);

  const go = (id: string, d: Direction = dir) => setParams(d === "both" ? { lot: id } : { lot: id, direction: d });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = text.trim();
    if (v) setParams({ q: v });
  };

  return (
    <div className="space-y-5" data-testid="page-genealogy">
      <DomainHeader eyebrow="Traceability" title="Lot Genealogy" envelopes={[search.envelope, g.envelope]}
        purpose="Follow any lot up to its suppliers' component lots and down to every finished lot it went into — with NCRs, complaints, holds and CoA concessions on the way." />

      <Card>
        <form onSubmit={submit} className="flex flex-wrap items-end gap-2" role="search" aria-label="Find a lot">
          <div className="min-w-[240px] flex-1">
            <label htmlFor="gen-q" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Lot id (component, sub-assembly or finished)</label>
            <input id="gen-q" name="gen-q" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false}
              placeholder="CL-24117 · BP-26-0031 · FL-IP400-26-0141" className={cx(inputCls, "num")} />
          </div>
          <Button type="submit" variant="primary" disabled={!text.trim()}><Search size={14} aria-hidden /> Find lot</Button>
          {lot && <Segmented label="Direction" value={dir} options={DIRS} onChange={(d) => go(lot, d)} />}
        </form>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-ui-xs text-muted-foreground">
          <span>Examples:</span>
          {EXAMPLES.map((x) => (
            <button key={x.q} type="button" onClick={() => go(x.q, "both")} title={x.hint}
              className="num rounded-md border border-border px-1.5 py-0.5 hover:border-primary/60 hover:text-foreground">{x.q}</button>
          ))}
        </div>
      </Card>

      {q && !lot && (
        <ChartCard title={`Lots matching "${q}"`} envelopes={[search.envelope]} loading={search.loading} error={search.error} onRetry={search.reload}
          empty={!hits.length} emptyTitle="No lot matches" emptyHint="Lot ids look like CL-24117, BP-26-0031 or FL-IP400-26-0141." testId="gen-results">
          <SimpleTable rows={hits} rowKey={(r) => str(r.lot_id)} caption="Lot search results" rowTestId={(r) => `gen-hit-${str(r.lot_id)}`}
            onRowClick={(r) => go(str(r.lot_id), "both")}
            cols={[
              { key: "l", header: "Lot", render: (r: Row) => <span className="num font-semibold text-primary">{str(r.lot_id)}</span> },
              { key: "t", header: "Type", render: (r: Row) => typeLabel(str(r.material_type).toUpperCase()) },
              { key: "m", header: "Material", render: (r: Row) => <><span className="num">{str(r.material_id)}</span> <span className="text-muted-foreground">{str(r.material_desc)}</span></> },
              { key: "s", header: "Supplier / product", render: (r: Row) => <span className="num">{str(r.supplier_id, str(r.product_code, "—"))}</span> },
            ]} />
        </ChartCard>
      )}

      {lot && (
        <div className="grid gap-5 xl:grid-cols-[1fr_340px]">
          <ChartCard title={<span className="inline-flex items-center gap-2"><GitFork size={15} aria-hidden /> Genealogy of <span className="num">{lot}</span></span>}
            subtitle="Upstream on the left, downstream on the right; edges run component → assembly. Click a lot to re-centre on it."
            envelopes={[g.envelope]} loading={g.loading} error={g.error} onRetry={g.reload} height={560}
            empty={!graph || graph.nodes.length === 0} emptyTitle="No genealogy recorded for this lot" testId="gen-graph-card"
            actions={counts && (
              <span className="text-ui-xs text-muted-foreground" data-testid="gen-counts">
                <span className="num text-foreground">{fmtInt(counts.upstream)}</span> upstream · <span className="num text-foreground">{fmtInt(counts.downstream)}</span> downstream · <span className="num text-foreground">{fmtInt(counts.flagged)}</span> flagged
              </span>
            )}>
            {graph && graph.nodes.length > 0 && (
              <>
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <Swatches items={[
                    { label: "component lot (supplier)", color: c.series[2] },
                    { label: "sub-assembly lot", color: c.series[0] },
                    { label: "finished lot", color: c.series[1] },
                  ]} />
                  {graph.hidden > 0 && <Chip tone="warning">{graph.hidden} lots beyond the per-column cap are in the table</Chip>}
                </div>
                <Suspense fallback={<SkeletonBlock height={560} />}>
                  <GenealogyGraph nodes={graph.nodes} edges={graph.edges} center={lot} onPick={(id) => go(id)} />
                </Suspense>
              </>
            )}
          </ChartCard>
          <LotPanel lot={graph?.lot} lotId={lot} />
        </div>
      )}

      {lot && graph && graph.total > 0 && (
        <ChartCard title="All lots in this view" subtitle="The table twin of the graph: every lot with its depth (negative = upstream) and quality flags. Select a lot to re-centre." envelopes={[g.envelope]} testId="gen-table">
          <NodeTable rows={allRows} onPick={(id) => go(id)} />
        </ChartCard>
      )}

      {!lot && !q && (
        <p className="text-ui-sm text-muted-foreground" data-testid="gen-idle">Search a lot, or start from one of the examples above.</p>
      )}
    </div>
  );
}

/** Every lot of the payload (no per-column cap), by depth, for the table twin. */
function tableRows(data: unknown, center: string): GNode[] {
  return layoutGraph(data, center, Number.POSITIVE_INFINITY).nodes.sort((a, b) => a.depth - b.depth || a.id.localeCompare(b.id));
}

function NodeTable({ rows, onPick }: { rows: GNode[]; onPick: (id: string) => void }) {
  const cols: Col<GNode>[] = [
    { key: "d", header: "Depth", align: "right", render: (n) => (n.depth > 0 ? `+${n.depth}` : String(n.depth)) },
    { key: "l", header: "Lot", render: (n) => (
      <button type="button" className="num font-semibold text-primary hover:underline" onClick={() => onPick(n.id)}>{n.id}</button>
    ) },
    { key: "t", header: "Type", render: (n) => typeLabel(n.type) },
    { key: "m", header: "Material / supplier", render: (n) => <><span className="num">{n.material}</span>{n.supplier && <span className="ml-1 text-muted-foreground">{n.supplier}</span>}</> },
    { key: "f", header: "Flags", render: (n) => n.badges.length ? <span className="flex flex-wrap gap-1">{n.badges.map((b) => <Chip key={b.key} tone={b.tone}>{b.label}</Chip>)}</span> : <span className="text-muted-foreground">—</span> },
    { key: "u", header: "Units in field", align: "right", render: (n) => fmtInt(n.row.units_in_field) },
  ];
  return <SimpleTable rows={rows} cols={cols} rowKey={(n) => n.id} caption="Lots in the genealogy view" rowTestId={(n) => `gen-row-${n.id}`} maxHeight={360} />;
}

function LotPanel({ lot, lotId }: { lot: Row | undefined; lotId: string }) {
  const l = lot ?? {};
  const type = str(l.material_type).toUpperCase();
  const recalls = splitList(l.recall_ids);
  const capas = splitList(l.capa_ids);
  return (
    <Card title="Selected lot" subtitle={typeLabel(type)} className="h-fit">
      <div data-testid="lot-panel" className="space-y-3 text-ui-sm">
        <div className="num break-all text-ui-lg font-semibold">{str(l.lot_id, lotId)}</div>
        <div className="flex flex-wrap gap-1.5">
          <BatchStatusChip value={l.batch_status} />
          {str(l.coa_status) && str(l.coa_status).toUpperCase() !== "NA" && <CoaChip value={l.coa_status} />}
          {recalls.map((r) => <EntityChip key={r} type="recall" id={r} />)}
        </div>
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-ui-xs">
          <PanelFact k="Material">{str(l.material_id, "—")}</PanelFact>
          <PanelFact k="Description">{str(l.material_desc, "—")}</PanelFact>
          <PanelFact k={type === "ROH" ? "Supplier" : "Plant · line"}>{type === "ROH" ? str(l.supplier_name, str(l.supplier_id, "—")) : `${str(l.plant_id, "—")} · ${str(l.line_id, "—")}`}</PanelFact>
          <PanelFact k={type === "ROH" ? "Received" : "Manufactured"}>{fmtDay(l.mfg_date)}</PanelFact>
          <PanelFact k="NCRs">{fmtInt(l.ncr_count)}</PanelFact>
          <PanelFact k="Complaints">{fmtInt(l.complaint_count)}</PanelFact>
          <PanelFact k="SPC violations">{fmtInt(l.spc_violation_count)}</PanelFact>
          <PanelFact k="Units in field">{fmtInt(l.units_in_field)}</PanelFact>
          <PanelFact k="Downstream finished lots">{fmtInt(l.downstream_finished_lots)}</PanelFact>
          <PanelFact k="Downstream units">{fmtInt(l.downstream_units)}</PanelFact>
        </dl>
        {capas.length > 0 && <div className="flex flex-wrap items-center gap-1 text-ui-xs">CAPA {capas.map((x) => <EntityChip key={x} type="capa" id={x} />)}</div>}
        <div className="flex flex-col gap-2 border-t border-border pt-3">
          {type === "FERT" && (
            <Link to={`/trace?q=${encodeURIComponent(lotId)}`} className="inline-flex items-center gap-1.5 text-ui-sm font-semibold text-primary hover:underline">
              <ArrowLeftRight size={13} aria-hidden /> Trace the units of this lot
            </Link>
          )}
          <Link to={`/recall?simulate=${encodeURIComponent(lotId)}`} data-testid="simulate-link" className="inline-flex items-center gap-1.5 text-ui-sm font-semibold text-primary hover:underline">
            <FlaskConical size={13} aria-hidden /> Simulate a recall from this lot
          </Link>
          {(toNum(l.complaint_count) ?? 0) > 0 && (
            <p className="flex items-start gap-1.5 text-ui-xs text-muted-foreground"><ShieldAlert size={12} className="mt-0.5 shrink-0" aria-hidden /> Complaints on a lot are a signal to investigate, not a confirmed cause.</p>
          )}
        </div>
      </div>
    </Card>
  );
}

function PanelFact({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">{k}</dt>
      <dd className="num mt-0.5 break-words">{children}</dd>
    </div>
  );
}
