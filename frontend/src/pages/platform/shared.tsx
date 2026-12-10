// Shared pieces of the FRONTEND-PLATFORM pages (How It Works, Pipeline & DQ, Governance, Data Model, Admin):
// the page header with the Synthetic-data badge, a per-section source chip, tolerant row accessors and status tones.
import type { ReactNode } from "react";
import { SyntheticBadge } from "@/components/shell/Navbar";
import { SourceChip } from "@/components/shell/SourcePill";
import { PageHeader, inputCls, type Tone } from "@/components/ui";
import type { ApiState } from "@/lib/api";
import { asArray, asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";

/** Page header: eyebrow, title, one-line purpose, the "Synthetic data" badge and any page actions. */
export function PlatformHeader({ title, subtitle, eyebrow = "Data Platform", actions }: {
  title: ReactNode; subtitle: ReactNode; eyebrow?: ReactNode; actions?: ReactNode;
}) {
  return <PageHeader eyebrow={eyebrow} title={title} subtitle={subtitle} actions={<><SyntheticBadge />{actions}</>} />;
}

/** Source chip for one read (renders nothing until the response arrives). */
export function ChipFor<T>({ state }: { state: Pick<ApiState<T>, "envelope"> }) {
  const e = state.envelope;
  return <SourceChip source={e?.source} asOf={e?.as_of} notes={e?.notes} />;
}

/** First envelope note, for empty states that should say why. */
export function firstNote<T>(state: Pick<ApiState<T>, "envelope">): string | undefined {
  const n = state.envelope?.notes;
  return Array.isArray(n) && typeof n[0] === "string" && n[0].trim() ? n[0] : undefined;
}

/** Rows from a list, or from `{rows|items|data|<key>}`; non-objects are dropped. */
export function rowsFrom(v: unknown, ...keys: string[]): Row[] {
  if (Array.isArray(v)) return v.filter((x) => x && typeof x === "object" && !Array.isArray(x)) as Row[];
  const o = asObject(v);
  for (const k of [...keys, "rows", "items", "data"]) {
    if (Array.isArray(o[k])) return rowsFrom(o[k]);
  }
  return [];
}

/** Plain strings from a list (strings or `{name|table|full_name|id}` objects). */
export function namesFrom(v: unknown): string[] {
  return asArray(v).map((x) => (typeof x === "string" ? x : str(asObject(x).full_name) || str(asObject(x).table) || str(asObject(x).name) || str(asObject(x).id)))
    .filter(Boolean);
}

/** Status → chip tone (PASS / APPLIED / SUCCESS green; WARN / REQUESTED amber; FAIL / FAILED red; running blue). */
export function statusTone(s: unknown): Tone {
  const k = str(s).toUpperCase();
  if (!k) return "neutral";
  if (/^(PASS|PASSED|APPLIED|SUCCESS|SUCCEEDED|OK|COMPLETED|MATCH|TERMINATED_SUCCESS)$/.test(k)) return "success";
  if (/(FAIL|ERROR|INTERNAL_ERROR|TIMEDOUT|CANCELED|CANCELLED|DENIED|REJECTED)/.test(k)) return "danger";
  if (/(WARN|REQUESTED|SKIPPED|PENDING|QUEUED|BLOCKED|WAITING)/.test(k)) return "warning";
  if (/(RUNNING|APPLYING|IN_PROGRESS|TERMINATING|STARTING)/.test(k)) return "info";
  return "neutral";
}

/** Last dotted segment of a fully qualified name ("cat.schema.table" → "table"). */
export function shortName(full: unknown): string {
  const s = str(full);
  const i = s.lastIndexOf(".");
  return i >= 0 ? s.slice(i + 1) : s;
}

/** Numeric value of a row field (DECIMALs may arrive as strings); 0 when missing. */
export function numOf(row: Row, ...keys: string[]): number {
  for (const k of keys) {
    const v = row[k];
    const n = typeof v === "number" ? v : typeof v === "string" && v.trim() !== "" ? Number(v) : NaN;
    if (Number.isFinite(n)) return n;
  }
  return 0;
}

/** Epoch milliseconds / seconds or ISO string → ISO string (job APIs return epoch ms). */
export function toIso(v: unknown): string | undefined {
  if (typeof v === "number" && Number.isFinite(v) && v > 0) {
    const ms = v < 1e12 ? v * 1000 : v;
    return new Date(ms).toISOString();
  }
  if (typeof v === "string" && v.trim()) return v;
  return undefined;
}

/** Only http(s) or app-relative links become anchors; anything else renders as text. */
export function safeHref(url: unknown): string | null {
  const u = str(url).trim();
  return /^https?:\/\//i.test(u) || (u.startsWith("/") && !u.startsWith("//")) ? u : null;
}

export const SECTION_SCROLL = "scroll-mt-4";

/** Native <select> styling: the input look without the input's full width. */
export const selectCls = `${inputCls.replace("w-full", "w-auto max-w-full")} py-1.5`;
