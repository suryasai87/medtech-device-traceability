import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { Envelope, Source } from "./types";

// ── source store: the navbar pill shows the LOWEST read tier of the current page ─────────────────────────────────
// A page often mixes tiers (Lakebase serving tables + a gold table only the warehouse has). Showing the last response
// made the pill flip with network timing; showing the most degraded tier is deterministic and honest. The shell
// resets the store on every navigation; `counts` keeps how many reads came from each tier (shown in the tooltip).
export interface SourceState {
  source?: Source;
  as_of?: string;
  notes: string[];
  path?: string;
  counts?: Record<string, number>;
}

const RANK: Record<string, number> = { snapshot: 0, warehouse: 1, lakebase: 2 };
const rank = (s?: string) => (s && s in RANK ? RANK[s] : 1.5);

type Listener = () => void;
let sourceState: SourceState = { notes: [] };
const listeners = new Set<Listener>();

export const sourceStore = {
  get: (): SourceState => sourceState,
  /** Record one read; the shown tier only ever moves down (lakebase → warehouse → snapshot) until reset. */
  set(next: Partial<SourceState>) {
    const counts = { ...(sourceState.counts ?? {}) };
    if (next.source) counts[next.source] = (counts[next.source] ?? 0) + 1;
    const lower = !sourceState.source || (next.source !== undefined && rank(next.source) <= rank(sourceState.source));
    sourceState = lower
      ? { ...sourceState, ...next, notes: next.notes ?? sourceState.notes, counts }
      : { ...sourceState, counts };
    listeners.forEach((l) => l());
  },
  reset() {
    sourceState = { notes: [] };
    listeners.forEach((l) => l());
  },
  subscribe(l: Listener) {
    listeners.add(l);
    return () => {
      listeners.delete(l);
    };
  },
};

export function useSourceState(): SourceState {
  return useSyncExternalStore(sourceStore.subscribe, sourceStore.get, sourceStore.get);
}

// ── errors ──────────────────────────────────────────────────────────────────────────────────────────────────────
export class ApiError extends Error {
  status: number;
  detail: string;
  path: string;
  /** Machine-readable error code from the server (e.g. "already_on_hold", "stale_preview", "token_expired"). */
  code?: string;
  /** The parsed error body (extra fields such as `existing` on a 409). */
  body?: unknown;
  constructor(status: number, detail: string, path: string, code?: string, body?: unknown) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.path = path;
    this.code = code;
    this.body = body;
  }
}

/**
 * Machine code of an error body. The backend answers `{detail, code, ...extra}` (app/mdt/core/errors.py), where a
 * service-specific code (e.g. Conflict(code="already_on_hold")) overrides the class code ("conflict"); a `detail`
 * object `{code, message}` is accepted too.
 */
export function errorCode(body: unknown): string | undefined {
  if (!body || typeof body !== "object" || Array.isArray(body)) return undefined;
  const b = body as Record<string, unknown>;
  if (typeof b.code === "string" && b.code.trim()) return b.code;
  const d = b.detail;
  if (d && typeof d === "object" && !Array.isArray(d)) {
    const c = (d as Record<string, unknown>).code;
    if (typeof c === "string" && c.trim()) return c;
  }
  return undefined;
}

/** Human message for a FastAPI error body: {detail: "..."} or {detail: [{msg, loc}]} or {message}. */
export function errorDetail(body: unknown, fallback: string): string {
  if (body && typeof body === "object") {
    const b = body as Record<string, unknown>;
    const d = b.detail ?? b.message ?? b.error;
    if (typeof d === "string" && d.trim()) return d;
    if (Array.isArray(d)) {
      const msgs = d
        .map((x) => {
          if (x && typeof x === "object") {
            const o = x as Record<string, unknown>;
            const loc = Array.isArray(o.loc) ? o.loc.filter((p) => p !== "body").join(".") : "";
            return [loc, typeof o.msg === "string" ? o.msg : ""].filter(Boolean).join(": ");
          }
          return String(x);
        })
        .filter(Boolean);
      if (msgs.length) return msgs.join("; ");
    }
    if (d && typeof d === "object") {
      const o = d as Record<string, unknown>;
      if (typeof o.message === "string") return o.message;
      try { return JSON.stringify(d); } catch { /* fall through */ }
    }
  }
  if (typeof body === "string" && body.trim()) return body.slice(0, 300);
  return fallback;
}

