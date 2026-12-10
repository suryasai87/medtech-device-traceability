// /how-it-works — How It Works (CONTRACT §11 page 1, the default route): the animated dots-between-boxes flow
// (how-it-works-flow skill) from the five systems of record through Auto Loader, the Lakeflow medallion, ML and the
// Structured Streaming alerts into Lakebase and this app, with Unity Catalog governance under everything; a
// numbered STEPS legend; how reads stay up; and "Where it runs" (GET /api/platform/resources).
import {
  Activity, AppWindow, BrainCircuit, Cpu, Database, ExternalLink, Factory, FileStack, Layers, MapPin, Package, Radio,
  Server, ShieldCheck, ClipboardCheck, Sparkles, Users, Waves,
} from "lucide-react";
import { motion } from "framer-motion";
import FlowDiagram, { type FlowEdge, type FlowNode, type FlowZone } from "@/components/flow/FlowDiagram";
import { Card, Loading, stagger, staggerItem } from "@/components/ui";
import { useApi } from "@/lib/api";
import { asArray, asObject, str } from "@/lib/safe";
import type { ResourceGroup, ResourceItem } from "@/lib/types";
import { ChipFor, PlatformHeader, safeHref } from "./shared";

const ORANGE = "hsl(var(--db-orange))";
const LAVA = "hsl(var(--db-lava))";
const TEAL = "hsl(var(--db-teal))";
const BLUE = "hsl(var(--azure))";
const GREEN = "hsl(var(--success))";
const MUTED = "hsl(var(--muted-foreground))";
const IC = { size: 15 } as const;

// Columns: 204 px step, 156 px boxes (48 px lanes between them). Rows are tuned so no edge crosses a box.
const X = [12, 216, 420, 624, 828, 1032];
const W = 156;
export const CANVAS = { w: 1200, h: 596 };

export const ZONES: FlowZone[] = [
  { id: "outside", x: 2, y: 2, w: 176, h: 446, label: "1 · Systems of record", color: MUTED, dashed: true },
  { id: "platform", x: 204, y: 2, w: 994, h: 590, label: "Databricks platform", color: LAVA },
];

