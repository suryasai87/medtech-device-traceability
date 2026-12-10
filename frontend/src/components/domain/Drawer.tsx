// Right-hand slide-over drawer (portal): Escape / backdrop closes it, focus moves into it on open, a gentle spring
// settle per the motion grammar. Used for record detail (e.g. a recall investigation) next to the list it came from.
import { AnimatePresence, motion } from "framer-motion";
import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

export function Drawer({ open, onClose, title, subtitle, children, footer, testId }: {
  open: boolean; onClose: () => void; title: ReactNode; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode; testId?: string;
}) {
  const titleId = useId();
  const closeBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      // a dialog opened on top of the drawer handles its own Escape first
      if (e.key === "Escape" && document.querySelectorAll('[role="dialog"][aria-modal="true"]').length <= 1) onClose();
    };
    window.addEventListener("keydown", onKey);
    const t = setTimeout(() => closeBtn.current?.focus(), 0);
    return () => {
      window.removeEventListener("keydown", onKey);
      clearTimeout(t);
    };
  }, [open, onClose]);
  if (typeof document === "undefined") return null;
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-40" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
          <div className="absolute inset-0 bg-black/50" onClick={onClose} aria-hidden />
          <motion.div role="dialog" aria-modal="true" aria-labelledby={titleId} data-testid={testId}
            initial={{ x: 48, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 48, opacity: 0 }}
            transition={{ type: "spring", stiffness: 260, damping: 30 }}
            className="absolute inset-y-0 right-0 flex w-full max-w-[680px] flex-col border-l border-border bg-popover text-popover-foreground shadow-2xl">
            <div className="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
              <div className="min-w-0">
                <h2 id={titleId} className="text-ui-lg font-bold">{title}</h2>
                {subtitle && <div className="mt-0.5 text-ui-xs text-muted-foreground">{subtitle}</div>}
              </div>
              <button ref={closeBtn} type="button" onClick={onClose} aria-label="Close" className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground">
                <X size={16} aria-hidden />
              </button>
            </div>
            <div className="scroll-y min-h-0 flex-1 px-4 py-3">{children}</div>
            {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-border px-4 py-3">{footer}</div>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}
