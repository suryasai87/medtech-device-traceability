// Recall investigations: the list (GET /api/recall/investigations), the investigation drawer (scope snapshot + hash,
// two-person rule, signature history, notification CSV) and the e-signature dialog (POST …/{id}/sign: meaning,
// reason, re-typed email; admins may waive the two-person rule for the demo). Signatures follow the 21 CFR Part 11
// pattern (signer, meaning, reason, time, bound to the reviewed scope hash); the demo shows the controls, it does not
// claim to be a validated system.
import { Download, FileSignature, Fingerprint, RefreshCcw, ShieldAlert, Users } from "lucide-react";
import { useEffect, useState } from "react";
import {
  BlastTiles, ChartCard, Drawer, EntityChip, ErrorCard, InvestigationStatusChip, MeaningChip, RecallClassChip, SimpleTable, SkeletonBlock,
  StatusBars, blastTilesFor, fmtTs, rowsOf, sameText, splitList, useMe, useWrite, type Identity,
} from "@/components/domain";
import { Button, Chip, Modal, cx, inputCls } from "@/components/ui";
import { api, useApi, type ApiState } from "@/lib/api";
import { str } from "@/lib/safe";
import type { Envelope, Row } from "@/lib/types";
import { asInvestigation, isApproved, isCreator, type Investigation } from "./model";

export function InvestigationList({ st, onOpen }: { st: ApiState<unknown>; onOpen: (id: string) => void }) {
  const rows = rowsOf(st.data).sort((a, b) => str(b.created_at).localeCompare(str(a.created_at)));
  return (
    <ChartCard title="Recall investigations" envelopes={[st.envelope]} loading={st.loading} error={st.error} onRetry={st.reload}
      empty={!rows.length} emptyTitle="No investigation yet" emptyHint="Run the simulator and open an investigation from its blast radius." testId="inv-list"
      subtitle="Scope snapshots under review in the app's own Lakebase tables — e-signed, two-person approved, never written back to the QMS.">
      <SimpleTable rows={rows} caption="Recall investigations" rowKey={(r) => str(r.investigation_id, str(r.id))} rowTestId={(r) => `inv-${str(r.investigation_id, str(r.id))}`}
        onRowClick={(r) => onOpen(str(r.investigation_id, str(r.id)))}
        cols={[
          { key: "t", header: "Investigation", render: (r: Row) => <><div className="font-semibold text-primary">{str(r.title)}</div><div className="num text-ui-2xs text-muted-foreground">{str(r.investigation_id, str(r.id)).slice(0, 8)}</div></> },
          { key: "s", header: "Status", render: (r: Row) => <InvestigationStatusChip value={r.status} /> },
          { key: "h", header: "Hazard", render: (r: Row) => <RecallClassChip value={r.hazard_class} /> },
          { key: "l", header: "Trigger lots", render: (r: Row) => <span className="num text-ui-xs">{splitList(r.trigger_lot_ids).join(", ")}</span> },
          { key: "c", header: "Created", render: (r: Row) => <span className="text-ui-xs">{str(r.created_by)}<span className="block text-muted-foreground">{fmtTs(r.created_at)}</span></span> },
        ]} />
    </ChartCard>
  );
}

