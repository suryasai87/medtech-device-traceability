import { vi } from "vitest";
import { replaceGlobal } from "./globals";

export interface MockCall {
  method: string;
  path: string;
  url: string;
  body: unknown;
}

export type Handler = (call: MockCall) => { status?: number; body?: unknown } | unknown;

/**
 * Stub global fetch with a route table keyed "METHOD /path" (query string ignored unless the key has one).
 * A handler returning {status, body} controls the status; anything else is the 200 JSON body.
 * Unknown routes answer 404 {detail}. Returns the recorded calls. The real fetch is restored after each test.
 */
export function mockApi(routes: Record<string, Handler | unknown>) {
  const calls: MockCall[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const method = (init?.method ?? "GET").toUpperCase();
    const u = new URL(url, "http://localhost");
    const path = decodeURIComponent(u.pathname);
    let body: unknown = undefined;
    if (typeof init?.body === "string") {
      try { body = JSON.parse(init.body); } catch { body = init.body; }
    }
    const call = { method, path, url, body };
    calls.push(call);
    const withQuery = `${method} ${path}${u.search ? decodeURIComponent(u.search) : ""}`;
    const key = withQuery in routes ? withQuery : `${method} ${path}`;
    if (!(key in routes)) {
      return new Response(JSON.stringify({ detail: `no mock for ${key}` }), { status: 404, headers: { "Content-Type": "application/json" } });
    }
    const h = routes[key];
    const out = typeof h === "function" ? (h as Handler)(call) : h;
    const isCtl = !!out && typeof out === "object" && "status" in (out as object) && ("body" in (out as object));
    const status = isCtl ? ((out as { status?: number }).status ?? 200) : 200;
    const payload = isCtl ? (out as { body?: unknown }).body : out;
    return new Response(payload === undefined ? "" : JSON.stringify(payload), { status, headers: { "Content-Type": "application/json" } });
  });
  replaceGlobal("fetch", fn);
  return { calls, fn };
}

export function env<T>(data: T, source = "warehouse", notes: string[] = []) {
  return { data, source, as_of: "2026-12-08T12:00:00Z", notes };
}
