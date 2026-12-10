// Number / date formatting. Every formatter is total: missing or non-finite input renders an em dash, so a partial
// API response never produces "NaN" or "undefined" on screen.

const MINUS = "−";
export const DASH = "—";

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/** Coerce API numbers that may arrive as strings (warehouse DECIMALs) to numbers; undefined when not numeric. */
export function toNum(v: unknown): number | undefined {
  if (isNum(v)) return v;
  if (typeof v === "string" && v.trim() !== "") {
    const n = Number(v);
    return Number.isFinite(n) ? n : undefined;
  }
  return undefined;
}

/** $1.2M · $34.5M · $1.43B · $12.3K · $950. */
export function fmtMoney(v: unknown, opts: { signed?: boolean; digits?: number } = {}): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  const a = Math.abs(n);
  let body: string;
  if (a >= 1e9) body = `$${(a / 1e9).toFixed(opts.digits ?? 2)}B`;
  else if (a >= 1e6) body = `$${(a / 1e6).toFixed(opts.digits ?? 1)}M`;
  else if (a >= 1e3) body = `$${(a / 1e3).toFixed(opts.digits ?? 1)}K`;
  else body = `$${a.toFixed(a >= 100 || opts.digits === 0 || Number.isInteger(a) ? 0 : 2)}`;
  if (n < 0 && a >= 0.005) return `${MINUS}${body}`;
  if (opts.signed && n > 0 && a >= 0.005) return `+${body}`;
  return body;
}

/** Share → percent: 0.381 → "38.1%". */
export function fmtPct(v: unknown, digits = 1): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  const p = n * 100;
  const s = `${Math.abs(p).toFixed(digits)}%`;
  return p < 0 && Math.abs(p) >= 0.05 ? `${MINUS}${s}` : s;
}

/** Plain count: 1234567 → "1.23M", 45210 → "45.2K", 812 → "812". */
export function fmtCount(v: unknown): string {
  const n = toNum(v);
  if (n === undefined) return DASH;
  const a = Math.abs(n);
  const sign = n < 0 ? MINUS : "";
  if (a >= 1e9) return `${sign}${(a / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${sign}${(a / 1e6).toFixed(2)}M`;
  if (a >= 1e4) return `${sign}${(a / 1e3).toFixed(1)}K`;
  return `${sign}${a.toLocaleString("en-US", { maximumFractionDigits: a < 10 ? 2 : 0 })}`;
}

export function fmtDate(v: unknown): string {
  if (typeof v !== "string" && typeof v !== "number") return DASH;
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return String(v);
  return d.toLocaleString("en-US", { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

/** "3 min ago" / "5 h ago" / "2 d ago" relative to `now` (ms); falls back to the date for anything older or odd. */
export function fmtAgo(v: unknown, now: number = Date.now()): string {
  if (typeof v !== "string" && typeof v !== "number") return DASH;
  const t = new Date(v).getTime();
  if (Number.isNaN(t)) return String(v);
  const s = Math.round((now - t) / 1000);
  if (s < 0) return fmtDate(v);
  if (s < 90) return "just now";
  const m = Math.round(s / 60);
  if (m < 90) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 36) return `${h} h ago`;
  const d = Math.round(h / 24);
  if (d < 30) return `${d} d ago`;
  return fmtDate(v);
}

/** Render any scalar cell value (tables built from API rows). */
export function fmtCell(v: unknown): string {
  if (v == null || v === "") return DASH;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return Number.isFinite(v) ? v.toLocaleString("en-US", { maximumFractionDigits: 4 }) : DASH;
  if (typeof v === "object") {
    try { return JSON.stringify(v); } catch { return String(v); }
  }
  return String(v);
}

/** snake_case / kebab → "Sentence case" label for generic renderers. */
export function humanize(key: string): string {
  const s = key.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
  return s ? s[0].toUpperCase() + s.slice(1) : key;
}

/** Heuristic formatter for a value by its column name (generic tables of API rows). */
export function fmtByKey(key: string, v: unknown): string {
  if (typeof v === "string" && /(_at|_ts|^ts|timestamp)$/i.test(key) && /^\d{4}-\d{2}-\d{2}T/.test(v)) return fmtDate(v);
  if (Array.isArray(v)) return v.length ? v.map((x) => (typeof x === "object" ? fmtCell(x) : String(x))).join(", ") : DASH;
  const n = toNum(v);
  if (n === undefined || typeof v === "boolean") return fmtCell(v);
  const k = key.toLowerCase();
  if (/(^|_)(id|year|version|rank|month|order|n)$/.test(k)) return fmtCell(v);
  if (/(_pct|pct_|percent|share|_rate$|yield)/.test(k) && Math.abs(n) <= 1.5) return fmtPct(n);
  if (/(usd|cost|value|savings|dollar|amount|revenue|_\$)/.test(k)) return fmtMoney(n);
  if (/(units|count|rows|qty|quantity)/.test(k)) return fmtCount(n);
  return fmtCell(n);
}
