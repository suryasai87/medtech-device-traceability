// /governance — Governance (CONTRACT §11 page 10): persona × data-access matrix, Unity Catalog classification tags,
// row filters / column masks and the grant plan, a live policy check (the same query as you vs as the app), the
// lineage graph of a table, the UC + app audit trail, the regulatory controls (HIPAA · GDPR · 21 CFR Part 11 · MDR)
// and the GDPR erasure workflow (admins create and apply requests).
// Reads /api/governance/overview, /lineage, /audit, /policy-check, /gdpr-requests (+ POST create / apply).
import {
  BadgeCheck, Eye, EyeOff, FileClock, Fingerprint, GitBranch, Lock, Play, Plus, RefreshCw, Scale, ScrollText, ShieldCheck,
  Tags, UserRound, Users,
} from "lucide-react";
import { lazy, Suspense, useMemo, useState, type ReactNode } from "react";
import { Button, Card, Chip, DataTable, Empty, ErrorState, Field, Loading, Modal, Segmented, Skeleton, cx, inputCls, type Tone } from "@/components/ui";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, messageOf, qs, useApi } from "@/lib/api";
import { DASH, fmtCount, fmtDate, humanize } from "@/lib/format";
import { asArray, asObject, str } from "@/lib/safe";
import { useTheme } from "@/lib/theme";
import type { Me, Row } from "@/lib/types";
import { lineageGraph } from "./lineage";
import { ChipFor, PlatformHeader, SECTION_SCROLL, firstNote, namesFrom, numOf, rowsFrom, safeHref, selectCls, shortName, statusTone } from "./shared";

const LineageCanvas = lazy(() => import("./LineageCanvas"));

// ── persona × access matrix ─────────────────────────────────────────────────────────────────────────────────────
export interface AccessCell { level: string; note: string }
export interface Persona { id: string; name: string; description: string; principal: string; access: Record<string, AccessCell> }

function cellOf(v: unknown): AccessCell {
  if (typeof v === "string" || typeof v === "boolean" || typeof v === "number") return { level: String(v), note: "" };
  const o = asObject(v);
  return { level: str(o.level) || str(o.access) || str(o.value) || str(o.mode), note: str(o.note) || str(o.detail) || str(o.how) || str(o.description) };
}

/** governance.json personas: a list (or {personas, areas}); each persona's `access` is a map or a list of {area, level, note}. */
export function personasOf(v: unknown): { personas: Persona[]; areas: string[] } {
  const o = asObject(v);
  const list = Array.isArray(v) ? v : asArray(o.personas ?? o.rows ?? o.items);
  const declared = namesFrom(o.areas ?? o.columns ?? o.datasets);
  const areas: string[] = [...declared];
  const personas = list.map((p, i): Persona | null => {
    const po = asObject(p);
    const name = str(po.name) || str(po.persona) || str(po.title) || str(po.label);
    if (!name) return null;
    const access: Record<string, AccessCell> = {};
    const raw = po.access ?? po.matrix ?? po.data_access;
    if (Array.isArray(raw)) {
      for (const a of raw) {
        const ao = asObject(a);
        const area = str(ao.area) || str(ao.dataset) || str(ao.data) || str(ao.resource) || str(ao.name);
        if (area) access[area] = cellOf(ao);
      }
    } else {
      for (const [k, val] of Object.entries(asObject(raw))) access[k] = cellOf(val);
    }
    Object.keys(access).forEach((k) => { if (!areas.includes(k)) areas.push(k); });
    const principal = str(po.principal) || str(po.group) || (Array.isArray(po.groups) ? asArray(po.groups).map((g) => str(g)).filter(Boolean).join(", ") : str(po.groups));
    return { id: str(po.id) || `persona-${i + 1}`, name, description: str(po.description) || str(po.summary) || str(po.role), principal, access };
  }).filter((p): p is Persona => !!p);
  return { personas, areas };
}

export function accessTone(level: string): Tone {
  const l = level.toLowerCase();
  if (!l || /^(none|no|false|deny|denied|blocked|-|—)$/.test(l)) return "neutral";
  if (/(mask|token|redact|pseudonym|hash)/.test(l)) return "teal";
  if (/(filter|region|row|scoped|own|limited|partial|aggregate|summary|read[- ]only)/.test(l)) return "warning";
  if (/(full|read|yes|true|all|write|admin|allow|clear)/.test(l)) return "success";
  return "info";
}

