import { AnimatePresence, motion, type Variants } from "framer-motion";
import {
  AlertTriangle, Check, Copy, LoaderCircle, RotateCcw, X,
} from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { messageOf } from "@/lib/api";
import { fmtByKey, humanize } from "@/lib/format";
import { isStillMode } from "@/lib/renderMode";
import type { Row } from "@/lib/types";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

/** Element entrance (motion grammar). Empty under ?shot=1 / ?render=1: opacity-0 entrances never finish under
 *  headless virtual time, so screenshots would capture blank cards. */
export const enter = isStillMode() ? {} : {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.4, ease: "easeOut" as const },
};
export const tapSpring = { type: "spring" as const, stiffness: 500, damping: 30 };
export const stagger = { animate: { transition: { staggerChildren: 0.06 } } };
export const staggerItem: Variants = isStillMode() ? {} : {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.4, ease: "easeOut" as const } },
};

// ── layout ──────────────────────────────────────────────────────────────────────────────────────────────────────
export function Card({ children, className, title, subtitle, actions, id }: {
  children?: ReactNode; className?: string; title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; id?: string;
}) {
  return (
    <motion.section {...enter} id={id} className={cx("glass rounded-xl p-4 shadow-sm", className)}>
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            {title && <h3 className="text-ui-md font-bold leading-tight">{title}</h3>}
            {subtitle && <p className="mt-0.5 text-ui-sm text-muted-foreground">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </motion.section>
  );
}

export function PageHeader({ title, subtitle, eyebrow, actions }: {
  title: ReactNode; subtitle?: ReactNode; eyebrow?: ReactNode; actions?: ReactNode;
}) {
  return (
    <motion.header {...enter} className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {eyebrow && <div className="mb-1 text-ui-xs font-semibold uppercase tracking-[0.14em] text-primary">{eyebrow}</div>}
        <h1 className="text-ui-2xl font-extrabold leading-tight tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-ui-base text-muted-foreground">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </motion.header>
  );
}

// ── controls ────────────────────────────────────────────────────────────────────────────────────────────────────
type BtnVariant = "primary" | "secondary" | "ghost" | "danger" | "success";
const BTN: Record<BtnVariant, string> = {
  primary: "bg-primary text-primary-foreground hover:brightness-110 shadow-sm",
  secondary: "bg-secondary text-secondary-foreground border border-border hover:bg-accent",
  ghost: "text-foreground hover:bg-accent",
  danger: "bg-destructive text-white hover:brightness-110",
  success: "bg-success text-white hover:brightness-110",
};

export function Button({ children, onClick, variant = "secondary", disabled, busy, className, type = "button", title, size = "md", ...rest }: {
  children?: ReactNode; onClick?: () => void; variant?: BtnVariant; disabled?: boolean; busy?: boolean; className?: string;
  type?: "button" | "submit"; title?: string; size?: "sm" | "md"; "aria-label"?: string; "aria-pressed"?: boolean;
  "data-testid"?: string;
}) {
  return (
    <motion.button
      whileTap={disabled || busy ? undefined : { scale: 0.97 }}
      transition={tapSpring}
      type={type}
      title={title}
      onClick={onClick}
      disabled={disabled || busy}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-lg font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "px-2.5 py-1 text-ui-xs" : "px-3.5 py-2 text-ui-sm",
        BTN[variant],
        className,
      )}
      {...rest}
    >
      {busy && <LoaderCircle size={14} className="animate-spin" aria-hidden />}
      {children}
    </motion.button>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-border bg-secondary p-0.5">
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onChange(o.value)}
            className={cx(
              "relative rounded-md px-3 py-1.5 text-ui-sm font-semibold transition-colors",
              active ? "text-primary-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {active && (
              <motion.span layoutId={`seg-${label}`} transition={tapSpring} className="absolute inset-0 rounded-md bg-primary" />
            )}
            <span className="relative">{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);
  const copy = () => {
    const finish = () => {
      setDone(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setDone(false), 1600);
    };
    try {
      const p = navigator.clipboard?.writeText(text);
      if (p && typeof p.then === "function") p.then(finish, finish);
      else finish();
    } catch {
      finish();
    }
  };
  return (
    <button type="button" onClick={copy} aria-label={label}
      className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-ui-xs font-semibold text-muted-foreground hover:text-foreground">
      {done ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
      {done ? "Copied" : label}
    </button>
  );
}

