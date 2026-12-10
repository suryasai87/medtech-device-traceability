// Page registry (CONTRACT §11). A track registers only the pages it has actually built (no placeholder pages).
// `order` is the CONTRACT §11 sidebar position, so tracks can append entries in any order and the sidebar still
// reads 1 → 12. FRONTEND-PLATFORM owns entries 1, 9–12; FRONTEND-DOMAIN owns entries 2–8.
import type { LucideIcon } from "lucide-react";
import type { ComponentType, LazyExoticComponent } from "react";
import { lazy as lazyDomain } from "react"; // FRONTEND-DOMAIN
import { BrainCircuit, Gauge, GitFork, RadioTower, ScanBarcode, ShieldAlert, Siren } from "lucide-react"; // FRONTEND-DOMAIN page icons
import { lazy } from "react"; // FRONTEND-PLATFORM
import { Database, ListChecks, ShieldCheck, UserCog, Workflow } from "lucide-react"; // FRONTEND-PLATFORM page icons

export type PageGroup = "Overview" | "Traceability" | "Quality Intelligence" | "Recall" | "Data Platform";
export const GROUPS: readonly PageGroup[] = ["Overview", "Traceability", "Quality Intelligence", "Recall", "Data Platform"];

export interface PageDef {
  path: string;
  label: string;
  group: PageGroup;
  icon: LucideIcon;
  /** CONTRACT §11 position (1-based). */
  order: number;
  /** Longer title for error boundaries / loading states. */
  title?: string;
  element: LazyExoticComponent<ComponentType>;
}

export const DEFAULT_PATH = "/how-it-works";

// FRONTEND-PLATFORM pages (CONTRACT §11 entries 1, 9–12).
const PAGES_UNSORTED: PageDef[] = [
  { path: "/how-it-works", label: "How It Works", title: "How It Works", group: "Overview", icon: Workflow, order: 1,
    element: lazy(() => import("./platform/HowItWorks")) },
  { path: "/pipeline", label: "Pipeline & Data Quality", title: "Pipeline & Data Quality", group: "Data Platform", icon: ListChecks, order: 9,
    element: lazy(() => import("./platform/Pipeline")) },
  { path: "/governance", label: "Governance", title: "Governance", group: "Data Platform", icon: ShieldCheck, order: 10,
    element: lazy(() => import("./platform/Governance")) },
  { path: "/data-model", label: "Data Model", title: "Data Model", group: "Data Platform", icon: Database, order: 11,
    element: lazy(() => import("./platform/DataModel")) },
  { path: "/admin", label: "Admin", title: "Admin", group: "Data Platform", icon: UserCog, order: 12,
    element: lazy(() => import("./platform/Admin")) },
];

// FRONTEND-DOMAIN pages (CONTRACT §11 entries 2–8), each registered once built.
const DOMAIN_PAGES: PageDef[] = [
  { path: "/command-center", label: "Quality Command Center", title: "Quality Command Center", group: "Overview", icon: Gauge, order: 2,
    element: lazyDomain(() => import("./command-center")) },
  { path: "/trace", label: "Device Trace", title: "Device Trace", group: "Traceability", icon: ScanBarcode, order: 3,
    element: lazyDomain(() => import("./trace")) },
  { path: "/genealogy", label: "Lot Genealogy", title: "Lot Genealogy", group: "Traceability", icon: GitFork, order: 4,
    element: lazyDomain(() => import("./genealogy")) },
  { path: "/signals", label: "Quality Signals", title: "Quality Signals", group: "Quality Intelligence", icon: Siren, order: 5,
    element: lazyDomain(() => import("./signals")) },
  { path: "/predictive", label: "Predictive Failure", title: "Predictive Failure", group: "Quality Intelligence", icon: BrainCircuit, order: 6,
    element: lazyDomain(() => import("./predictive")) },
  { path: "/telemetry", label: "Live Telemetry", title: "Live Telemetry", group: "Quality Intelligence", icon: RadioTower, order: 7,
    element: lazyDomain(() => import("./telemetry")) },
  { path: "/recall", label: "Recall Impact", title: "Recall Impact", group: "Recall", icon: ShieldAlert, order: 8,
    element: lazyDomain(() => import("./recall")) },
];

export const PAGES: PageDef[] = [...PAGES_UNSORTED, ...DOMAIN_PAGES].sort((a, b) => a.order - b.order);

export function pagesIn(group: PageGroup): PageDef[] {
  return PAGES.filter((p) => p.group === group);
}

export function pageFor(pathname: string): PageDef | undefined {
  return PAGES.find((p) => pathname === p.path || pathname.startsWith(`${p.path}/`));
}
