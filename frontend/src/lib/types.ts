// Types mirroring CONTRACT.md §6 for the platform pages. Everything the UI reads from the server is optional-safe:
// pages render partial payloads and never assume a field is present.

/** Read tiers (CONTRACT §0 rule 3): Lakebase serving → SQL warehouse gold → bundled snapshot. */
export type Source = "lakebase" | "warehouse" | "snapshot" | (string & {});

export interface Envelope<T> {
  data: T;
  source?: Source;
  as_of?: string;
  notes?: string[];
}

export type Row = Record<string, unknown>;

// ── platform ───────────────────────────────────────────────────────────────────────────────────────────────────
export interface Me {
  email?: string;
  display_name?: string;
  is_admin?: boolean;
  admin_source?: string | null;
}

export interface TierHealth { ok?: boolean; reason?: string | null; tables?: number }

export interface Health {
  status?: string;
  version?: string;
  tiers?: { lakebase?: TierHealth; warehouse?: TierHealth; snapshot?: TierHealth } & Record<string, TierHealth | undefined>;
  ai_enabled?: boolean;
}

export interface ResourceItem { label?: string; kind?: string; url?: string; detail?: string }
export interface ResourceGroup { group?: string; items?: ResourceItem[] }

// ── admins + audit ─────────────────────────────────────────────────────────────────────────────────────────────
export interface AdminEntry {
  email?: string;
  display_name?: string;
  /** deployer | bootstrap | granted (CONTRACT §7). */
  source?: string;
  granted_by?: string | null;
  granted_at?: string | null;
  reason?: string | null;
  revocable?: boolean;
}

export interface AdminsData {
  admins?: AdminEntry[];
  me?: Me | string;
  is_admin?: boolean;
  can_manage?: boolean;
  store_note?: string;
}

export interface AuditEvent {
  id?: number | string;
  at?: string;
  actor?: string;
  action?: string;
  target?: string;
  detail?: unknown;
}

// ── AI ─────────────────────────────────────────────────────────────────────────────────────────────────────────
export interface AiCapabilities {
  ai_enabled?: boolean;
  genie?: boolean | { enabled?: boolean; reason?: string; space_id?: string };
  genie_enabled?: boolean;
  reason?: string;
  llm?: boolean | { enabled?: boolean };
}

/** Who Genie ran as: the signed-in user (on-behalf-of) or the app's own identity. */
export interface GenieIdentity { mode?: "user" | "app" | (string & {}); principal?: string | null }

export interface GenieAnswer {
  identity?: GenieIdentity | null;
  conversation_id?: string;
  message_id?: string;
  status?: string;
  text?: string;
  sql?: string;
  columns?: (string | { name?: string })[];
  rows?: unknown[];
  suggested?: string[];
}

export interface GenieSample { thread?: string; question?: string; q?: string }

// ── connectors ─────────────────────────────────────────────────────────────────────────────────────────────────
/** A bronze table a connector lands (GET /api/connectors → connectors[].bronze_tables[]); a bare name is tolerated. */
export interface ConnectorTable {
  table?: string;
  dataset?: string | null;
  full_name?: string | null;
  in_contract?: boolean;
  in_uc?: boolean | null;
  row_count?: number | null;
  last_modified?: string | null;
  comment?: string;
}

/** One source system × ingestion route. Every field is optional; missing renders "—". */
export interface Connector {
  id?: string;
  system?: string;
  category?: string;
  example_products?: string[];
  /** "Lakeflow Connect managed connector" | "database CDC via Lakeflow Connect" | "partner connector" |
   *  "Zerobus Ingest" | "Auto Loader on ADLS" (free text tolerated). */
  route?: string;
  /** GA | Public Preview | Beta | Partner | verify. */
  status?: string;
  bronze_tables?: (ConnectorTable | string)[];
  bronze_prefixes?: string[];
  silver_tables?: string[];
  gold_tables?: string[];
  cadence?: string;
  threads?: string[];
  notes?: string;
  row_count?: number | null;
}

export interface ConnectorRoute { route?: string; summary?: string; count?: number }

export interface ConnectorsData {
  title?: string;
  note?: string;
  connectors?: Connector[];
  routes?: ConnectorRoute[];
  layers?: Record<string, number>;
  unmapped_bronze?: string[];
  counts_live?: boolean;
}
