// Chart theme for domain pages (dataviz method): a categorical palette validated with validate_palette.js against
// this app's real surfaces (dark card #0c1c2d, light card #ffffff: ALL CHECKS PASS; light slots 3–5 sit below 3:1,
// so every chart ships direct labels or a table twin), a fixed status palette, hairline axes / grid from the HSL
// tokens, and a measured-width frame so charts render deterministically (and in jsdom, where ResizeObserver is inert).
// Recharts series MUST pass isAnimationActive={chartAnim()} — headless screenshots render animated series empty.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { isStillMode } from "@/lib/renderMode";
import { useTheme } from "@/lib/theme";

/** false under ?shot=1 / ?render=1 (final state for screenshots), else true. */
export function chartAnim(): boolean {
  return !isStillMode();
}

/** Categorical slots (fixed order — never cycled). Same eight hues, stepped per mode. */
const CAT_DARK = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"];
const CAT_LIGHT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#e34948"];

/** Status palette (reserved: good / warning / serious / critical — always paired with an icon or label). */
export const STATUS = { good: "#0ca30c", warning: "#fab219", serious: "#ec835a", critical: "#d03b3b" } as const;

/** Product families in CONTRACT §3 order: colour follows the product, never its rank on screen. */
export const PRODUCT_ORDER = ["IP400", "VT3", "PP20", "CM7", "TK9", "SS60"] as const;

export interface ChartColors {
  series: string[];
  /** De-emphasis grey for context series (emphasis form). */
  muted: string;
  surface: string;
  ink: string;
  status: typeof STATUS;
  product: (code: string) => string;
}

export function chartColors(theme: "dark" | "light"): ChartColors {
  const series = theme === "light" ? CAT_LIGHT : CAT_DARK;
  return {
    series,
    muted: theme === "light" ? "#a3a29c" : "#5d6b7a",
    surface: theme === "light" ? "#ffffff" : "#0c1c2d",
    ink: theme === "light" ? "#0b0b0b" : "#ffffff",
    status: STATUS,
    product: (code: string) => {
      const i = (PRODUCT_ORDER as readonly string[]).indexOf(code);
      return i >= 0 ? series[i] : series[7];
    },
  };
}

/** Theme-aware chart colours (re-render on the light / dark toggle). */
export function useChartColors(): ChartColors {
  const { theme } = useTheme();
  return chartColors(theme);
}

export const AXIS = {
  tick: { fill: "hsl(var(--muted-foreground))", fontSize: 11 },
  stroke: "hsl(var(--border))",
  tickLine: false as const,
};

/** Solid hairline grid, one step off the surface (never dashed). */
export const GRID = { stroke: "hsl(var(--chart-grid))" };

export const TOOLTIP = {
  contentStyle: {
    background: "hsl(var(--popover))", border: "1px solid hsl(var(--border))", borderRadius: 8,
    color: "hsl(var(--popover-foreground))", fontSize: 12,
  },
  labelStyle: { color: "hsl(var(--foreground))", fontWeight: 600 },
  itemStyle: { color: "hsl(var(--foreground))" },
  cursor: { fill: "hsl(var(--accent) / 0.4)" },
};

/** Legend row: a mark beside text-token labels (rect for bars / areas, line for lines, dot for markers). */
export function Swatches({ items, className }: {
  items: { label: ReactNode; color: string; kind?: "rect" | "line" | "dash" | "dot" }[]; className?: string;
}) {
  return (
    <ul className={className ?? "flex flex-wrap gap-x-3 gap-y-1 text-ui-xs text-muted-foreground"} data-testid="legend">
      {items.map((it, i) => (
        <li key={i} className="inline-flex items-center gap-1.5">
          {it.kind === "line" || it.kind === "dash" ? (
            <svg width="16" height="8" aria-hidden><line x1="1" y1="4" x2="15" y2="4" stroke={it.color} strokeWidth="2" strokeDasharray={it.kind === "dash" ? "4 3" : undefined} strokeLinecap="round" /></svg>
          ) : it.kind === "dot" ? (
            <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: it.color }} />
          ) : (
            <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: it.color }} />
          )}
          {it.label}
        </li>
      ))}
    </ul>
  );
}

/**
 * Measured-width frame: children(width) renders a recharts chart with an explicit width. Falls back to `fallback`
 * px when the element reports no width (first paint, jsdom). Height includes the x-axis band.
 */
export function ChartFrame({ height, children, fallback = 640, testId, label }: {
  height: number; children: (width: number) => ReactNode; fallback?: number; testId?: string; label?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const w = Math.floor(el.getBoundingClientRect().width);
      if (w > 0) setWidth((prev) => (Math.abs(prev - w) > 1 ? w : prev));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const w = width > 0 ? width : fallback;
  return (
    <div ref={ref} style={{ height }} className="w-full min-w-0" data-testid={testId} role={label ? "img" : undefined} aria-label={label}>
      {children(w)}
    </div>
  );
}