// ── chips / badges ──────────────────────────────────────────────────────────────────────────────────────────────
export type Tone = "neutral" | "primary" | "success" | "warning" | "danger" | "info" | "teal" | "lava" | "azure";
const TONE: Record<Tone, string> = {
  neutral: "bg-muted text-muted-foreground border-border",
  primary: "bg-primary/15 text-primary border-primary/30",
  success: "bg-success/15 text-success border-success/35",
  warning: "bg-warning/15 text-warning border-warning/40",
  danger: "bg-destructive/15 text-destructive border-destructive/40",
  info: "bg-info/15 text-info border-info/35",
  teal: "bg-teal/15 text-teal border-teal/35",
  lava: "bg-lava/15 text-lava border-lava/35",
  azure: "bg-azure/15 text-azure border-azure/35",
};

export function Chip({ children, tone = "neutral", className, title, icon }: {
  children: ReactNode; tone?: Tone; className?: string; title?: string; icon?: ReactNode;
}) {
  return (
    <span title={title} className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-ui-xs font-semibold", TONE[tone], className)}>
      {icon}
      {children}
    </span>
  );
}

// ── states ──────────────────────────────────────────────────────────────────────────────────────────────────────
export function Loading({ label = "Loading…", className }: { label?: string; className?: string }) {
  return (
    <div role="status" aria-live="polite" className={cx("flex items-center gap-2 py-8 text-ui-sm text-muted-foreground", className)}>
      <LoaderCircle size={16} className="animate-spin text-primary" aria-hidden /> {label}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-lg bg-muted", className)} aria-hidden />;
}

export function Empty({ title = "Nothing to show yet", children, className }: { title?: string; children?: ReactNode; className?: string }) {
  return (
    <div className={cx("rounded-lg border border-dashed border-border px-4 py-8 text-center", className)}>
      <div className="text-ui-md font-semibold">{title}</div>
      {children && <div className="mt-1 text-ui-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry, title = "Could not load this view" }: { error: unknown; onRetry?: () => void; title?: string }) {
  return (
    <div role="alert" className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-4">
      <div className="flex items-start gap-2">
        <AlertTriangle size={16} className="mt-0.5 shrink-0 text-destructive" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="text-ui-md font-semibold">{title}</div>
          <div className="mt-0.5 break-words text-ui-sm text-muted-foreground">{messageOf(error)}</div>
        </div>
        {onRetry && (
          <Button size="sm" onClick={onRetry}><RotateCcw size={12} aria-hidden /> Retry</Button>
        )}
      </div>
    </div>
  );
}

/** Standard loading / error / empty switch for one API read. */
export function Async<T>({ state, empty, children, isEmpty, loadingLabel }: {
  state: { data: T | undefined; loading: boolean; error: unknown; reload: () => void };
  empty?: ReactNode;
  isEmpty?: (d: T) => boolean;
  loadingLabel?: string;
  children: (d: T) => ReactNode;
}) {
  if (state.error && state.data === undefined) return <ErrorState error={state.error} onRetry={state.reload} />;
  if (state.data === undefined || state.data === null) {
    return state.loading ? <Loading label={loadingLabel} /> : <>{empty ?? <Empty />}</>;
  }
  if (isEmpty && isEmpty(state.data)) return <>{empty ?? <Empty />}</>;
  return <>{children(state.data)}</>;
}

// ── KPI tile ────────────────────────────────────────────────────────────────────────────────────────────────────
export function Kpi({ label, value, sub, tone, icon, children }: {
  label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: "default" | "success" | "warning" | "danger" | "primary"; icon?: ReactNode; children?: ReactNode;
}) {
  const color = tone === "success" ? "text-success" : tone === "warning" ? "text-warning" : tone === "danger" ? "text-destructive" : tone === "primary" ? "text-primary" : "";
  return (
    <motion.div variants={staggerItem} whileHover={{ y: -2 }} transition={tapSpring} className="glass rounded-xl p-4">
      <div className="flex items-start gap-2 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {icon && <span className="mt-0.5 shrink-0">{icon}</span>}
        <span className="line-clamp-2">{label}</span>
      </div>
      <div className={cx("num mt-1.5 text-ui-kpi font-medium leading-none", color)}>{value}</div>
      {sub && <div className="mt-1.5 text-ui-xs text-muted-foreground">{sub}</div>}
      {children}
    </motion.div>
  );
}

// ── modal ───────────────────────────────────────────────────────────────────────────────────────────────────────
export function Modal({ open, onClose, title, children, footer, wide }: {
  open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  const titleId = useId();
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);
  if (typeof document === "undefined") return null;
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 grid place-items-center p-4" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
          <div className="absolute inset-0 bg-black/55" onClick={onClose} aria-hidden />
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            initial={{ opacity: 0, y: 16, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8 }}
            transition={{ type: "spring", stiffness: 260, damping: 26 }}
            className={cx("relative max-h-[88vh] w-full overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-2xl", wide ? "max-w-3xl" : "max-w-xl")}
          >
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <h2 id={titleId} className="text-ui-lg font-bold">{title}</h2>
              <button type="button" onClick={onClose} aria-label="Close" className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground">
                <X size={16} aria-hidden />
              </button>
            </div>
            <div className="scroll-y max-h-[64vh] px-4 py-3">{children}</div>
            {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-border px-4 py-3">{footer}</div>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}

// ── generic table of API rows ───────────────────────────────────────────────────────────────────────────────────
export function DataTable({ rows, columns, max = 200, caption, formatters, onRowClick, rowKey, dense, labels }: {
  rows: Row[]; columns?: string[]; max?: number; caption?: string; labels?: Record<string, string>;
  formatters?: Record<string, (v: unknown, row: Row) => ReactNode>;
  onRowClick?: (row: Row) => void; rowKey?: (row: Row, i: number) => string; dense?: boolean;
}) {
  const cols = columns ?? Array.from(rows.reduce((s, r) => { Object.keys(r ?? {}).forEach((k) => s.add(k)); return s; }, new Set<string>()));
  if (!rows.length) return <Empty title="No rows" />;
  const shown = rows.slice(0, max);
  return (
    <div className="scroll-y overflow-x-auto rounded-lg border border-border">
      <table className="w-full border-collapse text-left text-ui-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead className="sticky top-0 bg-muted">
          <tr>
            {cols.map((c) => (
              <th key={c} scope="col" className="whitespace-nowrap px-3 py-2 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{labels?.[c] ?? humanize(c)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((r, i) => (
            <tr
              key={rowKey ? rowKey(r, i) : i}
              onClick={onRowClick ? () => onRowClick(r) : undefined}
              className={cx("border-t border-border", onRowClick && "cursor-pointer hover:bg-accent/60")}
            >
              {cols.map((c) => {
                const v = r?.[c];
                const f = formatters?.[c];
                const numeric = typeof v === "number";
                return (
                  <td key={c} className={cx("px-3", dense ? "py-1" : "py-2", numeric && "num whitespace-nowrap text-right")}>
                    {f ? f(v, r) : fmtByKey(c, v)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > max && <div className="px-3 py-2 text-ui-xs text-muted-foreground">Showing {max} of {rows.length} rows.</div>}
    </div>
  );
}

export function Field({ label, children, hint, htmlFor }: { label: ReactNode; children: ReactNode; hint?: ReactNode; htmlFor?: string }) {
  return (
    <div className="space-y-1">
      <label htmlFor={htmlFor} className="block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{label}</label>
      {children}
      {hint && <div className="text-ui-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}

export const inputCls = "w-full rounded-lg border border-input bg-background px-3 py-2 text-ui-sm text-foreground placeholder:text-muted-foreground focus:border-ring";
