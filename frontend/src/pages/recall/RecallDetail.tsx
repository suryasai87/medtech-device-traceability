// One recall (GET /api/recall/{recall_id}): the QMS-declared scope against the genealogy scope from the trigger lots
// with the "N lot(s) missed by the QMS scope" callout, the blast radius (units by lifecycle status, countries,
// customers, patients as a token count, complaints) and the affected devices.
import { CheckCircle2, CircleSlash, FlaskConical, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import {
  BlastTiles, ChartCard, CountryTable, EntityChip, ErrorCard, LifecycleChip, RecallClassChip, ScopeGapChip, SimpleTable, SkeletonBlock,
  StatusBars, blastTilesFor, flag, fmtDay, fmtInt, labelOf, splitList, type Col,
} from "@/components/domain";
import { Card, Chip } from "@/components/ui";
import { useApi } from "@/lib/api";
import { str } from "@/lib/safe";
import type { Envelope, Row } from "@/lib/types";
import { asDetail, missedLots, overScoped } from "./model";

export function RecallDetailView({ recallId }: { recallId: string }) {
  const st = useApi<unknown>(`/api/recall/${encodeURIComponent(recallId)}`);
  if (st.data === undefined) {
    if (st.error) return <ErrorCard error={st.error} onRetry={st.reload} title={`Could not load ${recallId}`} />;
    return <SkeletonBlock height={360} />;
  }
  return <Detail d={asDetail(st.data)} env={st.envelope} recallId={recallId} />;
}

function Detail({ d, env, recallId }: { d: ReturnType<typeof asDetail>; env?: Envelope<unknown>; recallId: string }) {
  const s = d.summary;
  const missed = missedLots(d.scope);
  const over = overScoped(d.scope);
  const triggers = splitList(s.trigger_lots).length ? splitList(s.trigger_lots) : splitList(d.scope[0]?.trigger_lots);
  const qms = d.scope.filter((r) => flag(r.in_qms_scope)).length;
  const gen = d.scope.filter((r) => flag(r.in_genealogy_scope)).length;
  const envs = [env];
  return (
    <div className="space-y-5" data-testid="recall-detail" data-recall={recallId}>
      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <EntityChip type="recall" id={recallId} link={false} />
          <RecallClassChip value={s.classification} />
          <Chip tone="neutral">{labelOf(s.action_type)}</Chip>
          <Chip tone="info">{labelOf(s.status)}</Chip>
          <span className="text-ui-xs text-muted-foreground">initiated {fmtDay(s.initiated_date)}{str(s.capa_id) ? ` · ${str(s.capa_id)}` : ""}</span>
        </div>
        <h2 className="mt-1.5 text-ui-xl font-bold">{str(s.title, recallId)}</h2>
        {triggers.length > 0 && (
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-ui-xs text-muted-foreground">
            Trigger component lot{triggers.length === 1 ? "" : "s"} {triggers.map((t) => <EntityChip key={t} type="lot" id={t} />)}
            <Link to={`/recall?simulate=${encodeURIComponent(triggers.join(","))}`} className="ml-1 inline-flex items-center gap-1 font-semibold text-primary hover:underline">
              <FlaskConical size={12} aria-hidden /> re-run in the simulator
            </Link>
          </div>
        )}
      </Card>

      {missed.length > 0 && (
        <div role="alert" data-testid="scope-gap-callout" className="rounded-xl border-2 border-destructive/60 bg-destructive/10 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <ShieldAlert size={20} className="text-destructive" aria-hidden />
            <span className="text-ui-xl font-extrabold text-destructive">{missed.length === 1 ? "1 lot" : `${missed.length} lots`} missed by the QMS scope</span>
          </div>
          <p className="mt-1 text-ui-sm">
            The QMS declared <span className="num font-semibold">{fmtInt(qms)}</span> lot{qms === 1 ? "" : "s"} for {recallId}. Genealogy from
            {" "}{triggers.length ? triggers.join(", ") : "the trigger lots"} reaches <span className="num font-semibold">{fmtInt(gen)}</span> finished lots.
            These lots share the implicated component but are not in the declared scope — a suspected gap to review before the scope is amended:
          </p>
          <ul className="mt-2 space-y-1">
            {missed.map((r) => (
              <li key={str(r.lot_id)} className="flex flex-wrap items-center gap-2 text-ui-sm" data-testid={`missed-${str(r.lot_id)}`}>
                <EntityChip type="lot" id={str(r.lot_id)} />
                <span className="num">{str(r.product_code)}</span>
                <span className="text-muted-foreground"><span className="num text-foreground">{fmtInt(r.units)}</span> units · <span className="num text-foreground">{fmtInt(r.units_in_field)}</span> in the field</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {missed.length === 0 && d.scope.length > 0 && (
        <div data-testid="scope-match" className="flex items-center gap-2 rounded-lg border border-success/45 bg-success/10 px-3 py-2 text-ui-sm">
          <CheckCircle2 size={15} className="text-success" aria-hidden /> The QMS-declared scope covers every lot genealogy links to the trigger{over.length ? `; ${over.length} lot(s) are in the QMS scope without a genealogy link` : ""}.
        </div>
      )}

      <ChartCard title="Blast radius" envelopes={envs} testId="recall-blast"
        subtitle="Every affected unit across the global markets, from the genealogy scope. Patients are counted by keyed-hash token only.">
        <BlastTiles tiles={blastTilesFor(s)} />
      </ChartCard>

      <ChartCard title="QMS scope vs genealogy scope" envelopes={envs} empty={!d.scope.length} emptyTitle="No lot-level scope (firmware-scoped action)" testId="scope-table"
        subtitle="Each lot in either scope: declared by the QMS, reached by genealogy from the trigger lots, or both.">
        <SimpleTable rows={d.scope} cols={SCOPE_COLS} rowKey={(r) => str(r.lot_id)} caption="Recall scope by lot" rowTestId={(r) => `scope-${str(r.lot_id)}`}
          rowClass={(r) => str(r.scope_gap) === "MISSED_BY_QMS" && "bg-destructive/10"} maxHeight={360} />
      </ChartCard>

      <div className="grid gap-5 xl:grid-cols-3">
        <ChartCard title="Units by lifecycle status" envelopes={envs} testId="recall-status">
          <StatusBars byStatus={d.byStatus} />
        </ChartCard>
        <ChartCard title="Units by country" envelopes={envs} testId="recall-country" subtitle="GDPR marks EEA, UK GDPR and Swiss FADP markets (contact data masked; erasure applies).">
          <CountryTable byCountry={d.byCountry} />
        </ChartCard>
        <ChartCard title="Customers" envelopes={envs} empty={!d.byCustomer.length} testId="recall-customers" subtitle="Top 50 accounts by affected units.">
          <SimpleTable rows={d.byCustomer} rowKey={(r) => str(r.customer_id)} caption="Affected customers" maxHeight={360}
            cols={[
              { key: "c", header: "Customer", render: (r: Row) => <><div className="font-semibold">{str(r.customer_name, str(r.customer_id))}</div><div className="num text-ui-2xs text-muted-foreground">{str(r.customer_id)}</div></> },
              { key: "k", header: "Country", render: (r: Row) => <span className="num">{str(r.country_code, "—")}</span> },
              { key: "u", header: "Units", align: "right", render: (r: Row) => fmtInt(r.units ?? r.devices) },
            ]} />
        </ChartCard>
      </div>

      <ChartCard title="Affected devices" envelopes={envs} empty={!d.devices.length} testId="recall-devices"
        subtitle={`Up to 500 units${d.devicesTotal !== undefined ? ` of ${fmtInt(d.devicesTotal)}` : ""}. Open a serial for its full thread.`}>
        <SimpleTable rows={d.devices} cols={DEVICE_COLS} rowKey={(r) => str(r.serial_number)} caption="Affected devices" maxHeight={420} max={500}
          rowTestId={(r) => `rdev-${str(r.serial_number)}`} />
      </ChartCard>
    </div>
  );
}

const YES = <span className="inline-flex items-center gap-1 text-success"><CheckCircle2 size={13} aria-hidden /> yes</span>;
const NO = <span className="inline-flex items-center gap-1 text-muted-foreground"><CircleSlash size={13} aria-hidden /> no</span>;

const SCOPE_COLS: Col<Row>[] = [
  { key: "l", header: "Lot", render: (r) => <EntityChip type="lot" id={str(r.lot_id)} /> },
  { key: "p", header: "Product", render: (r) => <span className="num">{str(r.product_code)}</span> },
  { key: "q", header: "QMS scope", render: (r) => (flag(r.in_qms_scope) ? YES : NO) },
  { key: "g", header: "Genealogy scope", render: (r) => (flag(r.in_genealogy_scope) ? YES : NO) },
  { key: "gap", header: "Gap", render: (r) => <ScopeGapChip value={r.scope_gap} /> },
  { key: "u", header: "Units", align: "right", render: (r) => fmtInt(r.units) },
  { key: "f", header: "In field", align: "right", render: (r) => fmtInt(r.units_in_field) },
];

export const DEVICE_COLS: Col<Row>[] = [
  { key: "s", header: "Serial", render: (r) => <EntityChip type="serial" id={str(r.serial_number)} /> },
  { key: "l", header: "Lot", render: (r) => <span className="num whitespace-nowrap text-ui-xs">{str(r.finished_lot_id)}</span> },
  { key: "st", header: "Status", render: (r) => <LifecycleChip value={r.lifecycle_status} /> },
  { key: "c", header: "Customer", render: (r) => <span className="text-ui-xs">{str(r.customer_name, str(r.customer_id, "—"))} <span className="num text-muted-foreground">{str(r.country_code)}</span></span> },
  { key: "p", header: "Patient", render: (r) => (str(r.patient_token) ? <EntityChip type="patient" id={str(r.patient_token)} link={false} /> : <span className="text-muted-foreground">—</span>) },
  { key: "k", header: "Complaints", align: "right", render: (r) => fmtInt(r.complaint_count) },
  { key: "q", header: "In QMS scope", render: (r) => (r.in_qms_scope === undefined ? <span className="text-muted-foreground">—</span> : flag(r.in_qms_scope) ? YES : <span className="font-semibold text-destructive">no ({labelOf(r.scope_basis)})</span>) },
];
