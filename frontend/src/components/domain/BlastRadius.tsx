// Blast-radius building blocks shared by Recall Impact (a declared recall) and the recall simulator (a what-if):
// headline tiles, units by lifecycle status (HTML bar list: one hue, value at the tip) and a by-country table with
// an inline magnitude bar and the GDPR-scope marker.
import { Boxes, Building2, FileWarning, Globe2, Package, UserRound, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cx } from "@/components/ui";
import { toNum } from "@/lib/format";
import { asObject, str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { useChartColors } from "./chart";
import { GdprChip, LifecycleChip } from "./chips";
import { countPairs, flag, rowsOf } from "./data";
import { fmtInt, labelOf } from "./format";

export interface BlastTile { key: string; label: string; value: unknown; icon: LucideIcon; hint?: string; note?: string; tone?: "danger" | "default" }

export function BlastTiles({ tiles, className, testId = "blast-tiles", cols = 6 }: { tiles: BlastTile[]; className?: string; testId?: string; cols?: 3 | 6 }) {
  return (
    <ul className={cx("grid grid-cols-2 gap-2 sm:grid-cols-3", cols === 6 && "xl:grid-cols-6", className)} data-testid={testId}>
      {tiles.map((t) => {
        const Icon = t.icon;
        const n = toNum(t.value);
        return (
          <li key={t.key} className="rounded-lg border border-border bg-background/50 px-3 py-2" data-testid={`blast-${t.key}`} title={t.hint}>
            <div className="flex items-center gap-1 text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">
              <Icon size={11} aria-hidden /> <span className="truncate">{t.label}</span>
            </div>
            <div className={cx("mt-0.5 text-ui-xl font-semibold leading-tight", t.tone === "danger" && (n ?? 0) > 0 && "text-destructive")}>{fmtInt(n)}</div>
            {t.note && <div className="mt-0.5 text-ui-2xs text-muted-foreground" data-testid={`blast-${t.key}-note`}>{t.note}</div>}
          </li>
        );
      })}
    </ul>
  );
}

/** Standard tiles for a blast-radius payload (simulate response or recall summary). */
export function blastTilesFor(p: Row, extra: { finishedLots?: number } = {}): BlastTile[] {
  const units = pickNum(p, "units", "affected_units");
  // a simulation counts every unit built from the trigger lots; units scrapped at final test never left the plant,
  // so a declared recall's affected_units leaves them out — say so on the tile instead of showing two unexplained numbers
  const scrapped = statusPairs(p.by_status).find(([s]) => s === "SCRAPPED")?.[1] ?? 0;
  const countries = pickNum(p, "countries") ?? (Array.isArray(p.by_country) ? (p.by_country as unknown[]).length : undefined);
  return [
    { key: "finished_lots", label: "Finished lots", value: extra.finishedLots ?? pickNum(p, "genealogy_scope_lots"), icon: Package },
    { key: "units", label: "Units", value: units, icon: Boxes,
      note: scrapped > 0 ? `incl. ${fmtInt(scrapped)} scrapped at final test (no field action)` : undefined },
    { key: "customers", label: "Customers", value: pickNum(p, "customers"), icon: Building2 },
    { key: "countries", label: "Countries", value: countries, icon: Globe2 },
    { key: "patients", label: "Patients (tokens)", value: pickNum(p, "patients"), icon: UserRound, hint: "Implanted patients, counted by keyed-hash token only" },
    { key: "complaints", label: "Complaints", value: pickNum(p, "complaints"), icon: FileWarning, tone: "danger" },
  ];
}

function pickNum(o: Row, ...keys: string[]): number | undefined {
  for (const k of keys) {
    const n = toNum(o[k]);
    if (n !== undefined) return n;
  }
  return undefined;
}

/** Regions inside GDPR scope when a row carries only its region (CONTRACT §3: EEA + UK GDPR + Swiss FADP). */
const GDPR_REGIONS = ["EU", "UK", "CH"];

const LIFECYCLE_ORDER = ["IN_DC", "SHIPPED", "INSTALLED", "IMPLANTED", "RETURNED", "SCRAPPED"];

/** [status, units] pairs from by_status (list of rows or a count map), in lifecycle order. */
export function statusPairs(v: unknown): [string, number][] {
  const pairs = countPairs(v, ["lifecycle_status", "status", "key", "label"], ["units", "devices", "count", "n", "value"]);
  return pairs.sort((a, b) => {
    const ia = LIFECYCLE_ORDER.indexOf(a[0]);
    const ib = LIFECYCLE_ORDER.indexOf(b[0]);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
}

/** Horizontal bar list: one hue (the categories are nominal), value at the bar tip, ≤ 18 px bars. */
export function BarList({ items, testId, format = fmtInt, labelRender, color, wideLabels }: {
  items: { key: string; label?: ReactNode; value: number; hint?: string; display?: string }[]; testId?: string;
  format?: (n: number) => string; labelRender?: (key: string) => ReactNode; color?: string; wideLabels?: boolean;
}) {
  const c = useChartColors();
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="space-y-1.5" data-testid={testId}>
      {items.map((it) => (
        <li key={it.key} className={cx("grid items-center gap-2", wideLabels ? "grid-cols-[minmax(10rem,17rem)_1fr]" : "grid-cols-[minmax(7rem,10rem)_1fr]")} data-testid={testId ? `${testId}-${it.key}` : undefined} title={it.hint ?? `${it.key}: ${format(it.value)}`}>
          <span className="min-w-0 truncate text-ui-xs">{labelRender ? labelRender(it.key) : it.label ?? labelOf(it.key)}</span>
          <span className="flex min-w-0 items-center gap-2">
            <span className="h-[14px] rounded-r-[4px]" style={{ width: `${Math.max(1.5, (100 * it.value) / max)}%`, background: color ?? c.series[0] }} aria-hidden />
            <span className="num shrink-0 text-ui-xs">{it.display ?? format(it.value)}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

export function StatusBars({ byStatus, testId = "by-status" }: { byStatus: unknown; testId?: string }) {
  const pairs = statusPairs(byStatus);
  if (!pairs.length) return <p className="text-ui-sm text-muted-foreground">No units by status in this payload.</p>;
  return <BarList testId={testId} items={pairs.map(([k, v]) => ({ key: k, value: v }))} labelRender={(k) => <LifecycleChip value={k} />} />;
}

/** Country rows from by_country (list of rows or a {country: units} map). */
export function countryRows(v: unknown): Row[] {
  if (Array.isArray(v)) {
    return rowsOf(v).map((r) => ({ ...r, units: pickNum(r, "units", "devices", "count", "n", "units_in_market") ?? 0 }))
      .sort((a, b) => (toNum(b.units) ?? 0) - (toNum(a.units) ?? 0));
  }
  return countPairs(v, [], []).map(([k, n]) => ({ country_code: k, units: n })).sort((a, b) => b.units - a.units);
}

export function CountryTable({ byCountry, testId = "by-country", max = 30 }: { byCountry: unknown; testId?: string; max?: number }) {
  const rows = countryRows(byCountry);
  const c = useChartColors();
  if (!rows.length) return <p className="text-ui-sm text-muted-foreground">No units by country in this payload.</p>;
  const top = Math.max(1, ...rows.map((r) => toNum(r.units) ?? 0));
  return (
    <div className="scroll-y max-h-[340px] overflow-x-auto rounded-lg border border-border" data-testid={testId}>
      <table className="w-full border-collapse text-left text-ui-sm">
        <caption className="sr-only">Affected units by country</caption>
        <thead className="sticky top-0 bg-muted text-ui-xs uppercase tracking-wide text-muted-foreground">
          <tr>
            <th scope="col" className="px-3 py-2 font-semibold">Country</th>
            <th scope="col" className="px-3 py-2 font-semibold">Region</th>
            <th scope="col" className="px-3 py-2 text-right font-semibold">Units</th>
            <th scope="col" className="w-[30%] px-3 py-2 font-semibold"><span className="sr-only">Share</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => {
            const o = asObject(r);
            const code = str(o.country_code, str(o.country));
            const units = toNum(o.units) ?? 0;
            return (
              <tr key={`${code}-${i}`} className="border-t border-border" data-testid={`${testId}-${code}`}>
                <td className="whitespace-nowrap px-3 py-1.5">
                  <span className="num font-semibold">{code}</span>
                  {str(o.country_name) && <span className="ml-1.5 text-muted-foreground">{str(o.country_name)}</span>}
                  {(flag(o.gdpr_scope) || (o.gdpr_scope === undefined && GDPR_REGIONS.includes(str(o.region)))) && <span className="ml-1.5"><GdprChip on /></span>}
                </td>
                <td className="px-3 py-1.5 text-ui-xs text-muted-foreground">{str(o.region, "—")}</td>
                <td className="num px-3 py-1.5 text-right">{fmtInt(units)}</td>
                <td className="px-3 py-1.5" aria-hidden>
                  <span className="block h-[10px] rounded-r-[4px]" style={{ width: `${Math.max(1.5, (100 * units) / top)}%`, background: c.series[0] }} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length > max && <div className="px-3 py-2 text-ui-xs text-muted-foreground">Showing {max} of {rows.length} countries.</div>}
    </div>
  );
}