export function InvestigationDrawer({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const st = useApi<unknown>(id ? `/api/recall/investigations/${encodeURIComponent(id)}` : null);
  const inv = st.data !== undefined ? asInvestigation(st.data) : undefined;
  const me = useMe();
  const [signing, setSigning] = useState(false);
  const [rescoping, setRescoping] = useState(false);
  const csv = `/api/recall/investigations/${encodeURIComponent(id)}/notifications.csv`;
  const closed = inv ? ["APPROVED", "REJECTED"].includes(inv.status.toUpperCase()) : false;
  return (
    <Drawer open={!!id} onClose={onClose} testId="inv-drawer"
      title={inv?.title || "Recall investigation"}
      subtitle={inv ? <span className="num">{inv.id}</span> : undefined}
      footer={inv && (
        <>
          <a href={csv} download data-testid="csv-link"
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-secondary px-3.5 py-2 text-ui-sm font-semibold hover:bg-accent">
            <Download size={14} aria-hidden /> Download notification list (CSV)
          </a>
          {inv.drift.drifted && !closed && (
            <Button onClick={() => setRescoping(true)} data-testid="rescope-open" title="Recompute the scope from current data (earlier reviews will no longer match)">
              <RefreshCcw size={14} aria-hidden /> Re-scope…
            </Button>
          )}
          <Button variant="primary" onClick={() => setSigning(true)} disabled={closed} data-testid="sign-open"
            title={closed ? `This investigation is ${inv.status.toLowerCase()}` : "Sign this investigation"}>
            <FileSignature size={14} aria-hidden /> Sign…
          </Button>
        </>
      )}>
      {st.data === undefined && st.loading && <SkeletonBlock height={320} />}
      {st.data === undefined && st.error !== undefined && <ErrorCard error={st.error} onRetry={st.reload} title="Could not load this investigation" />}
      {inv && <InvestigationBody inv={inv} me={me} env={st.envelope} />}
      {inv && (
        <RescopeDialog open={rescoping} inv={inv} onClose={() => setRescoping(false)}
          onDone={() => {
            setRescoping(false);
            st.reload();
            onChanged();
          }} />
      )}
      {inv && (
        <SignDialog open={signing} inv={inv} me={me} onClose={() => setSigning(false)}
          onSigned={() => {
            setSigning(false);
            st.reload();
            onChanged();
          }} />
      )}
    </Drawer>
  );
}

function InvestigationBody({ inv, me, env }: { inv: Investigation; me: Identity; env?: Envelope<unknown> }) {
  const finished = Array.isArray(inv.scope.finished_lots) ? (inv.scope.finished_lots as unknown[]).length : splitList(inv.scope.finished_lots).length || undefined;
  const approvers = inv.signatures.filter((s) => str(s.meaning).toUpperCase() === "APPROVED");
  return (
    <div className="space-y-4 text-ui-sm" data-testid="inv-body">
      <div className="flex flex-wrap items-center gap-1.5">
        <InvestigationStatusChip value={inv.status} />
        <RecallClassChip value={inv.hazardClass} />
        {inv.version !== undefined && <Chip tone="neutral">version {inv.version}</Chip>}
        <span className="text-ui-xs text-muted-foreground">opened by {inv.createdBy || "—"} · {fmtTs(inv.createdAt)}</span>
      </div>
      <div className="flex flex-wrap items-center gap-1 text-ui-xs text-muted-foreground">
        Trigger lots {inv.triggerLots.map((l) => <EntityChip key={l} type="lot" id={l} />)}
      </div>
      {inv.rationale && <p className="rounded-lg border border-border bg-background/50 px-3 py-2">{inv.rationale}</p>}

      <section aria-label="Scope snapshot">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-ui-md font-bold">Scope snapshot</h3>
          <span className="inline-flex items-center gap-1 text-ui-2xs text-muted-foreground" title="Signatures are bound to this hash; if the scope changes, signing is refused">
            <Fingerprint size={11} aria-hidden /> <span className="num" data-testid="scope-hash">{inv.scopeHash || "—"}</span>
          </span>
        </div>
        {Object.keys(inv.scope).length ? (
          <>
            <BlastTiles tiles={blastTilesFor(inv.scope, { finishedLots: finished })} testId="inv-tiles" cols={3} />
            {inv.scope.by_status !== undefined && <div className="mt-3"><StatusBars byStatus={inv.scope.by_status} testId="inv-status" /></div>}
          </>
        ) : <p className="text-muted-foreground">No scope snapshot on this record.</p>}
        {(inv.deviceCount ?? inv.devices.length) > 0 && (
          <p className="mt-2 text-ui-xs text-muted-foreground" data-testid="inv-device-count">
            {(inv.deviceCount ?? inv.devices.length).toLocaleString("en-US")} devices frozen in the snapshot (the notification list is built from them).
          </p>
        )}
        {inv.drift.checked && (
          <div data-testid="scope-drift" className={cx("mt-2 flex items-start gap-1.5 rounded-lg border px-2.5 py-1.5 text-ui-xs",
            inv.drift.drifted ? "border-warning/50 bg-warning/10" : "border-success/40 bg-success/10")}>
            {inv.drift.drifted ? <ShieldAlert size={13} className="mt-0.5 shrink-0 text-warning" aria-hidden /> : <Fingerprint size={13} className="mt-0.5 shrink-0 text-success" aria-hidden />}
            {inv.drift.drifted
              ? <span>Live data now gives a different scope ({inv.drift.currentUnits !== undefined ? `${inv.drift.currentUnits.toLocaleString("en-US")} units` : "changed devices"}). Signatures bind to the snapshot above; re-scope to review the current blast radius.</span>
              : <span>The snapshot still matches the live genealogy scope.</span>}
          </div>
        )}
      </section>

      <section aria-label="Two-person rule" data-testid="two-person-rule" className="rounded-lg border border-info/40 bg-info/10 px-3 py-2">
        <div className="flex items-center gap-2 font-semibold"><Users size={14} aria-hidden /> Two-person rule</div>
        <p className="mt-0.5 text-ui-xs text-muted-foreground">
          The approver must be a different person from the creator ({inv.createdBy || "unknown"}). Anyone may record a review; only one approval is accepted.
          {isCreator(inv, me.email) && " You opened this investigation, so your approval will be refused unless an admin waives the rule for the demo."}
        </p>
        {approvers.length > 0 && <p className="mt-1 text-ui-xs">Approved by <span className="font-semibold">{str(approvers[0].signer)}</span> ({str(approvers[0].two_person_rule) === "WAIVED_DEMO" ? "rule waived for the demo" : "two-person rule met"}).</p>}
      </section>

      <ChartCard title="Signature history" envelopes={[env]} empty={!inv.signatures.length} emptyTitle="Not signed yet" testId="sig-history">
        <ol className="space-y-2">
          {inv.signatures.map((s, i) => (
            <li key={str(s.signature_id, String(i))} className="rounded-lg border border-border px-3 py-2" data-testid={`sig-${i}`}>
              <div className="flex flex-wrap items-center gap-2">
                <MeaningChip value={s.meaning} />
                <span className="font-semibold">{str(s.signer)}</span>
                <span className="num text-ui-xs text-muted-foreground">{fmtTs(s.signed_at)}</span>
                {str(s.two_person_rule) && <Chip tone={str(s.two_person_rule) === "WAIVED_DEMO" ? "warning" : "success"}>{str(s.two_person_rule) === "WAIVED_DEMO" ? "two-person rule waived (demo)" : "two-person rule met"}</Chip>}
                {s.seal_verified === true && <Chip tone="success" title="HMAC seal in the audit trail matches this signature record"><span data-testid="seal-ok">seal verified</span></Chip>}
                {s.seal_verified === false && <Chip tone="danger" title="The signature record no longer matches its audit seal"><span data-testid="seal-bad">seal mismatch</span></Chip>}
              </div>
              <div className="mt-1 text-ui-xs">“{str(s.reason)}”</div>
              <div className="num mt-0.5 text-ui-2xs text-muted-foreground">scope {str(s.scope_hash, "—")}</div>
            </li>
          ))}
        </ol>
      </ChartCard>
      {isApproved(inv) && <p className="text-ui-xs text-muted-foreground">Approved investigations are closed to further signatures.</p>}
    </div>
  );
}

const MEANINGS = [
  { value: "REVIEWED", label: "Reviewed", hint: "I reviewed the scope snapshot." },
  { value: "APPROVED", label: "Approved", hint: "I approve this scope for the recall decision." },
  { value: "REJECTED", label: "Rejected", hint: "I reject this scope; it needs rework." },
] as const;

export function SignDialog({ open, inv, me, onClose, onSigned }: {
  open: boolean; inv: Investigation; me: Identity; onClose: () => void; onSigned: () => void;
}) {
  const [meaning, setMeaning] = useState<string>("REVIEWED");
  const [reason, setReason] = useState("");
  const [email, setEmail] = useState("");
  const [waive, setWaive] = useState(false);
  const [touched, setTouched] = useState(false);
  const w = useWrite();
  const { clear } = w;
  useEffect(() => {
    if (open) {
      setMeaning("REVIEWED");
      setReason("");
      setEmail("");
      setWaive(false);
      setTouched(false);
      clear();
    }
  }, [open, clear]);
  const reasonMissing = reason.trim().length < 3;
  const emailBad = !sameText(email, me.email);
  const selfApprove = meaning === "APPROVED" && isCreator(inv, me.email);
  const submit = async () => {
    setTouched(true);
    if (reasonMissing || emailBad || !me.email) return;
    const body: Record<string, unknown> = { meaning, reason: reason.trim(), confirm_email: email.trim(), scope_hash: inv.scopeHash };
    if (selfApprove && me.isAdmin && waive) body.waive_two_person = true;
    const r = await w.run(() => api.post(`/api/recall/investigations/${encodeURIComponent(inv.id)}/sign`, body), `Signature recorded: ${meaning.toLowerCase()}`);
    if (r !== undefined) onSigned();
  };
  return (
    <Modal open={open} onClose={onClose} title="Electronic signature"
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={submit} busy={w.busy} data-testid="sign-submit"><FileSignature size={14} aria-hidden /> Sign</Button></>}>
      <div className="space-y-3 text-ui-sm" data-testid="sign-dialog">
        <p className="text-ui-xs text-muted-foreground">
          Your signature records who you are, what it means, why, and when, bound to scope <span className="num text-foreground">{inv.scopeHash || "—"}</span>.
          {me.email ? <> Signing as <span className="font-semibold text-foreground">{me.email}</span>.</> : " Sign-in identity unknown: signing is unavailable."}
        </p>
        <fieldset>
          <legend className="mb-1 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Meaning</legend>
          <div className="grid gap-1.5 sm:grid-cols-3">
            {MEANINGS.map((m) => (
              <label key={m.value} className={cx("flex cursor-pointer items-start gap-2 rounded-lg border px-2.5 py-2", meaning === m.value ? "border-primary bg-primary/10" : "border-border")}>
                <input type="radio" name="sign-meaning" value={m.value} checked={meaning === m.value} onChange={() => setMeaning(m.value)} className="mt-1" />
                <span><span className="font-semibold">{m.label}</span><span className="block text-ui-2xs text-muted-foreground">{m.hint}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        {selfApprove && (
          <div data-testid="self-approve-warning" className="rounded-lg border border-warning/50 bg-warning/10 px-3 py-2 text-ui-xs">
            <div className="flex items-center gap-1.5 font-semibold"><ShieldAlert size={13} aria-hidden /> You opened this investigation</div>
            Under the two-person rule your approval will be refused. Ask a second reviewer to approve{me.isAdmin ? ", or waive the rule for the demo" : ""}.
            {me.isAdmin && (
              <label className="mt-1.5 flex items-center gap-2 font-semibold">
                <input type="checkbox" name="waive-two-person" checked={waive} onChange={(e) => setWaive(e.target.checked)} />
                Waive the two-person rule (demo only — recorded as WAIVED_DEMO)
              </label>
            )}
          </div>
        )}
        <div>
          <label htmlFor="sign-reason" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Reason (required)</label>
          <textarea id="sign-reason" name="sign-reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} className={inputCls}
            aria-invalid={touched && reasonMissing} placeholder="Why you are signing with this meaning" />
          {touched && reasonMissing && <p className="mt-1 text-ui-xs text-destructive" role="alert">A reason is required for an electronic signature (at least 3 characters).</p>}
        </div>
        <div>
          <label htmlFor="sign-email" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Re-type your email to confirm</label>
          <input id="sign-email" name="sign-email" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} className={inputCls}
            aria-invalid={touched && emailBad} />
          {touched && emailBad && <p className="mt-1 text-ui-xs text-destructive" role="alert">The email must match your sign-in identity exactly.</p>}
        </div>
        {w.error !== undefined && <ErrorCard error={w.error} compact testId="sign-error" />}
      </div>
    </Modal>
  );
}

function RescopeDialog({ open, inv, onClose, onDone }: { open: boolean; inv: Investigation; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const w = useWrite();
  const { clear } = w;
  useEffect(() => {
    if (open) {
      setReason("");
      setTouched(false);
      clear();
    }
  }, [open, clear]);
  const missing = !reason.trim();
  const submit = async () => {
    setTouched(true);
    if (missing) return;
    const r = await w.run(() => api.post(`/api/recall/investigations/${encodeURIComponent(inv.id)}/rescope`, { reason: reason.trim() }), "Scope recomputed from current data");
    if (r !== undefined) onDone();
  };
  return (
    <Modal open={open} onClose={onClose} title="Re-scope the investigation"
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={submit} busy={w.busy} data-testid="rescope-submit">Re-scope</Button></>}>
      <div className="space-y-3 text-ui-sm" data-testid="rescope-dialog">
        <p className="text-ui-xs text-muted-foreground">
          The server recomputes the blast radius for {inv.triggerLots.join(", ")} from current data, replaces the snapshot and its hash, and sets the
          status back to draft. Earlier reviews stay in the history but no longer match the new scope.
        </p>
        <div>
          <label htmlFor="rescope-reason" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Reason (required)</label>
          <textarea id="rescope-reason" name="rescope-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} className={inputCls} aria-invalid={touched && missing} />
          {touched && missing && <p className="mt-1 text-ui-xs text-destructive" role="alert">A reason is required.</p>}
        </div>
        {w.error !== undefined && <ErrorCard error={w.error} compact testId="rescope-error" />}
      </div>
    </Modal>
  );
}
