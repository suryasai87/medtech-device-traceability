// /data-model — Data Model (CONTRACT §11 page 11, house rule 8): the er-data-model explorer (Architecture → Domains →
// Entities → Columns; medallion + ML + governance + Lakebase swimlanes; SAP / Salesforce / MES / IoT / QMS outside the
// boundary, referenced and never written; Export SVG / Download PNG) over GET /api/data-model, plus a searchable
// table catalogue.
import { ChevronDown, ChevronRight, Database, Search, Server } from "lucide-react";
import { useMemo, useState } from "react";
import { Card, Chip, Empty, ErrorState, Loading, cx, inputCls } from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtCount } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import { useTheme } from "@/lib/theme";
import { ErExplorer, toErModel, type ErModel, type ErTable } from "@/modules/datamodel";
import { ChipFor, PlatformHeader, firstNote } from "./shared";

const LANE_TONE: Record<string, string> = {
  bronze: "hsl(var(--db-orange))", silver: "hsl(var(--azure))", gold: "hsl(var(--warning))", ml: "hsl(var(--success))",
  gov: "hsl(262 45% 62%)", lakebase: "hsl(var(--db-teal))",
};

export function filterTables(model: ErModel, q: string, lane: string): ErTable[] {
  const needle = q.trim().toLowerCase();
  return model.tables.filter((t) => (lane === "all" || t.lane === lane) && (!needle
    || [t.name, t.label, t.fullName, t.comment, t.schema].some((x) => x.toLowerCase().includes(needle))
    || t.columns.some((c) => `${c.name} ${c.comment}`.toLowerCase().includes(needle))));
}

function TableRow({ t, open, onToggle, domain }: { t: ErTable; open: boolean; onToggle: () => void; domain: string }) {
  return (
    <li className="rounded-lg border border-border bg-background/40" style={{ borderLeft: `3px solid ${LANE_TONE[t.lane] ?? "hsl(var(--border))"}` }} data-testid={`dm-table-${t.id}`}>
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full items-start gap-2 px-3 py-2 text-left">
        {open ? <ChevronDown size={14} aria-hidden className="mt-0.5 shrink-0" /> : <ChevronRight size={14} aria-hidden className="mt-0.5 shrink-0" />}
        <span className="min-w-0 flex-1">
          <span className="num block truncate text-ui-sm font-medium">{t.name}</span>
          <span className={cx("block text-ui-xs text-muted-foreground", !open && "line-clamp-1")}>{t.comment || t.label}</span>
        </span>
        <span className="num shrink-0 text-right text-ui-2xs text-muted-foreground">
          {t.rowCount !== null && <span className="block">{fmtCount(t.rowCount)} rows</span>}
          <span className="block">{t.columns.length} cols · {domain}</span>
        </span>
      </button>
      {open && t.columns.length > 0 && (
        <table className="w-full border-t border-border text-ui-xs" aria-label={`Columns of ${t.name}`}>
          <tbody>
            {t.columns.map((c) => (
              <tr key={c.name} className="border-t border-border/60 first:border-t-0">
                <td className="num px-3 py-1 align-top">{c.name}{c.pk && <span className="ml-1 text-warning" title="primary key">PK</span>}</td>
                <td className="num px-2 py-1 align-top text-muted-foreground">{c.type}</td>
                <td className="px-3 py-1 text-muted-foreground">{c.comment}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </li>
  );
}

export default function DataModel() {
  const state = useApi<unknown>("/api/data-model");
  const dark = useTheme().theme === "dark";
  const model = useMemo(() => (state.data !== undefined ? toErModel(state.data) : null), [state.data]);
  const [q, setQ] = useState("");
  const [lane, setLane] = useState("all");
  const [open, setOpen] = useState<Set<string>>(new Set());
  const catalog = str(asObject(state.data).catalog);
  const shown = model ? filterTables(model, q, lane) : [];
  const domainName = (id: string) => model?.domains.find((d) => d.id === id)?.name ?? id;
  const toggle = (id: string) => {
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  };

  return (
    <div className="space-y-5" data-testid="data-model-page">
      <PlatformHeader title="Data Model"
        subtitle="From the five systems of record (referenced, never written back) through bronze → silver → gold → ML, governance and Lakebase: every domain, entity and column, with the Unity Catalog comments."
        actions={<><ChipFor state={state} />{catalog && <Chip tone="primary" className="num">{catalog}</Chip>}</>} />
      {state.error && !state.data ? <ErrorState error={state.error} onRetry={state.reload} title="Could not load the data model" />
        : !model ? <Loading label="Loading the data model…" />
        : !model.tables.length ? (
          <Empty title="No tables reported yet">
            {str(asObject(state.data).error) || firstNote(state) || "The data contract has not been generated for this deployment yet."}
          </Empty>
        ) : (
          <>
            <Card id="architecture-to-columns" title="Architecture to columns"
              subtitle="Zoom from the systems of record and the Databricks layers down to every domain, entity and column. Click to zoom in; scroll or pinch to zoom; the breadcrumb takes you back up.">
              <ErExplorer model={model} dark={dark} filePrefix="mdt-data-model" sourceSlot={<ChipFor state={state} />} />
            </Card>
            <Card title="Table catalogue" subtitle={`${model.tables.length} tables across ${model.lanes.length} layers and ${model.domains.length} domains.`}
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative">
                    <Search size={13} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
                    <label htmlFor="dm-filter" className="sr-only">Filter tables and columns</label>
                    <input id="dm-filter" name="dm-filter" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter tables, columns, comments…" className={cx(inputCls, "w-64 py-1.5 pl-8")} />
                  </div>
                  <div role="radiogroup" aria-label="Layer" className="flex flex-wrap gap-1">
                    {[{ id: "all", title: "All" }, ...model.lanes].map((l) => (
                      <button key={l.id} type="button" role="radio" aria-checked={lane === l.id} onClick={() => setLane(l.id)}
                        className={cx("rounded-full border px-2.5 py-1 text-ui-xs font-semibold", lane === l.id ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:text-foreground")}>
                        {l.id === "lakebase" ? <Server size={11} className="mr-1 inline" aria-hidden /> : l.id !== "all" ? <Database size={11} className="mr-1 inline" aria-hidden /> : null}{l.title}
                      </button>
                    ))}
                  </div>
                </div>
              }>
              {!shown.length ? <Empty title="No table matches the filter" /> : (
                <ul className="grid gap-2 md:grid-cols-2 2xl:grid-cols-3" data-testid="dm-catalogue">
                  {shown.map((t) => <TableRow key={t.id} t={t} domain={domainName(t.domain)} open={open.has(t.id) || q.trim().length > 1} onToggle={() => toggle(t.id)} />)}
                </ul>
              )}
            </Card>
          </>
        )}
    </div>
  );
}