function AccessMatrix({ v }: { v: unknown }) {
  const { personas, areas } = useMemo(() => personasOf(v), [v]);
  if (!personas.length) return <Empty title="No personas defined">The persona matrix comes from the app's governance content.</Empty>;
  return (
    <div className="scroll-y overflow-x-auto rounded-lg border border-border" data-testid="access-matrix">
      <table className="w-full border-collapse text-left text-ui-sm">
        <caption className="sr-only">Persona by data-access matrix</caption>
        <thead className="bg-muted">
          <tr>
            <th scope="col" className="px-3 py-2 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Persona</th>
            {areas.map((a) => <th key={a} scope="col" className="whitespace-nowrap px-3 py-2 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{humanize(a)}</th>)}
          </tr>
        </thead>
        <tbody>
          {personas.map((p) => (
            <tr key={p.id} className="border-t border-border align-top" data-testid={`persona-${p.id}`}>
              <th scope="row" className="min-w-[13rem] px-3 py-2 font-normal">
                <div className="font-bold">{p.name}</div>
                {p.description && <div className="text-ui-xs text-muted-foreground">{p.description}</div>}
                {p.principal && <div className="num mt-0.5 text-ui-2xs text-muted-foreground">{p.principal}</div>}
              </th>
              {areas.map((a) => {
                const c = p.access[a];
                return (
                  <td key={a} className="px-3 py-2">
                    {c && c.level ? <Chip tone={accessTone(c.level)} title={c.note || undefined}>{humanize(c.level.toLowerCase())}</Chip> : <span className="text-muted-foreground">{DASH}</span>}
                    {c?.note && <div className="mt-1 max-w-[16rem] text-ui-2xs text-muted-foreground">{c.note}</div>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── classification · policies · grants ──────────────────────────────────────────────────────────────────────────
function tagTone(v: string): Tone {
  const s = v.toLowerCase();
  if (/(phi|patient|health)/.test(s)) return "danger";
  if (/(pii|personal|contact|gdpr)/.test(s)) return "warning";
  if (/(confidential|restricted|sensitive)/.test(s)) return "lava";
  if (/(public|internal|reference)/.test(s)) return "neutral";
  return "teal";
}

function ClassificationPanel({ rows }: { rows: Row[] }) {
  const [tag, setTag] = useState("all");
  const values = [...new Set(rows.map((r) => `${str(r.tag_key)}=${str(r.tag_value)}`))].sort();
  const shown = tag === "all" ? rows : rows.filter((r) => `${str(r.tag_key)}=${str(r.tag_value)}` === tag);
  if (!rows.length) return <Empty title="No classification tags recorded yet">The governance_apply task writes the tag inventory.</Empty>;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="class-tag" className="text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Tag</label>
        <select id="class-tag" name="class-tag" value={tag} onChange={(e) => setTag(e.target.value)} className={selectCls}>
          <option value="all">All tags ({rows.length})</option>
          {values.map((v) => <option key={v} value={v}>{v} ({rows.filter((r) => `${str(r.tag_key)}=${str(r.tag_value)}` === v).length})</option>)}
        </select>
      </div>
      <DataTable rows={shown} dense max={80} caption="Column classification tags"
        columns={["full_name", "column_name", "tag_key", "tag_value"]}
        formatters={{
          full_name: (v) => <span className="num text-ui-xs" title={str(v)}>{shortName(v)}</span>,
          column_name: (v) => <span className="num text-ui-xs">{str(v) || <span className="text-muted-foreground">(table)</span>}</span>,
          tag_key: (v) => <span className="num text-ui-xs">{str(v)}</span>,
          tag_value: (v) => <Chip tone={tagTone(str(v))}>{str(v) || DASH}</Chip>,
        }} />
    </div>
  );
}

function PoliciesPanel({ rows }: { rows: Row[] }) {
  if (!rows.length) return <Empty title="No policies recorded yet">Row filters and column masks are listed after governance_apply runs.</Empty>;
  return (
    <DataTable rows={rows} dense max={80} caption="Row filters and column masks"
      columns={["policy_type", "full_name", "column_name", "function_name", "description"]}
      formatters={{
        policy_type: (v) => <Chip tone={str(v).toUpperCase() === "ROW_FILTER" ? "warning" : "teal"} icon={str(v).toUpperCase() === "ROW_FILTER" ? <Users size={11} aria-hidden /> : <EyeOff size={11} aria-hidden />}>{humanize(str(v).toLowerCase())}</Chip>,
        full_name: (v) => <span className="num text-ui-xs" title={str(v)}>{shortName(v)}</span>,
        column_name: (v) => <span className="num text-ui-xs">{str(v) || DASH}</span>,
        function_name: (v) => <span className="num text-ui-xs">{shortName(v)}</span>,
        description: (v) => <span className="text-ui-xs text-muted-foreground">{str(v)}</span>,
      }} />
  );
}

function GrantPlanPanel({ rows }: { rows: Row[] }) {
  if (!rows.length) return <Empty title="No grant plan recorded yet" />;
  return (
    <DataTable rows={rows} dense max={80} caption="Grant plan"
      columns={["principal", "securable", "privilege", "status", "detail", "applied_at"]}
      formatters={{
        principal: (v) => <span className="num text-ui-xs">{str(v)}</span>,
        securable: (v) => <span className="num text-ui-xs" title={str(v)}>{str(v)}</span>,
        privilege: (v) => <span className="num text-ui-xs">{str(v)}</span>,
        status: (v) => <Chip tone={statusTone(v)}>{humanize(str(v).toLowerCase()) || DASH}</Chip>,
        detail: (v) => <span className="text-ui-xs text-muted-foreground">{str(v)}</span>,
        applied_at: (v) => fmtDate(v),
      }} />
  );
}

// ── live policy check ───────────────────────────────────────────────────────────────────────────────────────────
export interface PolicySide { key: "user" | "app"; label: string; principal: string; available: boolean; reason: string; regions: [string, number][]; total: number | null; sample: Row[] }

function regionCounts(v: unknown): [string, number][] {
  if (Array.isArray(v)) {
    return v.map((r): [string, number] => {
      const o = asObject(r);
      return [str(o.region) || str(o.label) || str(o.key) || str(o.name), numOf(o, "rows", "count", "n", "row_count", "complaints")];
    }).filter(([k]) => k);
  }
  return Object.entries(asObject(v)).filter(([, n]) => Number.isFinite(Number(n))).map(([k, n]) => [k, Number(n)]);
}

function sideOf(raw: unknown, key: "user" | "app"): PolicySide | null {
  if (raw === undefined || raw === null) return null;
  const o = asObject(raw);
  const regions = regionCounts(o.rows_by_region ?? o.by_region ?? o.regions ?? o.region_counts);
  const sample = rowsFrom(o.contact_sample ?? o.masked_sample ?? o.sample ?? o.contacts);
  const reason = str(o.reason) || str(o.error) || str(o.detail) || str(o.note);
  const explicitOff = o.ok === false || o.available === false || (!!str(o.error) && !regions.length);
  const total = typeof o.total_rows === "number" ? o.total_rows : typeof o.total === "number" ? o.total : regions.length ? regions.reduce((n, [, c]) => n + c, 0) : null;
  return {
    key, label: key === "user" ? "You (on behalf of)" : "The app (service principal)",
    principal: str(o.principal) || str(o.identity) || str(o.as) || str(o.email) || str(o.user),
    available: !explicitOff && (regions.length > 0 || sample.length > 0 || o.ok === true || o.available === true),
    reason, regions, total, sample,
  };
}

export function policySides(data: unknown): { query: string; user: PolicySide | null; app: PolicySide | null } {
  const d = asObject(data);
  return {
    query: str(d.query) || str(d.sql) || str(d.statement),
    user: sideOf(d.user ?? d.you ?? d.obo ?? d.signed_in, "user"),
    app: sideOf(d.app ?? d.sp ?? d.service_principal ?? d.app_sp, "app"),
  };
}

export const isMasked = (v: unknown) => typeof v === "string" && /(\*{2,}|•{2,}|\bmasked\b|\bredacted\b|^x{3,}|#{3,})/i.test(v);

function SideCard({ s, other }: { s: PolicySide | null; other: PolicySide | null }) {
  const label = s?.label ?? "";
  if (!s || !s.available) {
    return (
      <div className="rounded-lg border border-dashed border-border p-3" data-testid={`policy-side-${s?.key ?? "missing"}`} data-available="false">
        <div className="flex items-center gap-2 text-ui-sm font-bold">{s?.key === "app" ? <ShieldCheck size={14} aria-hidden /> : <UserRound size={14} aria-hidden />} {label || "Not run"}</div>
        <p className="mt-1 text-ui-sm text-muted-foreground">{s?.reason || "This side of the check did not run."}</p>
      </div>
    );
  }
  const otherRegions = new Map(other?.available ? other.regions : []);
  const cols = s.sample.length ? Object.keys(s.sample[0]) : [];
  return (
    <div className="rounded-lg border border-border bg-background/40 p-3" data-testid={`policy-side-${s.key}`} data-available="true">
      <div className="flex flex-wrap items-center gap-2">
        {s.key === "app" ? <ShieldCheck size={14} aria-hidden className="text-teal" /> : <UserRound size={14} aria-hidden className="text-primary" />}
        <span className="text-ui-sm font-bold">{s.label}</span>
        {s.principal && <span className="num truncate text-ui-xs text-muted-foreground">{s.principal}</span>}
        {s.total !== null && <span className="num ml-auto text-ui-xs">{fmtCount(s.total)} rows</span>}
      </div>
      {s.regions.length > 0 && (
        <ul className="mt-2 grid grid-cols-2 gap-1 sm:grid-cols-3" aria-label={`Rows per region for ${s.label}`}>
          {s.regions.map(([r, n]) => {
            const diff = other?.available && (otherRegions.get(r) ?? 0) !== n;
            return (
              <li key={r} className={cx("flex items-center justify-between rounded-md border px-2 py-1 text-ui-xs", diff ? "border-warning/50 bg-warning/10" : "border-border")}
                data-testid={`policy-${s.key}-region-${r}`} title={diff ? "Differs from the other identity" : undefined}>
                <span className="font-semibold">{r}</span><span className="num">{fmtCount(n)}</span>
              </li>
            );
          })}
        </ul>
      )}
      {s.sample.length > 0 && (
        <div className="mt-2.5">
          <div className="mb-1 text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">Contact sample</div>
          <DataTable rows={s.sample} dense max={8} caption={`Contact sample as ${s.label}`} columns={cols}
            formatters={Object.fromEntries(cols.map((c) => [c, (v: unknown) => isMasked(v)
              ? <span className="num inline-flex items-center gap-1 text-ui-xs text-teal" data-masked="1"><EyeOff size={11} aria-hidden />{str(v)}</span>
              : <span className="num text-ui-xs">{str(v) || DASH}</span>]))} />
        </div>
      )}
    </div>
  );
}

function PolicyCheck() {
  const s = useApi<unknown>("/api/governance/policy-check");
  const { query, user, app } = policySides(s.data);
  const both = !!user?.available && !!app?.available;
  const hidden = both ? app!.regions.filter(([r, n]) => (new Map(user!.regions).get(r) ?? 0) < n).map(([r]) => r) : [];
  const maskedUser = user?.available ? user.sample.some((r) => Object.values(r).some(isMasked)) : false;
  return (
    <Card id="gov-policy-check" className={SECTION_SCROLL} title={<span className="inline-flex items-center gap-2"><Eye size={15} aria-hidden className="text-primary" /> Live policy check · you vs the app</span>}
      subtitle="The same query runs twice: with your own token (on behalf of you) and as the app's service principal. Row filters and column masks decide what each identity sees."
      actions={<><ChipFor state={s} /><Button size="sm" variant="ghost" onClick={s.reload} aria-label="Run the policy check again"><RefreshCw size={12} aria-hidden /> Re-run</Button></>}>
      <div data-testid="policy-check">
        {s.error && !s.data ? <ErrorState error={s.error} onRetry={s.reload} title="Could not run the policy check" />
          : s.loading && !s.data ? <div className="grid gap-3 md:grid-cols-2"><Skeleton className="h-40" /><Skeleton className="h-40" /></div>
          : !user && !app ? <Empty title="The policy check returned nothing">{firstNote(s) ?? "Neither identity could run the query."}</Empty>
          : (
            <div className="space-y-2.5">
              {query && <pre className="num overflow-x-auto rounded-md bg-muted px-3 py-2 text-ui-2xs text-muted-foreground" data-testid="policy-query">{query}</pre>}
              <div role="status" data-testid="policy-verdict" data-mode={both ? "both" : "one-sided"}
                className={cx("rounded-lg border px-3 py-2 text-ui-sm", both ? "border-border bg-card/60" : "border-warning/40 bg-warning/10")}>
                {both
                  ? (hidden.length || maskedUser
                    ? <>Policies change what you see: {hidden.length ? <>rows in <b>{hidden.join(", ")}</b> are filtered for you</> : null}{hidden.length && maskedUser ? "; " : ""}{maskedUser ? "contact details are masked for you" : ""}.</>
                    : <>You and the app see the same rows and values for this query.</>)
                  : <>Only one side ran, so this is a one-sided check: {(user && !user.available ? user.reason : app && !app.available ? app.reason : "") || "the other identity is unavailable"}.</>}
              </div>
              <div className="grid gap-3 lg:grid-cols-2">
                <SideCard s={user ?? { key: "user", label: "You (on behalf of)", principal: "", available: false, reason: "Your token was not forwarded to the app.", regions: [], total: null, sample: [] }} other={app} />
                <SideCard s={app ?? { key: "app", label: "The app (service principal)", principal: "", available: false, reason: "The app identity did not run the query.", regions: [], total: null, sample: [] }} other={user} />
              </div>
            </div>
          )}
      </div>
    </Card>
  );
}

// ── lineage ─────────────────────────────────────────────────────────────────────────────────────────────────────
function Lineage({ candidates }: { candidates: string[] }) {
  const [table, setTable] = useState<string | null>(null);
  const s = useApi<unknown>(`/api/governance/lineage${qs({ table })}`);
  const g = useMemo(() => lineageGraph(s.data, table ?? undefined), [s.data, table]);
  const dark = useTheme().theme === "dark";
  const options = [...new Set([g.table, ...g.options, ...candidates].filter(Boolean))].sort((a, b) => shortName(a).localeCompare(shortName(b)));
  const up = g.nodes.filter((n) => n.depth < 0);
  const down = g.nodes.filter((n) => n.depth > 0);
  return (
    <Card id="gov-lineage" className={SECTION_SCROLL} title={<span className="inline-flex items-center gap-2"><GitBranch size={15} aria-hidden className="text-primary" /> Lineage</span>}
      subtitle="Upstream sources and downstream consumers of a table, from Unity Catalog lineage (read as the app) or the declared pipeline graph when lineage is not available."
      actions={
        <>
          {g.source && <Chip tone={/declared|fallback/i.test(g.source) ? "warning" : "teal"}>{/declared|fallback/i.test(g.source) ? "declared graph" : "Unity Catalog lineage"}</Chip>}
          <ChipFor state={s} />
        </>
      }>
      <div className="space-y-2.5" data-testid="lineage">
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="lineage-table" className="text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Table</label>
          <select id="lineage-table" name="lineage-table" value={g.table} onChange={(e) => setTable(e.target.value)} className={selectCls} disabled={!options.length}>
            {!options.length && <option value="">{DASH}</option>}
            {options.map((o) => <option key={o} value={o}>{shortName(o)}</option>)}
          </select>
          {g.note && <span className="text-ui-xs text-muted-foreground">{g.note}</span>}
        </div>
        {s.error && !s.data ? <ErrorState error={s.error} onRetry={s.reload} title="Could not load lineage" />
          : s.loading && !s.data ? <Skeleton className="h-[380px]" />
          : g.nodes.length <= 1 ? <Empty title="No lineage recorded for this table">{firstNote(s) ?? "Pick another table, or run the pipeline so Unity Catalog records lineage."}</Empty>
          : (
            <>
              <Suspense fallback={<Skeleton className="h-[380px]" />}>
                <LineageCanvas graph={g} dark={dark} />
              </Suspense>
              <div className="grid gap-2 text-ui-xs md:grid-cols-2" data-testid="lineage-lists">
                <div><span className="font-semibold">Upstream ({up.length}):</span> <span className="num text-muted-foreground">{up.map((n) => n.label).join(", ") || DASH}</span></div>
                <div><span className="font-semibold">Downstream ({down.length}):</span> <span className="num text-muted-foreground">{down.map((n) => n.label).join(", ") || DASH}</span></div>
              </div>
            </>
          )}
      </div>
    </Card>
  );
}

// ── audit ───────────────────────────────────────────────────────────────────────────────────────────────────────
function Audit() {
  const s = useApi<unknown>("/api/governance/audit");
  const [tab, setTab] = useState<"uc" | "app">("uc");
  const d = asObject(s.data);
  const uc = rowsFrom(d.uc);
  const app = rowsFrom(d.app);
  return (
    <Card id="gov-audit" className={SECTION_SCROLL} title={<span className="inline-flex items-center gap-2"><ScrollText size={15} aria-hidden className="text-primary" /> Audit trail</span>}
      subtitle="Unity Catalog audit events on this solution's schemas (system.access.audit, last 14 days) next to the app's own audit log of every governed write."
      actions={<><Segmented<"uc" | "app"> label="Audit source" value={tab} onChange={setTab} options={[{ value: "uc", label: `Unity Catalog · ${uc.length}` }, { value: "app", label: `App · ${app.length}` }]} /><ChipFor state={s} /></>}>
      <div data-testid="audit" data-tab={tab}>
        {s.error && !s.data ? <ErrorState error={s.error} onRetry={s.reload} title="Could not load the audit trail" />
          : s.loading && !s.data ? <Loading label="Loading the audit trail…" className="py-3" />
          : tab === "uc"
            ? (!uc.length ? <Empty title="No Unity Catalog audit events captured">{firstNote(s) ?? "The audit_snapshot task copies recent events from system tables."}</Empty>
              : <DataTable rows={uc} dense max={100} caption="Unity Catalog audit events"
                  columns={["event_time", "user_identity", "service_name", "action_name", "securable", "status_code", "source_ip"]}
                  formatters={{ event_time: (v) => fmtDate(v), user_identity: (v) => <span className="num text-ui-xs">{str(v)}</span>, securable: (v) => <span className="num text-ui-xs" title={str(v)}>{shortName(v)}</span>,
                    action_name: (v) => <span className="num text-ui-xs">{str(v)}</span>, status_code: (v) => <Chip tone={/^2/.test(str(v)) ? "success" : str(v) ? "warning" : "neutral"}>{str(v) || DASH}</Chip> }} />)
            : (!app.length ? <Empty title="No app writes audited yet" />
              : <DataTable rows={app} dense max={100} caption="App audit log"
                  columns={["at", "actor", "action", "target", "detail"]}
                  formatters={{ at: (v) => fmtDate(v), actor: (v) => <span className="num text-ui-xs">{str(v)}</span>, action: (v) => <span className="num text-ui-xs">{str(v)}</span>,
                    target: (v) => <span className="num text-ui-xs">{str(v)}</span>, detail: (v) => <span className="num text-ui-2xs text-muted-foreground">{typeof v === "string" ? v : v == null ? "" : JSON.stringify(v)}</span> }} />)}
      </div>
    </Card>
  );
}

// ── regulatory controls ─────────────────────────────────────────────────────────────────────────────────────────
export interface Control { id: string; framework: string; title: string; description: string; how: string; evidence: string }

export function controlsOf(v: unknown): Control[] {
  return rowsFrom(v, "controls").map((c, i) => ({
    id: str(c.id) || `control-${i + 1}`,
    framework: str(c.framework) || str(c.regulation) || str(c.standard) || str(c.area) || "Other",
    title: str(c.title) || str(c.control) || str(c.name) || str(c.requirement),
    description: str(c.description) || str(c.summary) || str(c.requirement_text),
    how: str(c.implementation) || str(c.how) || str(c.mechanism) || str(c.databricks),
    evidence: str(c.evidence) || str(c.where) || str(c.page),
  })).filter((c) => c.title);
}

function Controls({ v }: { v: unknown }) {
  const controls = controlsOf(v);
  const groups = [...new Set(controls.map((c) => c.framework))];
  return (
    <div data-testid="controls">
      {!controls.length ? <Empty title="No controls listed">The controls come from the app's governance content.</Empty> : (
        <div className="grid gap-3 lg:grid-cols-2">
          {groups.map((g) => (
            <div key={g} className="rounded-lg border border-border bg-background/40 p-3" data-testid={`controls-${g}`}>
              <div className="mb-2 flex items-center gap-2"><Scale size={14} aria-hidden className="text-teal" /><span className="text-ui-sm font-bold">{g}</span><span className="text-ui-xs text-muted-foreground">{controls.filter((c) => c.framework === g).length} controls</span></div>
              <ul className="space-y-2">
                {controls.filter((c) => c.framework === g).map((c) => (
                  <li key={c.id} className="rounded-md border border-border/70 px-2.5 py-2">
                    <div className="flex items-start gap-1.5 text-ui-sm font-semibold"><BadgeCheck size={13} aria-hidden className="mt-0.5 shrink-0 text-success" />{c.title}</div>
                    {c.description && <p className="mt-0.5 text-ui-xs text-muted-foreground">{c.description}</p>}
                    {c.how && <p className="mt-1 text-ui-xs"><span className="font-semibold">How: </span>{c.how}</p>}
                    {c.evidence && <p className="mt-0.5 text-ui-xs"><span className="font-semibold">Evidence: </span><span className="text-muted-foreground">{c.evidence}</span></p>}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      <p className="mt-2.5 text-ui-xs text-muted-foreground">These are the controls the demo shows on synthetic data. Showing a control is not a claim of compliance.</p>
    </div>
  );
}

// ── GDPR erasure workflow ───────────────────────────────────────────────────────────────────────────────────────
const APPLICABLE = new Set(["REQUESTED"]);

export function gdprRequestsOf(v: unknown): Row[] {
  return rowsFrom(v, "requests").sort((a, b) => str(b.requested_at).localeCompare(str(a.requested_at)));
}

function GdprRequests({ me }: { me: Me }) {
  const toast = useToast();
  const s = useApi<unknown>("/api/governance/gdpr-requests");
  const log = useApi<unknown>(`/api/ds/gdpr_log${qs({ limit: 50 })}`);
  const rows = gdprRequestsOf(s.data);
  const logRows = rowsFrom(log.data);
  const demo = str(asObject(s.data).demo_subject_id) || str(asObject(s.data).demo_subject);
  const admin = me.is_admin === true;
  const [subject, setSubject] = useState("");
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [apply, setApply] = useState<Row | null>(null);

  const create = async () => {
    setTried(true);
    const sid = subject.trim() || demo;
    if (!sid || !reason.trim()) return;
    setBusy(true);
    try {
      await api.post("/api/governance/gdpr-requests", { subject_type: "CONTACT", subject_id: sid, request_type: "ERASURE", reason: reason.trim() });
      toast.push("success", "Erasure request recorded", sid);
      setSubject(""); setReason(""); setTried(false);
      s.reload();
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      toast.push("error", status ? `Could not record the request (HTTP ${status})` : "Could not record the request", messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  const doApply = async () => {
    if (!apply) return;
    const id = str(apply.request_id);
    setBusy(true);
    try {
      const env = await api.post<unknown>(`/api/governance/gdpr-requests/${encodeURIComponent(id)}/apply`, {});
      const d = asObject(env.data);
      const run = str(asObject(d.run).run_id) || str(asObject(d.request).job_run_id) || str(d.job_run_id) || str(d.run_id);
      toast.push("success", "Erasure job started", run ? `run ${run}` : id);
      setApply(null);
      s.reload(); log.reload();
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      toast.push("error", status ? `Could not apply the request (HTTP ${status})` : "Could not apply the request", messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card id="gov-gdpr" className={SECTION_SCROLL} title={<span className="inline-flex items-center gap-2"><Fingerprint size={15} aria-hidden className="text-primary" /> GDPR erasure requests</span>}
      subtitle="A data subject's right to erasure: an admin records the request, then applies it. The erasure job deletes the contact from bronze, silver and the PII vault, reruns the pipeline and records the Delta versions as evidence."
      actions={<><ChipFor state={s} /><Button size="sm" variant="ghost" onClick={() => { s.reload(); log.reload(); }} aria-label="Refresh the GDPR requests"><RefreshCw size={12} aria-hidden /> Refresh</Button></>}>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]" data-testid="gdpr">
        <div className="min-w-0 space-y-3">
          {s.error && !s.data ? <ErrorState error={s.error} onRetry={s.reload} title="Could not load the GDPR requests" />
            : s.loading && !s.data ? <Loading label="Loading requests…" className="py-3" />
            : !rows.length ? <Empty title="No erasure requests yet">{firstNote(s) ?? (admin ? "Record one with the form." : "An app admin records and applies requests.")}</Empty>
            : (
              <DataTable rows={rows} dense max={50} caption="GDPR erasure requests" rowKey={(r, i) => str(r.request_id) || String(i)}
                columns={["status", "subject_id", "reason", "requested_by", "requested_at", "applied_at", "job_run_id", ...(admin ? ["actions"] : [])]}
                labels={{ job_run_id: "Job run", actions: "" }}
                formatters={{
                  status: (v) => <Chip tone={statusTone(v)}>{str(v) || DASH}</Chip>,
                  subject_id: (v) => <span className="num text-ui-xs">{str(v)}</span>,
                  reason: (v) => <span className="text-ui-xs">{str(v)}</span>,
                  requested_by: (v) => <span className="num text-ui-xs">{str(v)}</span>,
                  requested_at: (v) => fmtDate(v),
                  applied_at: (v) => (v ? fmtDate(v) : DASH),
                  job_run_id: (v, r) => {
                    const run = asObject(r.run);
                    const href = safeHref(run.url ?? run.run_page_url);
                    const state = str(run.result_state) || str(run.state) || str(run.life_cycle_state);
                    const id = str(v) || str(run.run_id);
                    if (!id) return <span className="text-muted-foreground">{DASH}</span>;
                    return (
                      <span className="inline-flex flex-wrap items-center gap-1">
                        {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="num text-ui-xs text-primary hover:underline">{id}</a> : <span className="num text-ui-xs">{id}</span>}
                        {state && <Chip tone={statusTone(state)}>{humanize(state.toLowerCase())}</Chip>}
                      </span>
                    );
                  },
                  actions: (_v, r) => APPLICABLE.has(str(r.status).toUpperCase())
                    ? <Button size="sm" variant="primary" onClick={() => setApply(r)} data-testid={`gdpr-apply-${str(r.request_id)}`} aria-label={`Apply erasure for ${str(r.subject_id)}`}><Play size={12} aria-hidden /> Apply</Button>
                    : null,
                }} />
            )}
          <div>
            <div className="mb-1.5 flex items-center gap-2"><span className="inline-flex items-center gap-1.5 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground"><FileClock size={13} aria-hidden /> Erasure evidence</span><ChipFor state={log} /></div>
            {log.error && !log.data ? <p className="text-ui-xs text-muted-foreground">The erasure log is unavailable right now.</p>
              : !logRows.length ? <p className="text-ui-xs text-muted-foreground" data-testid="gdpr-log-empty">No erasure has been applied yet.</p>
              : <DataTable rows={logRows} dense max={50} caption="GDPR erasure log" columns={["request_id", "subject_id", "table_name", "rows_deleted", "delta_version", "applied_at"]}
                  formatters={{ request_id: (v) => <span className="num text-ui-2xs">{str(v).slice(0, 8)}</span>, table_name: (v) => <span className="num text-ui-xs">{shortName(v)}</span>, applied_at: (v) => fmtDate(v) }} />}
          </div>
        </div>
        <div>
          {admin ? (
            <div className="space-y-3 rounded-lg border border-border bg-background/40 p-3" data-testid="gdpr-create">
              <div className="text-ui-sm font-bold">Record an erasure request</div>
              <Field label="Contact id (Salesforce)" htmlFor="gdpr-subject" hint={demo ? <>Leave empty to use the demo subject <span className="num">{demo}</span>.</> : undefined}>
                <input id="gdpr-subject" name="gdpr-subject" value={subject} onChange={(e) => setSubject(e.target.value)} placeholder={demo || "e.g. 003DEMOERASE0001"} autoComplete="off"
                  aria-invalid={tried && !subject.trim() && !demo} className={cx(inputCls, "num", tried && !subject.trim() && !demo && "border-destructive")} />
              </Field>
              <Field label="Reason (required)" htmlFor="gdpr-reason">
                <textarea id="gdpr-reason" name="gdpr-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={tried && !reason.trim()}
                  className={cx(inputCls, tried && !reason.trim() && "border-destructive")} />
              </Field>
              {tried && ((!subject.trim() && !demo) || !reason.trim()) && (
                <div role="alert" className="text-ui-sm text-destructive" data-testid="gdpr-error">{!subject.trim() && !demo ? "Enter the contact id." : "A reason is required."}</div>
              )}
              <Button variant="primary" onClick={() => { void create(); }} busy={busy && !apply} data-testid="gdpr-create-submit"><Plus size={14} aria-hidden /> Record request</Button>
            </div>
          ) : (
            <div role="status" className="flex items-start gap-2 rounded-lg border border-border p-3 text-ui-sm text-muted-foreground" data-testid="gdpr-readonly">
              <Lock size={14} aria-hidden className="mt-0.5 shrink-0" /> Only app admins record and apply erasure requests. Everyone can see the requests and the evidence.
            </div>
          )}
        </div>
      </div>
      <Modal open={!!apply} onClose={() => setApply(null)} title="Apply GDPR erasure"
        footer={<><Button variant="ghost" onClick={() => setApply(null)}>Cancel</Button><Button variant="danger" busy={busy} onClick={() => { void doApply(); }} data-testid="gdpr-apply-confirm"><Play size={14} aria-hidden /> Start erasure job</Button></>}>
        <p className="text-ui-sm">Erase contact <b className="num">{str(apply?.subject_id)}</b>?</p>
        <p className="mt-2 text-ui-sm text-muted-foreground">This starts the gdpr-erasure job: it deletes the subject's rows from the Salesforce contact landing table, silver contacts and the PII vault, reruns the pipeline so downstream tables follow, and records every deleted row count and Delta version. It cannot be undone.</p>
      </Modal>
    </Card>
  );
}

// ── page ────────────────────────────────────────────────────────────────────────────────────────────────────────
const SECTIONS: [string, string][] = [
  ["gov-access", "Access"], ["gov-policies", "Policies"], ["gov-policy-check", "Policy check"], ["gov-lineage", "Lineage"],
  ["gov-audit", "Audit"], ["gov-controls", "Controls"], ["gov-gdpr", "GDPR"],
];

function jump(id: string) {
  const el = document.getElementById(id);
  if (el && typeof el.scrollIntoView === "function") el.scrollIntoView({ behavior: "smooth", block: "start" });
}

export default function Governance() {
  const me = useApi<Me>("/api/me");
  const ov = useApi<unknown>("/api/governance/overview");
  const d = asObject(ov.data);
  const classification = rowsFrom(d.classification);
  const policies = rowsFrom(d.policies);
  const grants = rowsFrom(d.grant_plan);
  const candidates = useMemo(() => [...new Set([...classification, ...policies].map((r) => str(r.full_name)).filter(Boolean))], [classification, policies]);
  const [policyTab, setPolicyTab] = useState<"classification" | "policies" | "grants">("classification");
  const ovBody = (body: ReactNode) => (ov.error && !ov.data ? <ErrorState error={ov.error} onRetry={ov.reload} title="Could not load the governance overview" />
    : ov.data === undefined ? <Loading label="Loading governance…" className="py-3" /> : body);

  return (
    <div className="space-y-5" data-testid="governance-page">
      <PlatformHeader title="Governance"
        subtitle="Who can see what, enforced by Unity Catalog: classification, row filters and masks, live proof of the policies, lineage, audit and the GDPR erasure workflow."
        actions={<ChipFor state={ov} />} />
      <nav aria-label="Governance sections" className="flex flex-wrap gap-1.5">
        {SECTIONS.map(([id, label]) => (
          <button key={id} type="button" onClick={() => jump(id)} className="rounded-full border border-border px-3 py-1 text-ui-xs font-semibold text-muted-foreground hover:bg-accent hover:text-foreground">{label}</button>
        ))}
      </nav>

      <Card id="gov-access" className={SECTION_SCROLL} title={<span className="inline-flex items-center gap-2"><Users size={15} aria-hidden className="text-primary" /> Personas × data access</span>}
        subtitle="What each role sees of the governed data products, and the mechanism that enforces it." actions={<ChipFor state={ov} />}>
        {ovBody(<AccessMatrix v={d.personas} />)}
      </Card>

      <Card id="gov-policies" className={SECTION_SCROLL} title={<span className="inline-flex items-center gap-2"><Tags size={15} aria-hidden className="text-primary" /> Classification, policies and grants</span>}
        subtitle="Column tags drive the masks; row filters scope complaints by region; the grant plan records what governance_apply granted (or skipped when a group does not exist)."
        actions={<><Segmented<"classification" | "policies" | "grants"> label="Governance table" value={policyTab} onChange={setPolicyTab}
          options={[{ value: "classification", label: `Tags · ${classification.length}` }, { value: "policies", label: `Policies · ${policies.length}` }, { value: "grants", label: `Grants · ${grants.length}` }]} /><ChipFor state={ov} /></>}>
        <div data-testid="gov-policy-tables" data-tab={policyTab}>
          {ovBody(policyTab === "classification" ? <ClassificationPanel rows={classification} /> : policyTab === "policies" ? <PoliciesPanel rows={policies} /> : <GrantPlanPanel rows={grants} />)}
        </div>
      </Card>

      <PolicyCheck />
      <Lineage candidates={candidates} />
      <Audit />

      <Card id="gov-controls" className={SECTION_SCROLL} title={<span className="inline-flex items-center gap-2"><ShieldCheck size={15} aria-hidden className="text-primary" /> Regulatory controls</span>}
        subtitle="HIPAA, GDPR, 21 CFR Part 11, medical-device reporting and the quality-system rules this design addresses, with how and where each is shown." actions={<ChipFor state={ov} />}>
        {ovBody(<Controls v={d.controls} />)}
      </Card>

      {me.data !== undefined || me.error ? <GdprRequests me={(asObject(me.data) as Me)} /> : <Loading label="Checking your access…" />}
    </div>
  );
}
