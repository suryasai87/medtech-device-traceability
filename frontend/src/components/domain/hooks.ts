// Shared hooks for domain pages: the signed-in identity (GET /api/me) and a write runner that toasts the outcome —
// success, or the server's `detail` with a plain-word explanation of the status (409s explained by errorHint).
import { useCallback, useEffect, useRef, useState } from "react";
import { useToast } from "@/components/ui/toast";
import { messageOf, useApi } from "@/lib/api";
import { asObject, str } from "@/lib/safe";
import type { Me } from "@/lib/types";
import { errorHint } from "./States";

export interface Identity { email: string; name: string; isAdmin: boolean; loaded: boolean }

/** The signed-in user (email, admin flag). Unknown until /api/me answers; a failed read means "not admin". */
export function useMe(): Identity {
  const me = useApi<Me>("/api/me");
  const m = asObject(me.data) as Me;
  return { email: str(m.email), name: str(m.display_name), isAdmin: m.is_admin === true, loaded: me.data !== undefined || !!me.error };
}

export interface WriteState {
  busy: boolean;
  error: unknown;
  /** Run a write; resolves to its result, or undefined when it failed (the error is toasted and kept in `error`). */
  run: <T>(fn: () => Promise<T>, success: string | ((r: T) => string)) => Promise<T | undefined>;
  clear: () => void;
}

export function useWrite(): WriteState {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const run = useCallback(async <T,>(fn: () => Promise<T>, success: string | ((r: T) => string)) => {
    setBusy(true);
    setError(undefined);
    try {
      const r = await fn();
      toast.push("success", typeof success === "function" ? success(r) : success);
      return r;
    } catch (e) {
      const h = errorHint(e);
      toast.push("error", h.title, [messageOf(e), h.hint].filter(Boolean).join(" — "));
      if (mounted.current) setError(e);
      return undefined;
    } finally {
      if (mounted.current) setBusy(false);
    }
  }, [toast]);
  const clear = useCallback(() => setError(undefined), []);
  return { busy, error, run, clear };
}

/** Call `fn` every `ms` while `on` (skips while the tab is hidden). */
export function useInterval(fn: () => void, ms: number, on = true) {
  const ref = useRef(fn);
  useEffect(() => {
    ref.current = fn;
  }, [fn]);
  useEffect(() => {
    if (!on || ms <= 0) return;
    const id = setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      ref.current();
    }, ms);
    return () => clearInterval(id);
  }, [ms, on]);
}
