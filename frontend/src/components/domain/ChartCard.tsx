// ChartCard: one titled card around a chart / table with the standard state switch (skeleton → error card → empty
// state → content) and a per-card source chip. DomainHeader: the page header every domain page carries — title,
// one-line purpose, the "Synthetic data" badge and the worst source tier among the page's reads (CONTRACT §0, §11).
import type { ReactNode } from "react";
import { SyntheticBadge } from "@/components/shell/Navbar";
import { SourceChip } from "@/components/shell/SourcePill";
import { Card, PageHeader, cx } from "@/components/ui";
import type { Envelope } from "@/lib/types";
import { worstSource } from "./data";
import { EmptyState, ErrorCard, SkeletonBlock } from "./States";

export interface ChartCardProps {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  /** Envelope(s) behind the card → one source chip (the most degraded tier wins). */
  envelopes?: (Envelope<unknown> | undefined)[];
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  /** Render the empty state instead of children. */
  empty?: boolean;
  emptyTitle?: string;
  emptyHint?: ReactNode;
  /** Skeleton height while loading (px). */
  height?: number;
  footer?: ReactNode;
  className?: string;
  testId?: string;
  id?: string;
  children?: ReactNode;
}

export function ChartCard({
  title, subtitle, actions, envelopes, loading, error, onRetry, empty, emptyTitle, emptyHint, height = 220,
  footer, className, testId, id, children,
}: ChartCardProps) {
  const src = worstSource(envelopes ?? []);
  const head = (
    <>
      {actions}
      <SourceChip source={src.source} asOf={src.as_of} notes={src.notes} />
    </>
  );
  // With data on screen (empty === false) a failed reload keeps the previous content instead of blanking it.
  const noData = empty ?? !children;
  let body: ReactNode;
  if (loading && noData) body = <SkeletonBlock height={height} />;
  else if (error && noData) body = <ErrorCard error={error} onRetry={onRetry} title="Could not load this view" />;
  else if (noData) body = <EmptyState title={emptyTitle ?? "No rows for this selection"}>{emptyHint}</EmptyState>;
  else body = children;
  return (
    <Card id={id} title={title} subtitle={subtitle} actions={head} className={cx("min-w-0", className)}>
      <div data-testid={testId} data-state={loading && noData ? "loading" : error && noData ? "error" : noData ? "empty" : "ready"}>{body}</div>
      {footer && <div className="mt-3 border-t border-border pt-2 text-ui-xs text-muted-foreground">{footer}</div>}
    </Card>
  );
}

/** Page-level badges: "Synthetic data" + the worst source tier among the page's reads. */
export function DataBadges({ envelopes, className }: { envelopes: (Envelope<unknown> | undefined)[]; className?: string }) {
  const src = worstSource(envelopes);
  return (
    <div className={cx("flex flex-wrap items-center gap-2", className)} data-testid="data-badges">
      <SyntheticBadge />
      <SourceChip source={src.source} asOf={src.as_of} notes={src.notes} />
    </div>
  );
}

/** Header for a domain page: eyebrow (sidebar group), title, one-line purpose, badges, optional actions. */
export function DomainHeader({ eyebrow, title, purpose, envelopes, actions }: {
  eyebrow: string; title: string; purpose: ReactNode; envelopes: (Envelope<unknown> | undefined)[]; actions?: ReactNode;
}) {
  return (
    <PageHeader eyebrow={eyebrow} title={title} subtitle={purpose}
      actions={<>{actions}<DataBadges envelopes={envelopes} /></>} />
  );
}

/** {loading, error, onRetry, empty} props for a ChartCard from one or more read states. */
export function cardState(...states: { loading: boolean; error: unknown; reload: () => void; data?: unknown }[]) {
  return {
    loading: states.some((s) => s.loading),
    error: states.find((s) => s.error)?.error,
    onRetry: () => states.forEach((s) => s.reload()),
  };
}
