// Data helpers for domain pages: tier ranking across several envelopes, grouping, list / JSON parsing and tolerant
// count pairs. Everything accepts unknown input — API payloads are never trusted to have a field.
import { toNum } from "@/lib/format";
import { asArray, asObject, str } from "@/lib/safe";
import type { Envelope, Row } from "@/lib/types";

const RANK: Record<string, number> = { lakebase: 0, warehouse: 1, snapshot: 2 };

/** The most degraded tier among several envelopes (snapshot > warehouse > lakebase), notes merged. */
export function worstSource(envs: (Envelope<unknown> | undefined)[]): { source?: string; as_of?: string; notes: string[] } {
  let worst: Envelope<unknown> | undefined;
  const notes: string[] = [];
  for (const e of envs) {
    if (!e) continue;
    (Array.isArray(e.notes) ? e.notes : []).forEach((n) => {
      if (typeof n === "string" && !notes.includes(n)) notes.push(n);
    });
    if (!e.source) continue;
    if (!worst || (RANK[e.source] ?? 1) > (RANK[worst.source ?? ""] ?? 1)) worst = e;
  }
  return { source: worst?.source, as_of: worst?.as_of, notes };
}

/** Rows of an array payload (non-objects dropped). */
export function rowsOf(v: unknown): Row[] {
  return asArray(v).filter((r): r is Row => !!r && typeof r === "object" && !Array.isArray(r));
}

/** Rows from a bare list or from the first list-valued key of a wrapping object (e.g. `{results: [...], ms}`). */
export function listOf(v: unknown, ...keys: string[]): Row[] {
  if (Array.isArray(v)) return rowsOf(v);
  const o = asObject(v);
  for (const k of keys) if (Array.isArray(o[k])) return rowsOf(o[k]);
  return [];
}

/** Group rows by a key (insertion order kept). */
export function groupBy<T>(rows: T[], key: (r: T) => string): Map<string, T[]> {
  const m = new Map<string, T[]>();
  rows.forEach((r) => {
    const k = key(r);
    const list = m.get(k);
    if (list) list.push(r);
    else m.set(k, [r]);
  });
  return m;
}

/** Sum of a numeric field (numeric strings counted, others skipped). */
export function sumOf(rows: Row[], field: string): number {
  return rows.reduce((s, r) => s + (toNum(r?.[field]) ?? 0), 0);
}

/** Truthy flag from boolean / "true" / 1 (warehouse and snapshot tiers differ in typing). */
export function flag(v: unknown): boolean {
  return v === true || v === 1 || (typeof v === "string" && /^(true|t|1|yes|y)$/i.test(v.trim()));
}

/** "a, b,c" or ["a","b"] → ["a","b","c"] (CONTRACT §6: gold exposes lists as comma-separated strings). */
export function splitList(v: unknown): string[] {
  if (Array.isArray(v)) return v.map((x) => str(x).trim()).filter(Boolean);
  return str(v)
    .split(/[,;]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/** Parse a JSON string (or pass an object / array through); undefined when not parseable. */
export function parseJson<T = unknown>(v: unknown): T | undefined {
  if (v && typeof v === "object") return v as T;
  if (typeof v !== "string" || !v.trim()) return undefined;
  try {
    return JSON.parse(v) as T;
  } catch {
    return undefined;
  }
}

/**
 * [label, n] pairs from either `[{<labelKey>, <valueKey>}]` or `{label: n}`. Used for by_status / by_country payloads
 * whose exact shape the backend may choose (list of rows or a count map).
 */
export function countPairs(v: unknown, labelKeys: string[], valueKeys: string[]): [string, number][] {
  if (Array.isArray(v)) {
    return v
      .map((r) => {
        const o = asObject(r);
        const label = str(labelKeys.map((k) => o[k]).find((x) => x !== undefined && x !== null && x !== ""));
        const n = toNum(valueKeys.map((k) => o[k]).find((x) => toNum(x) !== undefined));
        return [label, n ?? 0] as [string, number];
      })
      .filter(([l]) => l);
  }
  if (v && typeof v === "object") {
    return Object.entries(v as Row)
      .filter(([, n]) => toNum(n) !== undefined)
      .map(([k, n]) => [k, toNum(n) ?? 0] as [string, number]);
  }
  return [];
}

/** Median of finite numbers (undefined for none). */
export function median(xs: number[]): number | undefined {
  const a = xs.filter((x) => Number.isFinite(x)).sort((p, q) => p - q);
  if (!a.length) return undefined;
  const m = Math.floor(a.length / 2);
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}

/** Case-insensitive equality of two strings after trimming (email confirmation). */
export function sameText(a: unknown, b: unknown): boolean {
  const x = str(a).trim().toLowerCase();
  return !!x && x === str(b).trim().toLowerCase();
}

export interface Driver { feature: string; value: unknown; direction: string }

/** top_drivers (JSON array string `[{"feature","value","direction"}]`, CONTRACT §6 failure_risk) → drivers. */
export function parseDrivers(v: unknown): Driver[] {
  const arr = parseJson<unknown[]>(v);
  return Array.isArray(arr)
    ? arr.map((x) => asObject(x)).filter((x) => str(x.feature)).map((x) => ({ feature: str(x.feature), value: x.value, direction: str(x.direction) }))
    : [];
}