// Content budget per box (so nothing clips at the smallest scale): a one-line title, ≤ 2 subtitle lines, ≤ 2 short chips.
export const NODES: FlowNode[] = [
  // 1 · systems of record (read, never written back)
  { id: "sap", x: X[0], y: 34, w: W, h: 76, title: "SAP ERP", subtitle: "materials · batches · deliveries · serials", icon: <Package {...IC} />, accent: ORANGE, variant: "outside" },
  { id: "sf", x: X[0], y: 116, w: W, h: 76, title: "Salesforce", subtitle: "accounts · assets · cases · implants", icon: <Users {...IC} />, accent: ORANGE, variant: "outside" },
  { id: "mes", x: X[0], y: 198, w: W, h: 76, title: "MES", subtitle: "orders · genealogy · process data · UDI", icon: <Factory {...IC} />, accent: ORANGE, variant: "outside" },
  { id: "iot", x: X[0], y: 280, w: W, h: 76, title: "IoT devices", subtitle: "connected fleet · every 6 h", icon: <Radio {...IC} />, accent: LAVA, variant: "outside" },
  { id: "qms", x: X[0], y: 362, w: W, h: 76, title: "QMS", subtitle: "complaints · NCR · CAPA · recalls · CoA", icon: <ClipboardCheck {...IC} />, accent: ORANGE, variant: "outside" },
  // 2 · ingest
  { id: "autoloader", x: X[1], y: 78, w: W, h: 124, step: 2, title: "Auto Loader", subtitle: "batch files · cloudFiles", icon: <FileStack {...IC} />, accent: ORANGE,
    chips: ["CSV · NDJSON · Parquet", "schema evolution"] },
  { id: "stream_in", x: X[1], y: 264, w: W, h: 110, step: 2, title: "Streaming ingest", subtitle: "Auto Loader stream · NDJSON.gz", icon: <Waves {...IC} />, accent: LAVA,
    chips: ["Structured Streaming"] },
  // 3–5 · Lakeflow Spark Declarative Pipelines medallion
  { id: "bronze", x: X[2], y: 140, w: W, h: 124, step: 3, title: "Bronze", subtitle: "raw streaming tables, one per source", icon: <Layers {...IC} />, accent: ORANGE,
    chips: ["_ingest_file", "_rescued_data"] },
  { id: "silver", x: X[3], y: 140, w: W, h: 124, step: 4, title: "Silver", subtitle: "expectations + quarantine · SCD2 · tokens", icon: <ShieldCheck {...IC} />, accent: BLUE,
    chips: ["AUTO CDC", "masks"] },
  { id: "gold", x: X[4], y: 140, w: W, h: 124, step: 5, title: "Gold", subtitle: "traceability · KPIs · signals · recall", icon: <Sparkles {...IC} />, accent: LAVA,
    chips: ["genealogy", "SPC"] },
  // 6–7 · intelligence
  { id: "ml", x: X[5], y: 20, w: W, h: 122, step: 6, title: "ML", subtitle: "MLflow · UC model @champion", icon: <BrainCircuit {...IC} />, accent: GREEN,
    chips: ["failure risk", "lead time"] },
  { id: "alerts", x: X[3], y: 330, w: W, h: 110, step: 7, title: "Streaming alerts", subtitle: "watermark 12 h · 1-day windows", icon: <Activity {...IC} />, accent: LAVA,
    chips: ["foreachBatch MERGE"] },
  // 8–9 · serving
  { id: "lakebase", x: X[5], y: 196, w: W, h: 108, step: 8, title: "Lakebase", subtitle: "serving copies + governed writes", icon: <Server {...IC} />, accent: TEAL,
    chips: ["Postgres", "OAuth"] },
  { id: "app", x: X[5], y: 360, w: W, h: 88, step: 9, title: "This app", subtitle: "FastAPI + React · Databricks Apps", icon: <AppWindow {...IC} />, accent: TEAL },
  // 10 · governance under everything
  { id: "uc", x: X[1], y: 476, w: X[5] + W - X[1], h: 104, step: 10, title: "Unity Catalog governance", subtitle: "one permission model under every layer, the models and the app's reads",
    icon: <Database {...IC} />, accent: BLUE,
    chips: ["classification tags", "region row filter", "PII column masks", "keyed tokenization", "lineage", "audit from system tables", "GDPR erasure"] },
];

export const EDGES: FlowEdge[] = [
  { from: "sap", to: "autoloader", color: ORANGE, dots: 2 },
  { from: "sf", to: "autoloader", color: ORANGE, dots: 2 },
  { from: "mes", to: "autoloader", color: ORANGE, dots: 2 },
  { from: "qms", to: "autoloader", color: ORANGE, dots: 2 },
  { from: "iot", to: "stream_in", color: LAVA, dots: 3 },
  { from: "autoloader", to: "bronze", color: ORANGE, dots: 2 },
  { from: "stream_in", to: "bronze", color: LAVA, dots: 2 },
  { from: "bronze", to: "silver", color: ORANGE, dots: 2 },
  { from: "silver", to: "gold", color: BLUE, dots: 2 },
  { from: "gold", to: "ml", color: GREEN, dots: 2 },
  { from: "gold", to: "lakebase", color: TEAL, dots: 3 },
  { from: "ml", to: "lakebase", fromSide: "bottom", toSide: "top", color: GREEN, dots: 2, label: "risk scores" },
  { from: "silver", to: "alerts", fromSide: "bottom", toSide: "top", color: LAVA, dots: 3, label: "readStream" },
  { from: "alerts", to: "lakebase", color: LAVA, dots: 3, label: "live alerts" },
  { from: "lakebase", to: "app", fromSide: "bottom", toSide: "top", color: TEAL, dots: 3, label: "serving reads" },
];

