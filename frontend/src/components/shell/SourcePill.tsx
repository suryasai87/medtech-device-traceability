import { Database, Package, Server } from "lucide-react";
import type { ReactNode } from "react";
import { useApi, useSourceState } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { asObject } from "@/lib/safe";
import type { Health } from "@/lib/types";
import { cx } from "../ui";

export type SourceTone = "green" | "blue" | "amber" | "neutral";

/** Tier → pill (CONTRACT §0 rule 3): green Lakebase, blue Warehouse, amber "Synthetic snapshot" when degraded. */
export function sourceMeta(source?: string): { label: string; tone: SourceTone; degraded: boolean; icon?: ReactNode; hint: string } {
  switch (source) {
    case "lakebase":
      return { label: "Lakebase", tone: "green", degraded: false, icon: <Server size={12} aria-hidden />,
        hint: "Served from Lakebase (serving_* tables in mdt_ops)" };
    case "warehouse":
      return { label: "Warehouse", tone: "blue", degraded: false, icon: <Database size={12} aria-hidden />,
        hint: "Read live from the gold layer through the SQL warehouse" };
    case "snapshot":
      return { label: "Synthetic snapshot", tone: "amber", degraded: true, icon: <Package size={12} aria-hidden />,
        hint: "Lakebase and the warehouse are unavailable: showing the bundled synthetic snapshot (same content)" };
    case undefined:
    case "":
      return { label: "Connecting…", tone: "neutral", degraded: false, hint: "Waiting for the first response" };
    default:
      return { label: source, tone: "neutral", degraded: false, hint: `Data source: ${source}` };
  }
}

const TONE: Record<SourceTone, string> = {
  green: "border-success/40 bg-success/15 text-success",
  blue: "border-azure/40 bg-azure/15 text-azure",
  amber: "border-warning/45 bg-warning/15 text-warning",
  neutral: "border-border bg-muted text-muted-foreground",
};

function Pill({ source, asOf, notes, testId }: { source?: string; asOf?: string; notes?: string[]; testId?: string }) {
  const m = sourceMeta(source);
  const title = [m.hint, asOf ? `as of ${fmtDate(asOf)}` : "", ...(notes ?? [])].filter(Boolean).join("\n");
  return (
    <span data-testid={testId} data-source={source ?? ""} data-tone={m.tone} aria-label={`Data source: ${m.label}`} title={title}
      className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-ui-xs font-semibold", TONE[m.tone])}>
      {m.icon}
      {m.label}
    </span>
  );
}

/** The tier reads would use, from GET /api/health: Lakebase if it answers, else the warehouse, else the snapshot. */
export function tierFromHealth(h: unknown): string | undefined {
  const t = asObject(asObject(h).tiers);
  const ok = (k: string) => asObject(t[k]).ok === true;
  if (ok("lakebase")) return "lakebase";
  if (ok("warehouse")) return "warehouse";
  if (ok("snapshot")) return "snapshot";
  return undefined;
}

/**
 * Navbar pill: the lowest read tier of the current page (see lib/api sourceStore). On a page that reads no data (the Capability
 * Map), it shows the tier /api/health reports instead of waiting for an envelope that never comes.
 */
export default function SourcePill() {
  const s = useSourceState();
  const health = useApi<Health>(s.source ? null : "/api/health");
  const derived = s.source ? undefined : tierFromHealth(health.data);
  if (derived) {
    return <Pill source={derived} notes={["No page data read yet: tier reported by /api/health"]} testId="source-pill" />;
  }
  const counts = Object.entries(s.counts ?? {}).filter(([, n]) => n > 0);
  const tally = counts.length > 1 ? [`Lowest tier on this page; reads: ${counts.map(([k, n]) => `${n} ${sourceMeta(k).label}`).join(", ")}`] : [];
  return <Pill source={s.source} asOf={s.as_of} notes={[...tally, ...s.notes]} testId="source-pill" />;
}

/** Per-section pill for one specific response (not the global last one). Renders nothing until a source is known. */
export function SourceChip({ source, asOf, notes }: { source?: string; asOf?: string; notes?: string[] }) {
  if (!source) return null;
  return <Pill source={source} asOf={asOf} notes={notes} testId="source-chip" />;
}
