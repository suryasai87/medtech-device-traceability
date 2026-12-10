// Empty / error / skeleton states for domain pages: never a blank panel. errorHint explains write failures in plain
// words by status (400 → 503 → 403 → 409, CONTRACT §0 rule 2) and by the conflicts this app can raise (self-approval
// under the two-person rule, a recall scope that changed since review, an investigation that is already decided).
import { AlertTriangle, Inbox, Lock, PlugZap, RotateCcw, ShieldAlert, Users } from "lucide-react";
import type { ReactNode } from "react";
import { Button, Skeleton, cx } from "@/components/ui";
import { ApiError, messageOf } from "@/lib/api";

export function EmptyState({ title = "Nothing to show yet", children, icon, className, testId }: {
  title?: string; children?: ReactNode; icon?: ReactNode; className?: string; testId?: string;
}) {
  return (
    <div data-testid={testId ?? "empty-state"} className={cx("flex flex-col items-center rounded-lg border border-dashed border-border px-4 py-8 text-center", className)}>
      <span className="mb-2 text-muted-foreground">{icon ?? <Inbox size={20} aria-hidden />}</span>
      <div className="text-ui-md font-semibold">{title}</div>
      {children && <div className="mt-1 max-w-md text-ui-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

export interface ErrorHint { title: string; hint: string; icon: typeof AlertTriangle }

/** Plain-word explanation of a failed request (status + server code + detail keywords). */
export function errorHint(e: unknown): ErrorHint {
  const s = e instanceof ApiError ? e.status : 0;
  const code = (e instanceof ApiError ? e.code ?? "" : "").toLowerCase();
  const detail = (e instanceof ApiError ? e.detail : e instanceof Error ? e.message : "").toLowerCase();
  const has = (re: RegExp) => re.test(code) || re.test(detail);
  if (s === 409) {
    if (has(/two.?person|self.?approv|same.?(user|signer|person)|creator|own investigation/)) {
      return {
        title: "Two-person rule: you cannot approve your own investigation",
        hint: "The person who opened an investigation cannot also approve it. Ask a second reviewer to sign the approval (an app admin can waive the rule for the demo).",
        icon: Users,
      };
    }
    if (has(/scope|hash|stale|changed|drift/)) {
      return {
        title: "The recall scope changed since you reviewed it",
        hint: "Genealogy or device data moved after this investigation's scope snapshot was taken, so a signature would not match what you saw. Reload, review the current scope and sign again.",
        icon: ShieldAlert,
      };
    }
    if (has(/already|duplicate|exists|decided|approved|in.?progress|pending/)) {
      return { title: "Already recorded", hint: "This decision or request was already recorded. Reload to see the current state.", icon: ShieldAlert };
    }
    return { title: "Conflict with the current state", hint: "Someone changed this record in the meantime. Reload and try again.", icon: ShieldAlert };
  }
  if (s === 503) return { title: "Operational store unavailable", hint: "The governed write store (Lakebase) or a signing key is not reachable, so nothing was written.", icon: PlugZap };
  if (s === 403) return { title: "Not allowed", hint: "Your identity is not allowed to do this. Sign in, or ask an app admin.", icon: Lock };
  if (s === 400 || s === 422) return { title: "Request rejected", hint: "The server checked the request and rejected it; see the reason above.", icon: AlertTriangle };
  if (s === 404) return { title: "Not found", hint: "The record does not exist (or no longer exists).", icon: AlertTriangle };
  if (s === 0 && e instanceof ApiError) return { title: "Server unreachable", hint: "Check the connection and retry.", icon: PlugZap };
  return { title: "Something went wrong", hint: "", icon: AlertTriangle };
}

/** Error card: plain-word title + the server's detail + optional retry. `compact` for inline (form) use. */
export function ErrorCard({ error, onRetry, title, compact, testId }: {
  error: unknown; onRetry?: () => void; title?: string; compact?: boolean; testId?: string;
}) {
  const h = errorHint(error);
  const Icon = h.icon;
  const status = error instanceof ApiError ? error.status : undefined;
  const code = error instanceof ApiError ? error.code : undefined;
  return (
    <div role="alert" data-testid={testId ?? "error-card"} data-status={status ?? ""} data-code={code ?? ""}
      className={cx("rounded-lg border border-destructive/40 bg-destructive/10", compact ? "px-3 py-2" : "px-4 py-4")}>
      <div className="flex items-start gap-2">
        <Icon size={16} className="mt-0.5 shrink-0 text-destructive" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="text-ui-md font-semibold">
            {title ?? h.title}
            {status ? <span className="num ml-1.5 text-ui-xs text-muted-foreground">HTTP {status}</span> : null}
          </div>
          <div className="mt-0.5 break-words text-ui-sm">{messageOf(error)}</div>
          {h.hint && <div className="mt-0.5 text-ui-xs text-muted-foreground">{h.hint}</div>}
        </div>
        {onRetry && <Button size="sm" onClick={onRetry}><RotateCcw size={12} aria-hidden /> Retry</Button>}
      </div>
    </div>
  );
}

/** Grey placeholder block(s) while a read is in flight. */
export function SkeletonBlock({ height = 220, rows, className }: { height?: number; rows?: number; className?: string }) {
  if (rows && rows > 0) {
    return (
      <div className={cx("space-y-2", className)} role="status" aria-label="Loading">
        {Array.from({ length: rows }).map((_, i) => <Skeleton key={i} className="h-7 w-full" />)}
      </div>
    );
  }
  return <div role="status" aria-label="Loading" style={{ height }} className={cx("w-full animate-pulse rounded-lg bg-muted", className)} />;
}

/** A row of KPI-shaped skeletons. */
export function SkeletonKpis({ n = 4 }: { n?: number }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" role="status" aria-label="Loading KPIs">
      {Array.from({ length: n }).map((_, i) => <div key={i} className="h-[104px] animate-pulse rounded-xl bg-muted" />)}
    </div>
  );
}
