// Defensive accessors: API payloads are rendered without assuming any field exists.
import type { Row } from "./types";

export function asArray<T = unknown>(v: unknown): T[] {
  return Array.isArray(v) ? (v as T[]) : [];
}

export function asObject(v: unknown): Row {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Row) : {};
}

/** First present (non-null, non-empty) value among keys of an object. */
export function pick<T = unknown>(o: unknown, ...keys: string[]): T | undefined {
  const obj = asObject(o);
  for (const k of keys) {
    const v = obj[k];
    if (v !== undefined && v !== null && v !== "") return v as T;
  }
  return undefined;
}

export function str(v: unknown, fallback = ""): string {
  if (v === undefined || v === null) return fallback;
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  return fallback;
}

/** An array of rows from either a list or a {key: row} map (map keys land in `keyField`). */
export function rowsOf<T extends Row = Row>(v: unknown, keyField = "key"): T[] {
  if (Array.isArray(v)) return v.filter((x) => x && typeof x === "object") as T[];
  if (v && typeof v === "object") {
    return Object.entries(v as Row).map(([k, val]) =>
      (val && typeof val === "object" && !Array.isArray(val) ? { [keyField]: k, ...(val as Row) } : { [keyField]: k, value: val }) as unknown as T,
    );
  }
  return [];
}

/** Count map from either {label: n} or [{label|status|severity, count|n}]. */
export function countsOf(v: unknown): [string, number][] {
  if (Array.isArray(v)) {
    return v
      .map((r) => {
        const o = asObject(r);
        const label = str(pick(o, "label", "status", "severity", "key", "name"));
        const n = Number(pick(o, "count", "n", "value") ?? 0);
        return [label, Number.isFinite(n) ? n : 0] as [string, number];
      })
      .filter(([l]) => l);
  }
  if (v && typeof v === "object") {
    return Object.entries(v as Row)
      .filter(([, n]) => typeof n === "number" || (typeof n === "string" && n !== "" && Number.isFinite(Number(n))))
      .map(([k, n]) => [k, Number(n)]);
  }
  return [];
}