export const STEPS: { n: string; title: string; body: string; tech: string }[] = [
  { n: "1", title: "Systems of record", tech: "UC volume landing",
    body: "SAP ERP, Salesforce, MES, connected devices and the QMS drop their extracts into a Unity Catalog volume. They are read, never written back." },
  { n: "2", title: "Ingest", tech: "Auto Loader · Structured Streaming",
    body: "Auto Loader picks up CSV, NDJSON and Parquet incrementally with schema evolution; device telemetry streams in as gzip NDJSON, one file per day plus simulated 6-hour ticks." },
  { n: "3", title: "Bronze", tech: "Lakeflow streaming tables",
    body: "Raw, append-only copies of every source with the file path, ingest time, source system and any rescued data, so every record traces to the file it came from." },
  { n: "4", title: "Silver", tech: "Expectations · AUTO CDC · masks",
    body: "Named expectations quarantine bad rows (invalid GTIN check digits, unknown serials, future timestamps), duplicates drop, customers keep SCD Type 2 history, patients become keyed tokens and contact PII is masked." },
  { n: "5", title: "Gold", tech: "Materialized views",
    body: "Device trace, lot genealogy closure, quality KPIs, SPC control limits, complaint signals, recall scope and market exposure: one computation path per number." },
  { n: "6", title: "Failure prediction", tech: "MLflow · UC model",
    body: "Weekly telemetry and manufacturing features train a gradient-boosted model; the champion version scores every monitored device and records how early it flagged real failures." },
  { n: "7", title: "Streaming alerts", tech: "Structured Streaming",
    body: "A watermarked stream over silver telemetry raises battery-sag, alarm-burst and over-temperature alerts per device and upserts them into Delta and Lakebase in each micro-batch." },
  { n: "8", title: "Lakebase", tech: "Managed Postgres",
    body: "Serving copies of the gold datasets for fast lookups, the live alert table, and the app's own governed writes: triage decisions, recall investigations with e-signatures, GDPR requests, admins and the audit log." },
  { n: "9", title: "This app", tech: "Databricks Apps",
    body: "Reads Lakebase first, then the SQL warehouse, then a bundled synthetic snapshot, so a page never fails. It writes only its own Lakebase tables." },
  { n: "10", title: "Unity Catalog", tech: "Governance",
    body: "Classification tags, a region row filter on complaints, PII column masks, a privacy-reader vault filter, lineage, audit from system tables and a GDPR erasure job govern every layer." },
];

const TIERS = [
  { name: "Lakebase", tone: "border-success/40 bg-success/10 text-success", icon: <Server size={14} aria-hidden />, body: "serving tables and the app's own writes" },
  { name: "SQL warehouse", tone: "border-azure/40 bg-azure/10 text-azure", icon: <Database size={14} aria-hidden />, body: "gold tables when Lakebase does not answer" },
  { name: "Synthetic snapshot", tone: "border-warning/45 bg-warning/10 text-warning", icon: <Package size={14} aria-hidden />, body: "bundled copy pulled from Unity Catalog: same content, amber pill" },
];

export function resourceGroupsOf(data: unknown): { group: string; items: ResourceItem[] }[] {
  const raw = Array.isArray(data) ? data : asArray<ResourceGroup>(asObject(data).groups);
  return raw.map((g) => {
    const o = asObject(g);
    const items = asArray<ResourceItem>(o.items).filter((i) => i && typeof i === "object" && str(asObject(i).label));
    return { group: str(o.group) || str(o.title) || "Resources", items };
  }).filter((g) => g.items.length > 0);
}

