import { AnimatePresence, motion } from "framer-motion";
import { CircleCheck, CircleX, Info, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { cx } from "./index";

export type ToastKind = "success" | "error" | "info";
interface ToastItem { id: number; kind: ToastKind; title: string; message?: string }
interface ToastCtx { push: (kind: ToastKind, title: string, message?: string) => void }

const Ctx = createContext<ToastCtx>({ push: () => {} });

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const seq = useRef(0);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());

  const dismiss = useCallback((id: number) => {
    setItems((xs) => xs.filter((x) => x.id !== id));
    const t = timers.current.get(id);
    if (t) clearTimeout(t);
    timers.current.delete(id);
  }, []);

  const push = useCallback((kind: ToastKind, title: string, message?: string) => {
    seq.current += 1;
    const id = seq.current;
    setItems((xs) => [...xs.slice(-1), { id, kind, title, message }]);
    timers.current.set(id, setTimeout(() => dismiss(id), kind === "error" ? 8000 : 3500));
  }, [dismiss]);

  useEffect(() => {
    const map = timers.current;
    return () => {
      map.forEach((t) => clearTimeout(t));
      map.clear();
    };
  }, []);

  const value = useMemo(() => ({ push }), [push]);
  return (
    <Ctx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 left-1/2 z-[60] flex w-[min(92vw,420px)] -translate-x-1/2 flex-col gap-2" aria-live="polite">
        <AnimatePresence>
          {items.map((t) => (
            <motion.div
              key={t.id}
              role={t.kind === "error" ? "alert" : "status"}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              transition={{ type: "spring", stiffness: 500, damping: 30 }}
              className={cx(
                "pointer-events-auto flex items-start gap-2 rounded-xl border bg-popover px-3 py-2.5 shadow-xl",
                t.kind === "success" ? "border-success/50" : t.kind === "error" ? "border-destructive/50" : "border-border",
              )}
            >
              {t.kind === "success" ? <CircleCheck size={16} className="mt-0.5 text-success" aria-hidden />
                : t.kind === "error" ? <CircleX size={16} className="mt-0.5 text-destructive" aria-hidden />
                : <Info size={16} className="mt-0.5 text-info" aria-hidden />}
              <div className="min-w-0 flex-1">
                <div className="text-ui-sm font-semibold">{t.title}</div>
                {t.message && <div className="break-words text-ui-xs text-muted-foreground">{t.message}</div>}
              </div>
              <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss" className="text-muted-foreground hover:text-foreground">
                <X size={14} aria-hidden />
              </button>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </Ctx.Provider>
  );
}

export function useToast() {
  return useContext(Ctx);
}
