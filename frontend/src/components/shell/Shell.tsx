import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { sourceStore } from "@/lib/api";
import { usePersistentState } from "@/lib/storage";
import Navbar from "./Navbar";
import Sidebar, { SIDEBAR_KEY } from "./Sidebar";

/** Fixed navbar + collapsible sidebar + the single scrolling <main>. */
export default function Shell({ children }: { children: ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = usePersistentState<boolean>(SIDEBAR_KEY, false);
  const mainRef = useRef<HTMLElement>(null);
  const { pathname } = useLocation();

  useEffect(() => {
    const el = mainRef.current;
    if (el && typeof el.scrollTo === "function") {
      el.scrollTo({ top: 0 });
    }
  }, [pathname]);

  // a new page starts a new tier tally for the source pill (the page's own reads resolve after this runs)
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    sourceStore.reset();
  }, [pathname]);

  return (
    // `relative` on the shell and <main>: absolutely positioned descendants (sr-only labels, popovers) are clipped by
    // them instead of growing the document, so no scrollIntoView / focus jump can slide the whole app up
    <div className="relative flex h-screen flex-col overflow-hidden bg-background text-foreground">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-card focus:px-3 focus:py-2">
        Skip to content
      </a>
      <Navbar onOpenMobile={() => setMobileOpen(true)} />
      <div className="flex min-h-0 flex-1">
        <Sidebar collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} mobileOpen={mobileOpen} onCloseMobile={() => setMobileOpen(false)} />
        <main id="main" ref={mainRef} className="scroll-y ambient relative min-w-0 flex-1 px-4 py-5 md:px-6">
          <div className="mx-auto max-w-[1560px] pb-16">{children}</div>
        </main>
      </div>
    </div>
  );
}
