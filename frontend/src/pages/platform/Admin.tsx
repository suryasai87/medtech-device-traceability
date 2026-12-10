// /admin — Admin (CONTRACT §11 page 12, §10 admin endpoints): app-admin delegation (GET/POST/DELETE /api/admins;
// workspace-user search or any email, reason required, confirm modal, deployment admins not removable), read-tier
// health (GET /api/health), the latest runs of the four jobs (GET /api/admin/jobs), reset demo with a reason
// (POST /api/admin/reset-demo) and the audit log (GET /api/audit). Non-admins see a read-only notice and the tiers.
import {
  Activity, CheckCircle2, ExternalLink, Lock, PlayCircle, RotateCcw, ScrollText, Search, ShieldCheck, UserMinus, UserPlus, XCircle,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Button, Card, Chip, DataTable, Empty, ErrorState, Field, Loading, Modal, cx, inputCls } from "@/components/ui";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, messageOf, qs, useApi } from "@/lib/api";
import { DASH, fmtCell, fmtCount, fmtDate, humanize } from "@/lib/format";
import { asArray, asObject, pick, str } from "@/lib/safe";
import type { AdminEntry, AdminsData, AuditEvent, Health, Me, TierHealth } from "@/lib/types";
import { ChipFor, PlatformHeader, firstNote, rowsFrom, safeHref, statusTone, toIso } from "./shared";

export const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
export const DIRECTORY_DEBOUNCE_MS = 250;

export function adminsOf(data: unknown): AdminEntry[] {
  return asArray<AdminEntry>(Array.isArray(data) ? data : asObject(data).admins).filter((a) => a && str(pick(a, "email")))
    .filter((a) => !str(asObject(a).revoked_at));
}

/** Deployment admins (deployer / bootstrap from the app env) cannot be revoked in-app. */
export function isRevocable(a: AdminEntry): boolean {
  if (a.revocable === false) return false;
  const src = str(a.source).toLowerCase();
  return !(src.includes("bootstrap") || src.includes("deployer") || src.includes("env"));
}

export function sourceLabel(a: AdminEntry): string {
  const src = str(a.source).toLowerCase();
  if (src.includes("deployer")) return "deployer";
  if (src.includes("bootstrap") || src.includes("env")) return "bootstrap";
  return "granted";
}

/** Emails the app already knows (admins, audit actors / targets, me): offered when the directory has no match. */
export function knownEmails(admins: AdminEntry[], audit: AuditEvent[], me?: string): string[] {
  const out = new Set<string>();
  const add = (v: unknown) => { const s = str(v).trim().toLowerCase(); if (EMAIL_RE.test(s)) out.add(s); };
  admins.forEach((a) => { add(a.email); add(a.granted_by); });
  audit.forEach((e) => { add(e.actor); add(e.target); });
  add(me);
  return [...out].sort();
}

/** Deleted-row counts from the reset response: {deleted: {table: n}} | {counts: …} | a flat {table: n} map. */
export function deletedCounts(data: unknown): [string, number][] {
  const d = asObject(data);
  const src = asObject(d.deleted ?? d.counts ?? d.removed ?? d);
  return Object.entries(src).filter(([, v]) => typeof v === "number" && Number.isFinite(v)).map(([k, v]) => [k, v as number]);
}

// ── tiers ───────────────────────────────────────────────────────────────────────────────────────────────────────
function TierCard({ name, t, hint }: { name: string; t?: TierHealth; hint: string }) {
  const ok = t?.ok === true;
  const known = typeof t?.ok === "boolean";
  return (
    <div data-testid={`tier-${name.toLowerCase().replace(/\s+/g, "-")}`} data-ok={known ? String(ok) : "unknown"}
      className={cx("rounded-xl border p-3", !known ? "border-border" : ok ? "border-success/40 bg-success/5" : "border-warning/40 bg-warning/5")}>
      <div className="flex items-center gap-2">
        {!known ? <Activity size={15} className="text-muted-foreground" aria-hidden /> : ok ? <CheckCircle2 size={15} className="text-success" aria-hidden /> : <XCircle size={15} className="text-warning" aria-hidden />}
        <span className="text-ui-sm font-bold">{name}</span>
        <span className="ml-auto text-ui-xs font-semibold">{!known ? "unknown" : ok ? "ok" : "degraded"}</span>
      </div>
      <p className="mt-1 text-ui-xs text-muted-foreground">{str(t?.reason) || (typeof t?.tables === "number" ? `${t.tables} bundled tables` : hint)}</p>
    </div>
  );
}

