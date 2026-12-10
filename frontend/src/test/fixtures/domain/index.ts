// Domain fixtures (FRONTEND-DOMAIN tests only — never imported by shipped code) + mock-route helpers.
import { env } from "@/test/mockApi";
import * as genealogy from "./genealogy";
import * as overview from "./overview";
import * as predictive from "./predictive";
import * as recall from "./recall";
import * as signals from "./signals";
import * as telemetry from "./telemetry";
import * as trace from "./trace";

export { genealogy, overview, predictive, recall, signals, telemetry, trace };

export const ME = { email: "reviewer@example.com", display_name: "QA Reviewer", is_admin: false, admin_source: null };
export const ADMIN = { email: "admin@example.com", display_name: "App Admin", is_admin: true, admin_source: "deployer" };
export const CREATOR = { email: "creator@example.com", display_name: "Investigation Creator", is_admin: false, admin_source: null };

/** Base routes every page render needs (shell reads). */
export function baseRoutes(me: Record<string, unknown> = ME) {
  return {
    "GET /api/me": me,
    "GET /api/health": { status: "ok", tiers: { lakebase: { ok: true }, warehouse: { ok: true }, snapshot: { ok: true, tables: 30 } } },
  };
}

/** Route answering 500 with a detail (read failure). */
export const fail = { status: 500, body: { detail: "upstream query failed" } };

export { env };
