import { ChevronsLeft, ChevronsRight, X } from "lucide-react";
import { NavLink } from "react-router-dom";
import { GROUPS, pagesIn } from "@/pages/registry";
import { cx } from "../ui";
import { SyntheticBadge } from "./Navbar";

export const SIDEBAR_KEY = "mdt.sidebar.collapsed";

function NavBody({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  return (
    <nav aria-label="Primary" className="flex h-full flex-col">
      <div className={cx("scroll-y min-h-0 flex-1 py-4", collapsed ? "px-2" : "px-3")}>
        {GROUPS.map((g) => {
          const pages = pagesIn(g);
          if (!pages.length) return null;
          return (
            <div key={g} className="mb-4" data-testid={`nav-group-${g}`}>
              {collapsed
                ? <div className="mx-auto mb-1.5 h-px w-6 bg-border" aria-hidden />
                : <div className="mb-1.5 px-2.5 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">{g}</div>}
              <ul className="space-y-0.5">
                {pages.map((p) => (
                  <li key={p.path}>
                    <NavLink to={p.path} onClick={onNavigate} title={collapsed ? p.label : undefined}
                      data-testid={`nav-${p.path.replace(/^\//, "").replace(/\//g, "-")}`}
                      className={({ isActive }) => cx(
                        "flex items-center gap-2.5 rounded-md border-l-[3px] py-[7px] text-ui-sm transition-colors",
                        collapsed ? "justify-center px-0" : "px-2.5",
                        isActive ? "border-primary bg-sidebar-active font-bold text-foreground" : "border-transparent text-sidebar-foreground hover:bg-accent hover:text-foreground",
                      )}>
                      <p.icon size={15} aria-hidden className="shrink-0" />
                      {!collapsed && <span className="truncate">{p.label}</span>}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
      {!collapsed && (
        <div className="border-t border-border px-4 py-3 text-ui-2xs text-muted-foreground" data-testid="sidebar-footer">
          <SyntheticBadge />
          <p className="mt-1.5">Fictional devices, lots, customers and patients. Every number is computed from synthetic data.</p>
        </div>
      )}
    </nav>
  );
}

/** Left sidebar (≥ md, collapsible, persisted) + overlay drawer (< md). */
export default function Sidebar({ collapsed, onToggle, mobileOpen, onCloseMobile }: {
  collapsed: boolean; onToggle: () => void; mobileOpen: boolean; onCloseMobile: () => void;
}) {
  return (
    <>
      <aside data-testid="sidebar" data-collapsed={collapsed ? "1" : "0"}
        className={cx("relative hidden shrink-0 border-r border-border bg-sidebar transition-[width] duration-300 md:block", collapsed ? "w-[60px]" : "w-[236px]")}>
        <NavBody collapsed={collapsed} />
        <button type="button" onClick={onToggle} data-testid="sidebar-toggle" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="absolute -right-3 top-4 z-10 grid h-6 w-6 place-items-center rounded-full border border-border bg-card text-muted-foreground shadow hover:text-foreground">
          {collapsed ? <ChevronsRight size={13} aria-hidden /> : <ChevronsLeft size={13} aria-hidden />}
        </button>
      </aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 md:hidden" data-testid="mobile-nav">
          <div className="absolute inset-0 bg-black/50" onClick={onCloseMobile} aria-hidden />
          <aside className="absolute inset-y-0 left-0 flex w-[264px] flex-col bg-sidebar shadow-2xl">
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <span className="text-ui-md font-bold">Device Traceability</span>
              <button type="button" aria-label="Close navigation" onClick={onCloseMobile} className="rounded-md p-1 text-muted-foreground hover:bg-accent">
                <X size={16} aria-hidden />
              </button>
            </div>
            <div className="min-h-0 flex-1"><NavBody collapsed={false} onNavigate={onCloseMobile} /></div>
          </aside>
        </div>
      )}
    </>
  );
}