export function HealthPanel() {
  const h = useApi<Health>("/api/health");
  const d = asObject(h.data) as Health;
  const tiers = asObject(d.tiers) as NonNullable<Health["tiers"]>;
  return (
    <Card title={<span className="inline-flex items-center gap-2"><Activity size={15} aria-hidden className="text-teal" /> Read tiers</span>}
      subtitle="Reads fall back Lakebase → SQL warehouse → bundled synthetic snapshot, so pages never fail. Writes need Lakebase."
      actions={str(d.version) ? <Chip className="num">v{str(d.version)}</Chip> : undefined}>
      <div data-testid="health">
        {h.error && !h.data ? <ErrorState error={h.error} onRetry={h.reload} title="Could not read the health endpoint" />
          : !h.data ? <Loading label="Checking tiers…" className="py-3" />
          : (
            <div className="space-y-2">
              <div className="grid gap-2 md:grid-cols-3">
                <TierCard name="Lakebase" t={tiers.lakebase} hint="serving_* tables and the app's writes" />
                <TierCard name="Warehouse" t={tiers.warehouse} hint="gold through the SQL warehouse" />
                <TierCard name="Snapshot" t={tiers.snapshot} hint="bundled synthetic snapshot" />
              </div>
              <p className="text-ui-xs text-muted-foreground">Status <b className="text-foreground">{str(d.status, "unknown")}</b></p>
            </div>
          )}
      </div>
    </Card>
  );
}

// ── jobs ────────────────────────────────────────────────────────────────────────────────────────────────────────
export interface JobRun { runId: string; state: string; message: string; started?: string; ended?: string; durationSec: number | null; runUrl: string | null }
export interface JobRunRow extends JobRun { job: string; jobId: string; jobUrl: string | null; note: string; history: JobRun[] }

function runOf(raw: unknown): JobRun {
  const run = asObject(raw);
  const started = toIso(run.start_time ?? run.started_at);
  const ended = toIso(run.end_time ?? run.ended_at);
  const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const dur = num(run.duration_s) ?? num(run.duration_sec) ?? (num(run.run_duration) !== null ? num(run.run_duration)! / 1000 : null)
    ?? (num(run.duration_ms) !== null ? num(run.duration_ms)! / 1000 : null)
    ?? (started && ended ? (Date.parse(ended) - Date.parse(started)) / 1000 : null);
  return {
    runId: str(run.run_id),
    state: str(run.result_state) || str(run.state) || str(run.life_cycle_state) || str(run.status),
    message: str(run.state_message) || str(run.message),
    started, ended,
    durationSec: dur !== null && Number.isFinite(dur) && dur >= 0 ? dur : null,
    runUrl: safeHref(run.url ?? run.run_page_url),
  };
}

/** /api/admin/jobs: a list (or {jobs}) of {job|key, label|name, job_id, url, runs[] (newest first) | latest_run}. */
export function jobRunsOf(data: unknown): JobRunRow[] {
  return rowsFrom(data, "jobs").map((j) => {
    const runs = asArray(j.runs ?? j.latest_runs);
    const latest = j.latest_run ?? j.last_run ?? runs[0];
    const head = latest ? runOf(latest) : { runId: "", state: "NO_RUNS", message: "", durationSec: null, runUrl: null };
    return {
      ...head,
      job: str(j.label) || str(j.name) || str(j.job_name) || str(j.key) || str(j.job) || str(j.job_id) || DASH,
      jobId: str(j.job_id),
      jobUrl: safeHref(j.url ?? j.job_url),
      note: str(j.note) || str(j.reason) || str(j.error),
      history: runs.map(runOf),
    };
  });
}

