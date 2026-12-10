// /recall — Recall Impact (CONTRACT §11 page 8): recall list → detail (QMS scope vs genealogy scope with the
// "1 lot missed by the QMS scope" callout, units by status, countries, customers, patients as tokens, complaints),
// the recall simulator (lots → blast radius in ms) and governed investigations with e-signatures + notification CSV.
// Deep links: ?recall=RCL-…, ?simulate=CL-24117,TI-5531, ?inv=<investigation id>.
import { ShieldAlert } from "lucide-react";
import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ChartCard, DomainHeader, EntityChip, RecallClassChip, SimpleTable, fmtDay, fmtInt, labelOf, rowsOf, type Col,
} from "@/components/domain";
import { Chip, cx } from "@/components/ui";
import { useApi } from "@/lib/api";
import { toNum } from "@/lib/format";
import { str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { InvestigationDrawer, InvestigationList } from "./Investigation";
import { RecallDetailView } from "./RecallDetail";
import { Simulator } from "./Simulator";

export default function RecallImpact() {
  const [params, setParams] = useSearchParams();
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    setParams(next, { replace: true });
  };
  const list = useApi<unknown>("/api/recall/list");
  const recalls = useMemo(() => rowsOf(list.data).sort((a, b) =>
    (toNum(b.missed_lots) ?? 0) - (toNum(a.missed_lots) ?? 0) || str(b.initiated_date).localeCompare(str(a.initiated_date))), [list.data]);
  const selected = params.get("recall") ?? str(recalls[0]?.recall_id);
  const simulate = params.get("simulate") ?? "";
  const inv = params.get("inv") ?? "";
  const invs = useApi<unknown>("/api/recall/investigations");

  return (
    <div className="space-y-5" data-testid="page-recall">
      <DomainHeader eyebrow="Recall" title="Recall Impact" envelopes={[list.envelope, invs.envelope]}
        purpose="Which devices need action, in which markets: compare the QMS-declared recall scope with the genealogy blast radius, simulate new triggers in milliseconds and take an investigation through e-signature." />

      <ChartCard title="Recalls and field actions" envelopes={[list.envelope]} loading={list.loading} error={list.error} onRetry={list.reload}
        empty={!recalls.length} emptyTitle="No recall or field action" testId="recall-list"
        subtitle="Select one to compare its scopes. A scope gap means genealogy reaches lots the QMS scope does not list.">
        <SimpleTable rows={recalls} cols={listCols(selected)} rowKey={(r) => str(r.recall_id)} caption="Recalls" rowTestId={(r) => `recall-row-${str(r.recall_id)}`}
          onRowClick={(r) => set({ recall: str(r.recall_id) })} rowClass={(r) => str(r.recall_id) === selected && "bg-accent/50"} maxHeight={280} />
      </ChartCard>

      {selected && <RecallDetailView key={selected} recallId={selected} />}

      <div id="simulator">
        <Simulator initial={simulate} onOpened={(id) => {
          invs.reload();
          set({ inv: id });
        }} />
      </div>

      <InvestigationList st={invs} onOpen={(id) => set({ inv: id })} />
      <InvestigationDrawer id={inv} onClose={() => set({ inv: null })} onChanged={() => invs.reload()} />
    </div>
  );
}

function listCols(selected: string): Col<Row>[] {
  return [
    { key: "id", header: "Recall", render: (r) => <span className={cx("inline-flex", str(r.recall_id) === selected && "font-semibold")}><EntityChip type="recall" id={str(r.recall_id)} link={false} /></span> },
    { key: "t", header: "Title", render: (r) => <span className="text-ui-sm">{str(r.title)}</span> },
    { key: "c", header: "Class", render: (r) => <RecallClassChip value={r.classification} /> },
    { key: "a", header: "Action", render: (r) => <span className="text-ui-xs">{labelOf(r.action_type)} · {labelOf(r.status)}</span> },
    { key: "d", header: "Initiated", render: (r) => <span className="whitespace-nowrap text-ui-xs">{fmtDay(r.initiated_date)}</span> },
    { key: "u", header: "Affected units", align: "right", render: (r) => fmtInt(r.affected_units) },
    { key: "g", header: "Scope gap", render: (r) => ((toNum(r.missed_lots) ?? 0) > 0
      ? <Chip tone="danger" icon={<ShieldAlert size={11} aria-hidden />}><span data-testid="list-gap">{fmtInt(r.missed_lots)} missed by QMS</span></Chip>
      : <span className="text-ui-xs text-muted-foreground">none</span>) },
  ];
}
