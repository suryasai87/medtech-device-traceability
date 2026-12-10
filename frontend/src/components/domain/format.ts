// Domain number / date formatting. Every formatter is total: missing input renders an em dash, never "NaN".
import { DASH, fmtCount, toNum } from "@/lib/format";

const MINUS = "−";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Fixed-digit number: 1.805 → "1.81". */
export function fmtNum(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  const s = Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return n < 0 && Number(Math.abs(n).toFixed(digits)) !== 0 ? `${MINUS}${s}` : s;
}

/** Signed fixed-digit number: 2.4 → "+2.40". */
export function fmtSigned(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  const s = Math.abs(n).toFixed(digits);
  if (Number(s) === 0) return s;
  return n > 0 ? `+${s}` : `${MINUS}${s}`;
}

/** A share that may arrive as 0–1 or 0–100 → 0–1 (yields, on-time %, concentrations). */
export function asShare(v: unknown): number | undefined {
  const n = toNum(v);
  if (n === undefined) return undefined;
  return Math.abs(n) > 1.000001 ? n / 100 : n;
}

/** 0.9731 or 97.31 → "97.3%". */
export function fmtShare(v: unknown, digits = 1): string {
  const s = asShare(v);
  if (s === undefined) return DASH;
  const p = s * 100;
  const t = `${Math.abs(p).toFixed(digits)}%`;
  return p < 0 && Number(Math.abs(p).toFixed(digits)) !== 0 ? `${MINUS}${t}` : t;
}

/** Whole count with thousands separators (tables): 1834 → "1,834". */
export function fmtInt(v: unknown): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  return Math.round(n).toLocaleString("en-US");
}

/** Compact count for tiles: 52140 → "52.1K" (lib/format fmtCount). */
export const fmtCompact = fmtCount;

/** Milliseconds: 38.2 → "38 ms", 1250 → "1.25 s". */
export function fmtMs(v: unknown): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  if (n >= 1000) return `${(n / 1000).toFixed(2)} s`;
  return `${n < 10 ? n.toFixed(1) : Math.round(n)} ms`;
}

/** Seconds: 42.3 → "42 s", 312 → "5.2 min". */
export function fmtSec(v: unknown): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  if (n >= 90) return `${(n / 60).toFixed(1)} min`;
  return `${n < 10 ? n.toFixed(1) : Math.round(n)} s`;
}

/** ISO date or timestamp → "YYYY-MM-DD" (undefined when not a date). */
export function isoDay(v: unknown): string | undefined {
  if (typeof v !== "string") return undefined;
  const m = /^(\d{4}-\d{2}-\d{2})/.exec(v.trim());
  return m ? m[1] : undefined;
}

/** "2026-08-29" → "Aug 29, 2026" (date-only values are not shifted by the local time zone). */
export function fmtDay(v: unknown): string {
  const d = isoDay(v);
  if (!d) return typeof v === "string" && v ? v : DASH;
  const [y, m, day] = d.split("-");
  return `${MONTHS[Number(m) - 1] ?? m} ${Number(day)}, ${y}`;
}

/** "2026-08-01" → "Aug 2026". */
export function fmtMonth(v: unknown): string {
  const d = isoDay(v) ?? (typeof v === "string" && /^\d{4}-\d{2}$/.test(v) ? `${v}-01` : undefined);
  if (!d) return typeof v === "string" && v ? v : DASH;
  const [y, m] = d.split("-");
  return `${MONTHS[Number(m) - 1] ?? m} ${y}`;
}

/** "2026-08-01" → "Aug '26" (axis ticks). */
export function shortMonth(v: unknown): string {
  const d = isoDay(v) ?? (typeof v === "string" && /^\d{4}-\d{2}$/.test(v) ? `${v}-01` : undefined);
  if (!d) return typeof v === "string" ? v : "";
  const [y, m] = d.split("-");
  return `${MONTHS[Number(m) - 1] ?? m} '${y.slice(2)}`;
}

/** "2026-08-29" → "Aug 29" (axis ticks for daily / weekly series). */
export function shortDay(v: unknown): string {
  const d = isoDay(v);
  if (!d) return typeof v === "string" ? v : "";
  const [, m, day] = d.split("-");
  return `${MONTHS[Number(m) - 1] ?? m} ${Number(day)}`;
}

/** ISO timestamp → "Dec 7, 2026, 18:00 UTC" (timestamps are shown in UTC: the data is UTC end to end). */
export function fmtTs(v: unknown): string {
  if (typeof v !== "string" && typeof v !== "number") return DASH;
  if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v.trim())) return fmtDay(v);
  const t = new Date(v);
  if (Number.isNaN(t.getTime())) return String(v);
  const iso = t.toISOString();
  return `${fmtDay(iso)}, ${iso.slice(11, 16)} UTC`;
}

/** Whole days from a → b (ISO dates); undefined when either is missing. */
export function daysBetween(a: unknown, b: unknown): number | undefined {
  const da = isoDay(a);
  const db = isoDay(b);
  if (!da || !db) return undefined;
  return Math.round((Date.parse(`${db}T00:00:00Z`) - Date.parse(`${da}T00:00:00Z`)) / 86_400_000);
}

/** "IP400" → "IP400", plural helper: plural(1, "lot") → "1 lot", plural(3, "lot") → "3 lots". */
export function plural(n: number | undefined, word: string, many?: string): string {
  if (n === undefined) return `${DASH} ${many ?? `${word}s`}`;
  return `${fmtInt(n)} ${n === 1 ? word : (many ?? `${word}s`)}`;
}

/** Truncated token for display ("pt_9f3a…c21e"); the full token stays in the title. */
export function shortToken(v: unknown, keep = 6): string {
  const s = typeof v === "string" ? v : "";
  if (!s) return DASH;
  return s.length <= keep * 2 + 1 ? s : `${s.slice(0, keep)}…${s.slice(-4)}`;
}

/** "BATTERY_SAG" → "Battery sag"; "MISSED_BY_QMS" → "Missed by QMS" (keeps known acronyms). */
export function labelOf(code: unknown): string {
  const s = typeof code === "string" ? code : "";
  if (!s) return DASH;
  const ACR = new Set(["QMS", "NCR", "CAPA", "SPC", "UDI", "MDR", "MIR", "CoA", "COA", "DC", "FSN", "ML", "GDPR", "EU", "US", "IP", "OTA"]);
  return s
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((w, i) => (ACR.has(w.toUpperCase()) ? (w.toUpperCase() === "COA" ? "CoA" : w.toUpperCase()) : i === 0 ? w[0].toUpperCase() + w.slice(1).toLowerCase() : w.toLowerCase()))
    .join(" ");
}