function fmtDuration(s: number | null): string {
  if (s === null) return DASH;
  if (s < 120) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

function JobsPanel() {
  const s = useApi<unknown>("/api/admin/jobs");
  const rows = jobRunsOf(s.data);
  return (
    <Card title={<span className="inline-flex items-center gap-2"><PlayCircle size={15} aria-hidden className="text-primary" /> Latest job runs</span>}
      subtitle="The setup, stream-cycle, ML-retrain and GDPR-erasure jobs of this bundle. Links open the run in the workspace (your own permissions apply)."
      actions={<><ChipFor state={s} /><Button size="sm" variant="ghost" onClick={s.reload} aria-label="Refresh job runs"><RotateCcw size={12} aria-hidden /> Refresh</Button></>}>
      <div data-testid="jobs">
        {s.error && !s.data ? <ErrorState error={s.error} onRetry={s.reload} title="Could not load the job runs" />
          : s.loading && !s.data ? <Loading label="Loading job runs…" className="py-3" />
          : !rows.length ? <Empty title="No jobs reported">{firstNote(s) ?? "The bundle's jobs are not deployed in this workspace yet."}</Empty>
          : (
            <div className="scroll-y overflow-x-auto rounded-lg border border-border">
              <table className="w-full border-collapse text-left text-ui-sm">
                <caption className="sr-only">Latest run of each job</caption>
                <thead className="bg-muted"><tr>{["Job", "State", "Started", "Duration", "Run"].map((h) => <th key={h} scope="col" className="whitespace-nowrap px-3 py-2 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{h}</th>)}</tr></thead>
                <tbody>
                  {rows.map((r, i) => (
                    <tr key={`${r.job}-${i}`} className="border-t border-border align-top" data-testid={`job-${r.job}`}>
                      <td className="px-3 py-2">
                        {r.jobUrl ? <a href={r.jobUrl} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-semibold text-primary hover:underline">{r.job} <ExternalLink size={11} aria-hidden /></a>
                          : <span className="font-semibold">{r.job}</span>}
                        {r.note && <div className="text-ui-2xs text-muted-foreground">{r.note}</div>}
                      </td>
                      <td className="px-3 py-2">
                        <Chip tone={statusTone(r.state)}>{r.state === "NO_RUNS" ? "no runs yet" : humanize(r.state.toLowerCase()) || DASH}</Chip>
                        {r.message && <div className="mt-0.5 max-w-[22rem] text-ui-2xs text-muted-foreground">{r.message}</div>}
                        {r.history.length > 1 && (
                          <ul className="mt-1 flex items-center gap-1" aria-label={`Last ${r.history.length} runs`} data-testid="job-history">
                            {r.history.map((h, k) => {
                              const tone = statusTone(h.state);
                              return <li key={`${h.runId}-${k}`} title={`${h.runId} · ${h.state || "unknown"}${h.started ? ` · ${fmtDate(h.started)}` : ""}`}
                                className={cx("h-2 w-2 rounded-full", tone === "success" ? "bg-success" : tone === "danger" ? "bg-destructive" : tone === "info" ? "bg-info" : tone === "warning" ? "bg-warning" : "bg-muted-foreground")} />;
                            })}
                          </ul>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-ui-xs">{r.started ? fmtDate(r.started) : DASH}</td>
                      <td className="num whitespace-nowrap px-3 py-2 text-ui-xs">{fmtDuration(r.durationSec)}</td>
                      <td className="px-3 py-2 text-ui-xs">
                        {r.runUrl ? <a href={r.runUrl} target="_blank" rel="noopener noreferrer" className="num inline-flex items-center gap-1 text-primary hover:underline">{r.runId || "open"} <ExternalLink size={11} aria-hidden /></a>
                          : <span className="num">{r.runId || DASH}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </div>
    </Card>
  );
}

// ── audit ───────────────────────────────────────────────────────────────────────────────────────────────────────
function AuditPanel() {
  const a = useApi<AuditEvent[]>(`/api/audit${qs({ limit: 50 })}`);
  const rows = rowsFrom(a.data, "events", "audit");
  return (
    <Card title={<span className="inline-flex items-center gap-2"><ScrollText size={15} aria-hidden className="text-muted-foreground" /> Audit log</span>}
      subtitle="Every governed write (alert triage, recall investigations and signatures, GDPR requests, admin grants, resets) with actor and reason."
      actions={<ChipFor state={a} />}>
      <div data-testid="audit">
        {a.error && !a.data ? <ErrorState error={a.error} onRetry={a.reload} title="Could not load the audit log" />
          : !a.data ? <Loading label="Loading the audit log…" className="py-3" />
          : !rows.length ? <Empty title="No audit events yet">{firstNote(a)}</Empty>
          : <DataTable rows={rows} columns={["at", "actor", "action", "target", "detail"]} dense max={50} caption="App audit log"
              formatters={{ at: (v) => fmtDate(v), actor: (v) => <span className="num text-ui-xs">{str(v)}</span>, action: (v) => <span className="num text-ui-xs">{str(v)}</span>,
                detail: (v) => <span className="num text-ui-2xs">{typeof v === "string" ? v : fmtCell(v)}</span> }} />}
      </div>
    </Card>
  );
}

// ── reset demo ──────────────────────────────────────────────────────────────────────────────────────────────────
function ResetDemoCard({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<[string, number][] | null>(null);
  const run = async () => {
    setTried(true);
    if (!reason.trim()) return;
    setBusy(true);
    try {
      const env = await api.post<unknown>("/api/admin/reset-demo", { reason: reason.trim() }, { trackSource: false });
      const counts = deletedCounts(env.data);
      setResult(counts);
      toast.push("success", "Demo state reset", counts.length ? `${fmtCount(counts.reduce((n, [, v]) => n + v, 0))} rows removed` : undefined);
      setOpen(false); setReason(""); setTried(false);
      onDone();
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      toast.push("error", status ? `Could not reset (HTTP ${status})` : "Could not reset", messageOf(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={<span className="inline-flex items-center gap-2"><RotateCcw size={15} aria-hidden className="text-warning" /> Reset demo state</span>}
      subtitle="Clears what a demo run wrote (alert triage, recall investigations and signatures, GDPR requests) so the next run starts clean. Admin grants and the audit log are kept; the reset itself is audited.">
      <div className="flex flex-wrap items-center gap-3" data-testid="reset-demo">
        <Button variant="danger" onClick={() => { setOpen(true); setResult(null); }} data-testid="reset-open"><RotateCcw size={14} aria-hidden /> Reset demo state…</Button>
        {result && (
          <div data-testid="reset-result" className="text-ui-sm">
            {result.length ? (
              <ul className="flex flex-wrap gap-1.5">
                {result.map(([k, v]) => <li key={k}><Chip tone="neutral"><span className="num">{fmtCount(v)}</span>&nbsp;{humanize(k)}</Chip></li>)}
              </ul>
            ) : <span className="text-muted-foreground">Reset done; the server reported no deleted rows.</span>}
          </div>
        )}
      </div>
      <Modal open={open} onClose={() => { setOpen(false); setTried(false); }} title="Reset demo state"
        footer={<><Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button><Button variant="danger" onClick={() => { void run(); }} busy={busy} data-testid="reset-confirm"><RotateCcw size={14} aria-hidden /> Reset</Button></>}>
        <p className="text-ui-sm">This deletes the demo's triage decisions, recall investigations with their signatures, and GDPR requests in Lakebase. It cannot be undone.</p>
        <div className="mt-3">
          <Field label="Reason (required)" htmlFor="reset-reason">
            <input id="reset-reason" name="reset-reason" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={tried && !reason.trim()}
              className={cx(inputCls, tried && !reason.trim() && "border-destructive")} />
          </Field>
          {tried && !reason.trim() && <div role="alert" className="mt-2 text-ui-sm text-destructive">A reason is required.</div>}
        </div>
      </Modal>
    </Card>
  );
}

// ── admins ──────────────────────────────────────────────────────────────────────────────────────────────────────
interface DirectoryUser { email: string; name: string }

function directoryUsersOf(data: unknown): DirectoryUser[] {
  return rowsFrom(data, "users").map((u) => ({ email: (str(u.email) || str(u.user_name) || str(u.userName)).toLowerCase(), name: str(u.display_name) || str(u.displayName) }))
    .filter((u) => EMAIL_RE.test(u.email));
}

/** Search-as-you-type over workspace users (GET /api/directory/workspace-users?q=, debounced) plus emails the app
 *  knows; any valid email can be typed when the directory has no match or is unavailable. */
function UserPicker({ value, onChange, known, invalid }: { value: string; onChange: (v: string) => void; known: string[]; invalid: boolean }) {
  const [focus, setFocus] = useState(false);
  const [found, setFound] = useState<DirectoryUser[]>([]);
  const [dirNote, setDirNote] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  const term = value.trim();
  useEffect(() => {
    if (term.length < 2 || EMAIL_RE.test(term)) {
      setFound([]);
      setSearching(false);
      return undefined;
    }
    const ctrl = new AbortController();
    setSearching(true);
    const t = setTimeout(() => {
      api.get<unknown>(`/api/directory/workspace-users${qs({ q: term })}`, ctrl.signal)
        .then((env) => {
          setFound(directoryUsersOf(env.data));
          setDirNote(str(asObject(env.data).reason) || null);
          setSearching(false);
        })
        .catch((e: unknown) => {
          if ((e as { name?: string })?.name === "AbortError") return;
          setFound([]);
          setDirNote("Workspace directory search is unavailable: type the full email.");
          setSearching(false);
        });
    }, DIRECTORY_DEBOUNCE_MS);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [term]);
  const needle = term.toLowerCase();
  const merged: DirectoryUser[] = [...found];
  for (const e of known) if (needle && e.includes(needle) && e !== needle && !merged.some((u) => u.email === e)) merged.push({ email: e, name: "" });
  const options = merged.slice(0, 8);
  return (
    <div className="relative">
      <Search size={14} aria-hidden className="pointer-events-none absolute left-3 top-[1.1rem] -translate-y-1/2 text-muted-foreground" />
      <input id="admin-email" name="admin-email" type="text" inputMode="email" autoComplete="off" value={value} aria-invalid={invalid} aria-autocomplete="list"
        aria-describedby="admin-email-hint" onChange={(e) => onChange(e.target.value)} onFocus={() => setFocus(true)} onBlur={() => setFocus(false)}
        placeholder="Search workspace users, or type any email" className={cx(inputCls, "pl-9", invalid && "border-destructive")} />
      <div id="admin-email-hint" className="mt-1 text-ui-xs text-muted-foreground" data-testid="admin-directory-note">
        {searching ? "Searching the workspace directory…" : dirNote ?? "Matches from the workspace directory appear as you type."}
      </div>
      {focus && options.length > 0 && (
        <ul role="listbox" aria-label="Matching people" data-testid="admin-suggestions" className="absolute z-10 mt-1 max-h-56 w-full overflow-y-auto rounded-lg border border-border bg-popover shadow-xl">
          {options.map((u) => (
            <li key={u.email}>
              <button type="button" role="option" aria-selected={false} onMouseDown={(ev) => { ev.preventDefault(); onChange(u.email); }}
                className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-ui-sm hover:bg-accent">
                <span className="truncate">{u.name || u.email}</span>
                {u.name && <span className="num truncate text-ui-xs text-muted-foreground">{u.email}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function AdminsPanel({ me }: { me: Me }) {
  const toast = useToast();
  const state = useApi<AdminsData>("/api/admins");
  const audit = useApi<AuditEvent[]>(`/api/audit${qs({ limit: 50 })}`);
  const admins = adminsOf(state.data);
  const d = asObject(state.data) as AdminsData;
  const canManage = d.can_manage !== false;
  const known = useMemo(() => knownEmails(admins, rowsFrom(audit.data) as AuditEvent[], str(me.email)), [admins, audit.data, me.email]);
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [revoke, setRevoke] = useState<AdminEntry | null>(null);
  const [revokeReason, setRevokeReason] = useState("");
  const [revokeTried, setRevokeTried] = useState(false);
  const [auditTick, setAuditTick] = useState(0);
  const target = email.trim().toLowerCase();
  const emailOk = EMAIL_RE.test(target);
  const already = admins.some((a) => str(a.email).toLowerCase() === target);

  const review = () => {
    setTried(true);
    if (!emailOk || !reason.trim() || already) return;
    setConfirm(true);
  };

  const grant = async () => {
    setBusy(true);
    try {
      await api.post("/api/admins", { email: target, reason: reason.trim() });
      toast.push("success", "Admin granted", target);
      setEmail(""); setReason(""); setTried(false); setConfirm(false);
      state.reload(); audit.reload(); setAuditTick((n) => n + 1);
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      toast.push("error", status ? `Could not grant admin (HTTP ${status})` : "Could not grant admin", messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  const doRevoke = async () => {
    setRevokeTried(true);
    if (!revoke || !revokeReason.trim()) return;
    setBusy(true);
    const who = str(revoke.email);
    try {
      await api.del(`/api/admins/${encodeURIComponent(who)}${qs({ reason: revokeReason.trim() })}`);
      toast.push("success", "Admin revoked", who);
      setRevoke(null); setRevokeReason(""); setRevokeTried(false);
      state.reload(); audit.reload(); setAuditTick((n) => n + 1);
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      toast.push("error", status ? `Could not revoke (HTTP ${status})` : "Could not revoke", messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_420px]">
        <Card title="App admins" subtitle="Deployment admins come from the app configuration and cannot be removed here. Every grant and revoke needs a reason and is audited."
          actions={<ChipFor state={state} />}>
          {state.error && !state.data ? <ErrorState error={state.error} onRetry={state.reload} title="Could not load the admins" />
            : !state.data ? <Loading label="Loading admins…" className="py-3" />
            : !admins.length ? <Empty title="No admins listed">{str(d.store_note) || firstNote(state)}</Empty>
            : (
              <ul className="divide-y divide-border" data-testid="admins">
                {admins.map((a) => {
                  const who = str(a.email);
                  const src = sourceLabel(a);
                  const can = canManage && isRevocable(a);
                  return (
                    <li key={who} className="flex flex-wrap items-center gap-2 py-2.5" data-testid={`admin-${who}`}>
                      <div className="min-w-0 flex-1">
                        <div className="num truncate text-ui-sm font-medium">{who}{who.toLowerCase() === str(me.email).toLowerCase() && <span className="ml-2 text-ui-2xs text-muted-foreground">(you)</span>}</div>
                        <div className="mt-0.5 text-ui-2xs text-muted-foreground">
                          {[a.reason ? `“${a.reason}”` : "", a.granted_by ? `granted by ${a.granted_by}` : "", a.granted_at ? fmtDate(a.granted_at) : ""].filter(Boolean).join(" · ")}
                        </div>
                      </div>
                      <Chip tone={src === "granted" ? "neutral" : "primary"}>{src}</Chip>
                      {can ? (
                        <Button size="sm" variant="ghost" onClick={() => setRevoke(a)} aria-label={`Revoke ${who}`}><UserMinus size={13} aria-hidden /> Revoke</Button>
                      ) : !isRevocable(a) ? <span className="inline-flex items-center gap-1 text-ui-2xs text-muted-foreground" title="Set by the deployment"><Lock size={11} aria-hidden /> not removable</span> : null}
                    </li>
                  );
                })}
              </ul>
            )}
        </Card>

        <Card title="Grant admin" subtitle={canManage ? "Search the workspace directory or type any email. A reason is required and recorded." : str(d.store_note) || "Delegation is paused while the operational store is unavailable."}>
          {canManage ? (
            <div className="space-y-3" data-testid="grant-form">
              <Field label="Person" htmlFor="admin-email">
                <UserPicker value={email} onChange={setEmail} known={known} invalid={tried && (!emailOk || already)} />
              </Field>
              <Field label="Reason (required)" htmlFor="admin-reason">
                <textarea id="admin-reason" name="admin-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={tried && !reason.trim()}
                  className={cx(inputCls, tried && !reason.trim() && "border-destructive")} />
              </Field>
              {tried && (!emailOk || !reason.trim() || already) && (
                <div role="alert" className="text-ui-sm text-destructive" data-testid="grant-error">
                  {!emailOk ? "Pick a person or enter a valid email address." : already ? `${target} is already an admin.` : "A reason is required."}
                </div>
              )}
              <Button variant="primary" onClick={review} data-testid="grant-review"><UserPlus size={14} aria-hidden /> Review grant</Button>
            </div>
          ) : (
            <div className="flex items-center gap-2 text-ui-sm text-muted-foreground"><Lock size={14} aria-hidden /> Grants are disabled until Lakebase answers again.</div>
          )}
        </Card>
      </div>

      <Modal open={confirm} onClose={() => setConfirm(false)} title="Confirm admin grant"
        footer={<><Button variant="ghost" onClick={() => setConfirm(false)}>Cancel</Button><Button variant="primary" onClick={() => { void grant(); }} busy={busy} data-testid="grant-confirm"><UserPlus size={14} aria-hidden /> Grant admin</Button></>}>
        <p className="text-ui-sm">Grant app-admin rights to <b className="num">{target}</b>?</p>
        <p className="mt-2 text-ui-sm text-muted-foreground">Reason: “{reason.trim()}”. Admins can grant and revoke admins, apply GDPR erasures, advance telemetry, waive the two-person rule in demos and reset demo state. This is recorded in the audit log.</p>
      </Modal>

      <Modal open={!!revoke} onClose={() => { setRevoke(null); setRevokeTried(false); }} title={`Revoke ${revoke ? str(revoke.email) : ""}`}
        footer={<><Button variant="ghost" onClick={() => setRevoke(null)}>Cancel</Button><Button variant="danger" onClick={() => { void doRevoke(); }} busy={busy} data-testid="revoke-confirm"><UserMinus size={14} aria-hidden /> Revoke</Button></>}>
        <Field label="Reason (required)" htmlFor="revoke-reason">
          <input id="revoke-reason" name="revoke-reason" value={revokeReason} onChange={(e) => setRevokeReason(e.target.value)} className={cx(inputCls, revokeTried && !revokeReason.trim() && "border-destructive")} />
        </Field>
        {revokeTried && !revokeReason.trim() && <div role="alert" className="mt-2 text-ui-sm text-destructive">A reason is required.</div>}
      </Modal>
      <JobsPanel />
      <ResetDemoCard onDone={() => { audit.reload(); setAuditTick((n) => n + 1); }} />
      <AuditPanel key={auditTick} />
    </>
  );
}

export default function Admin() {
  const me = useApi<Me>("/api/me");
  const m = asObject(me.data) as Me;
  return (
    <div className="space-y-5" data-testid="admin-page">
      <PlatformHeader title="Admin"
        subtitle="Who administers the app, whether each read tier answers, the latest job runs, a clean reset between demos and the audit trail of every governed write."
        actions={me.data !== undefined ? (m.is_admin ? <Chip tone="success" icon={<ShieldCheck size={12} aria-hidden />}>You are an admin{m.admin_source ? ` · ${m.admin_source}` : ""}</Chip> : <Chip icon={<Lock size={12} aria-hidden />}>Read-only</Chip>) : undefined} />
      {me.error && !me.data ? <ErrorState error={me.error} onRetry={me.reload} title="Could not identify you" />
        : !me.data ? <Loading label="Checking your access…" />
        : m.is_admin ? <AdminsPanel me={m} />
        : (
          <div role="status" data-testid="admin-readonly" className="flex items-start gap-3 rounded-xl border border-border bg-card/70 p-4">
            <Lock size={18} className="mt-0.5 shrink-0 text-muted-foreground" aria-hidden />
            <div>
              <div className="text-ui-md font-bold">Read-only for {str(m.email) || "your account"}</div>
              <p className="mt-0.5 text-ui-sm text-muted-foreground">Only app admins manage admins, see job runs, reset the demo and read the audit log. Ask an existing admin to add you; the grant needs a reason and is audited.</p>
            </div>
          </div>
        )}
      <HealthPanel />
    </div>
  );
}