/** "Where it runs": deep links into the workspace, built server-side from the deployment's env. Never fails the page. */
export function WhereItRuns() {
  const state = useApi<ResourceGroup[]>("/api/platform/resources");
  const groups = resourceGroupsOf(state.data);
  return (
    <Card title={<span className="inline-flex items-center gap-2"><MapPin size={15} aria-hidden className="text-teal" /> Where it runs</span>}
      subtitle="The real workspace objects behind this demo. Links open in a new tab; opening one uses your own permissions."
      actions={<ChipFor state={state} />}>
      <div data-testid="where-it-runs">
        {state.loading && !state.data ? <Loading label="Loading resource links…" className="py-3" />
          : state.error && !state.data ? <p className="text-ui-sm text-muted-foreground" data-testid="where-it-runs-unavailable">Resource links are unavailable right now. The rest of the page is unaffected.</p>
          : !groups.length ? <p className="text-ui-sm text-muted-foreground" data-testid="where-it-runs-empty">No resource links are configured for this deployment.</p>
          : (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              {groups.map((g) => (
                <div key={g.group} className="rounded-lg border border-border bg-background/40 p-3" data-testid={`resource-group-${g.group}`}>
                  <div className="mb-1.5 text-ui-xs font-semibold uppercase tracking-[0.1em] text-muted-foreground">{g.group}</div>
                  <ul className="space-y-1.5">
                    {g.items.map((it, i) => {
                      const href = safeHref(it.url);
                      return (
                        <li key={`${str(it.label)}-${i}`} className="text-ui-sm">
                          {href ? (
                            <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-semibold text-primary hover:underline">
                              {str(it.label)} <ExternalLink size={12} aria-hidden /><span className="sr-only">(opens in a new tab)</span>
                            </a>
                          ) : <span className="font-semibold">{str(it.label)}</span>}
                          {(str(it.kind) || str(it.detail)) && (
                            <div className="num break-all text-ui-xs text-muted-foreground">{[str(it.kind), str(it.detail)].filter(Boolean).join(" · ")}</div>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))}
            </div>
          )}
      </div>
    </Card>
  );
}

export default function HowItWorks() {
  return (
    <div className="space-y-5" data-testid="how-it-works-page">
      <PlatformHeader eyebrow="Overview" title="How It Works"
        subtitle="Five systems of record become one governed lakehouse that traces every device, flags quality signals early, predicts failures and sizes a recall in milliseconds." />

      <Card className="!p-3 md:!p-4">
        <FlowDiagram nodes={NODES} edges={EDGES} zones={ZONES} width={CANVAS.w} height={CANVAS.h}
          label="Data flow: SAP ERP, Salesforce, MES, IoT devices and QMS are ingested by Auto Loader into bronze, refined in silver and gold, feed ML and streaming alerts, are served from Lakebase to this app, all governed by Unity Catalog." />
      </Card>

      <section aria-labelledby="hiw-steps">
        <h2 id="hiw-steps" className="mb-2 text-ui-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">Steps</h2>
        <motion.ol variants={stagger} initial="initial" animate="animate" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" data-testid="hiw-steps">
          {STEPS.map((s) => (
            <motion.li key={s.n} variants={staggerItem} className="glass rounded-xl p-3.5">
              <div className="flex items-center gap-2">
                <span className="num grid h-6 w-6 shrink-0 place-items-center rounded-full bg-primary text-ui-xs font-bold text-primary-foreground">{s.n}</span>
                <span className="text-ui-md font-bold leading-tight">{s.title}</span>
              </div>
              <div className="num mt-1.5 text-ui-2xs font-medium uppercase tracking-wide text-teal">{s.tech}</div>
              <p className="mt-1 text-ui-sm text-muted-foreground">{s.body}</p>
            </motion.li>
          ))}
        </motion.ol>
      </section>

      <Card title={<span className="inline-flex items-center gap-2"><Cpu size={15} aria-hidden className="text-primary" /> How reads stay up</span>}
        subtitle="Every read falls back in order and says where it came from: the pill in the top bar shows the lowest tier the page used. Writes never fall back: they fail loudly instead.">
        <ol className="grid gap-2 md:grid-cols-3" data-testid="hiw-tiers">
          {TIERS.map((t, i) => (
            <li key={t.name} className={`flex items-start gap-2 rounded-lg border px-3 py-2.5 ${t.tone}`}>
              <span className="mt-0.5 shrink-0">{t.icon}</span>
              <span className="min-w-0">
                <span className="block text-ui-sm font-bold">{i + 1}. {t.name}</span>
                <span className="block text-ui-xs text-muted-foreground">{t.body}</span>
              </span>
            </li>
          ))}
        </ol>
      </Card>

      <WhereItRuns />
    </div>
  );
}
