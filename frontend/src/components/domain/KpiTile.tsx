// Stat tile (dataviz contract): sentence-case label, value (semibold sans, auto-compact, proportional figures),
// optional sub-line naming the period / basis, a tone only when the colour MEANS something (status), and an icon.
import { motion } from "framer-motion";
import type { ReactNode } from "react";
import { cx, stagger, staggerItem, tapSpring } from "@/components/ui";

export type KpiTone = "default" | "primary" | "success" | "warning" | "danger" | "teal";

const VALUE_TONE: Record<KpiTone, string> = {
  default: "", primary: "text-primary", success: "text-success", warning: "text-warning", danger: "text-destructive", teal: "text-teal",
};

export interface KpiTileProps {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: KpiTone;
  compact?: boolean;
  testId?: string;
  children?: ReactNode;
}

export function KpiTile({ label, value, sub, icon, tone = "default", compact, testId, children }: KpiTileProps) {
  return (
    <motion.div variants={staggerItem} whileHover={{ y: -2 }} transition={tapSpring} data-testid={testId ?? "kpi-tile"}
      className={cx("glass flex min-w-0 flex-col rounded-xl", compact ? "p-3" : "p-4")}>
      <div className="flex items-start gap-2 text-ui-xs font-semibold text-muted-foreground">
        {icon && <span className="mt-0.5 shrink-0">{icon}</span>}
        <span className="line-clamp-2 min-w-0 flex-1">{label}</span>
      </div>
      <div className={cx("mt-1.5 font-semibold leading-none", compact ? "text-ui-xl" : "text-ui-kpi", VALUE_TONE[tone])} data-testid="kpi-value">
        {value}
      </div>
      {sub && <div className="mt-1.5 text-ui-xs text-muted-foreground">{sub}</div>}
      {children}
    </motion.div>
  );
}

/** Responsive row of tiles with the staggered entrance. */
const ROW_COLS = { 4: "sm:grid-cols-2 xl:grid-cols-4", 5: "sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5" } as const;

export function KpiRow({ children, className, testId, cols = 5 }: { children: ReactNode; className?: string; testId?: string; cols?: 4 | 5 }) {
  return (
    <motion.div variants={stagger} initial="initial" animate="animate" data-testid={testId}
      className={cx("grid gap-3", ROW_COLS[cols], className)}>
      {children}
    </motion.div>
  );
}