export function statusHint(status: number): string {
  if (status === 503) return "The operational store (Lakebase) is unavailable right now.";
  if (status === 403) return "You do not have permission for this action.";
  if (status === 409) return "This conflicts with the current state; reload and try again.";
  if (status === 404) return "Not found.";
  if (status === 400 || status === 422) return "The request was not accepted.";
  return `Request failed (HTTP ${status}).`;
}

function isEnvelope(x: unknown): x is Envelope<unknown> {
  return !!x && typeof x === "object" && !Array.isArray(x) && "data" in (x as object) &&
    ("source" in (x as object) || "as_of" in (x as object) || "notes" in (x as object));
}

// ── fetch wrapper ───────────────────────────────────────────────────────────────────────────────────────────────
export interface RequestOpts {
  method?: "GET" | "POST" | "PATCH" | "DELETE" | "PUT";
  body?: unknown;
  signal?: AbortSignal;
  headers?: Record<string, string>;
  /** false = do not update the navbar source pill from this response (writes, background polls). */
  trackSource?: boolean;
}

export async function request<T>(path: string, opts: RequestOpts = {}): Promise<Envelope<T>> {
  const method = opts.method ?? (opts.body !== undefined ? "POST" : "GET");
  const headers: Record<string, string> = { Accept: "application/json", ...(opts.headers ?? {}) };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal,
      credentials: "same-origin",
    });
  } catch (e) {
    if ((e as { name?: string })?.name === "AbortError") throw e;
    throw new ApiError(0, "Could not reach the app server. Check the connection and retry.", path);
  }
  const text = await res.text();
  let json: unknown = undefined;
  if (text) {
    try { json = JSON.parse(text); } catch { json = text; }
  }
  if (!res.ok) {
    throw new ApiError(res.status, errorDetail(json, statusHint(res.status)), path, errorCode(json), json);
  }
  const env: Envelope<T> = isEnvelope(json)
    ? (json as Envelope<T>)
    : { data: json as T, notes: [] };
  if (!Array.isArray(env.notes)) env.notes = [];
  if ((opts.trackSource ?? method === "GET") && env.source) {
    sourceStore.set({ source: env.source, as_of: env.as_of, notes: env.notes, path });
  }
  return env;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>(path, { signal }),
  post: <T>(path: string, body: unknown, opts: Omit<RequestOpts, "body" | "method"> = {}) =>
    request<T>(path, { ...opts, method: "POST", body }),
  patch: <T>(path: string, body: unknown, opts: Omit<RequestOpts, "body" | "method"> = {}) =>
    request<T>(path, { ...opts, method: "PATCH", body }),
  del: <T>(path: string, body?: unknown, opts: Omit<RequestOpts, "body" | "method"> = {}) =>
    request<T>(path, { ...opts, method: "DELETE", body }),
};

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  });
  const s = p.toString();
  return s ? `?${s}` : "";
}

export function messageOf(e: unknown): string {
  if (e instanceof ApiError) return e.detail;
  if (e instanceof Error) return e.message;
  return String(e);
}

// ── read hook ───────────────────────────────────────────────────────────────────────────────────────────────────
export interface ApiState<T> {
  data: T | undefined;
  envelope: Envelope<T> | undefined;
  loading: boolean;
  error: ApiError | Error | undefined;
  reload: () => void;
}

/** GET `path` (null = idle). Aborts on change/unmount; keeps the previous data while reloading. */
export function useApi<T>(path: string | null): ApiState<T> {
  const [nonce, setNonce] = useState(0);
  const [state, setState] = useState<{ env?: Envelope<T>; loading: boolean; error?: ApiError | Error; key?: string }>({
    loading: path !== null,
  });
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (path === null) {
      setState({ loading: false });
      return;
    }
    const ctrl = new AbortController();
    setState((s) => ({ env: s.key === path ? s.env : undefined, loading: true, key: path }));
    request<T>(path, { signal: ctrl.signal })
      .then((env) => {
        if (!ctrl.signal.aborted && mounted.current) setState({ env, loading: false, key: path });
      })
      .catch((e: unknown) => {
        if (ctrl.signal.aborted || !mounted.current) return;
        if ((e as { name?: string })?.name === "AbortError") return;
        setState({ loading: false, error: e instanceof Error ? e : new Error(String(e)), key: path });
      });
    return () => {
      ctrl.abort();
    };
  }, [path, nonce]);

  const reload = useCallback(() => {
    setNonce((n) => n + 1);
  }, []);

  return { data: state.env?.data, envelope: state.env, loading: state.loading, error: state.error, reload };
}
