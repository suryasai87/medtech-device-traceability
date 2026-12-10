import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "@/App";
import { sourceStore } from "@/lib/api";
import { THEME_KEY } from "@/lib/theme";
import { DEFAULT_PATH, GROUPS, PAGES, pageFor, pagesIn } from "@/pages/registry";
import { HEALTH, ME_USER, RESOURCES } from "@/test/fixtures/platform";
import { env, mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import SourcePill, { SourceChip, sourceMeta, tierFromHealth } from "./SourcePill";
import { SIDEBAR_KEY } from "./Sidebar";

function api(extra: Record<string, unknown> = {}) {
  return mockApi({
    "GET /api/me": ME_USER,
    "GET /api/health": HEALTH,
    "GET /api/platform/resources": env(RESOURCES, "warehouse"),
    ...extra,
  });
}

describe("page registry (CONTRACT §11)", () => {
  it("lists only built pages: unique paths, CONTRACT order, known groups; the platform pages are 1 and 9–12", () => {
    const paths = PAGES.map((p) => p.path);
    expect(new Set(paths).size).toBe(paths.length);
    expect(PAGES.map((p) => p.order)).toEqual([...PAGES.map((p) => p.order)].sort((a, b) => a - b));
    for (const p of PAGES) expect(GROUPS).toContain(p.group);
    expect(PAGES[0]).toMatchObject({ path: "/how-it-works", group: "Overview", order: 1 });
    expect(pagesIn("Data Platform").map((p) => p.path)).toEqual(["/pipeline", "/governance", "/data-model", "/admin"]);
    expect(pagesIn("Data Platform").map((p) => p.order)).toEqual([9, 10, 11, 12]);
    expect(pageFor("/admin/anything")?.path).toBe("/admin");
    expect(DEFAULT_PATH).toBe("/how-it-works");
    expect(GROUPS).toEqual(["Overview", "Traceability", "Quality Intelligence", "Recall", "Data Platform"]);
  });
});

describe("shell", () => {
  it("/ redirects to /how-it-works (keeping the query); the navbar shows the product mark, badge, pill, theme toggle and user", async () => {
    api();
    renderWithProviders(<App />, { route: "/?shot=1" });
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/how-it-works?shot=1"));
    expect(screen.getByTestId("product-mark")).toHaveTextContent("Device Traceability");
    expect(screen.getByTestId("product-mark")).toHaveTextContent("MedTech · Quality Intelligence");
    expect(screen.getAllByTestId("synthetic-badge")[0]).toHaveTextContent("Synthetic data");
    expect(await screen.findByTestId("user-email")).toHaveTextContent("analyst@example.com");
    expect(screen.getByTestId("source-pill")).toBeInTheDocument();
    expect(await screen.findByTestId("how-it-works-page")).toBeInTheDocument();
  });

  it("the sidebar renders the registry groups in GROUPS order with only registered pages", () => {
    api();
    renderWithProviders(<App />, { route: "/how-it-works" });
    const groups = screen.getAllByTestId(/^nav-group-/).map((g) => g.getAttribute("data-testid")!.replace("nav-group-", ""));
    expect(groups).toEqual(GROUPS.filter((g) => pagesIn(g).length > 0));
    expect(screen.getByTestId("nav-group-Overview")).toHaveTextContent("How It Works");
    const platform = screen.getByTestId("nav-group-Data Platform");
    expect(within(platform).getAllByRole("link").map((a) => a.textContent)).toEqual(["Pipeline & Data Quality", "Governance", "Data Model", "Admin"]);
    for (const g of GROUPS) {
      const el = screen.queryByTestId(`nav-group-${g}`);
      expect(el?.querySelectorAll("a").length ?? 0).toBe(pagesIn(g).length);
    }
    expect(screen.getByTestId("nav-how-it-works")).toHaveAttribute("aria-current", "page");
  });

  it("collapse persists to localStorage and is restored on the next visit", async () => {
    api();
    const first = renderWithProviders(<App />, { route: "/how-it-works" });
    expect(screen.getByTestId("sidebar")).toHaveAttribute("data-collapsed", "0");
    fireEvent.click(screen.getByTestId("sidebar-toggle"));
    expect(screen.getByTestId("sidebar")).toHaveAttribute("data-collapsed", "1");
    expect(localStorage.getItem(SIDEBAR_KEY)).toBe("true");
    expect(screen.getByTestId("sidebar-toggle")).toHaveAccessibleName("Expand sidebar");
    expect(screen.queryByTestId("sidebar-footer")).toBeNull();
    first.unmount();
    renderWithProviders(<App />, { route: "/pipeline" });
    expect(screen.getByTestId("sidebar")).toHaveAttribute("data-collapsed", "1");
    fireEvent.click(screen.getByTestId("sidebar-toggle"));
    expect(localStorage.getItem(SIDEBAR_KEY)).toBe("false");
  });

  it("navigates from the sidebar; an unknown route goes to the default page; the mobile drawer opens and closes", async () => {
    api({ "GET /api/admins": env({ admins: [] }, "lakebase") });
    renderWithProviders(<App />, { route: "/nope" });
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/how-it-works"));
    fireEvent.click(screen.getByTestId("nav-admin"));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/admin"));
    fireEvent.click(screen.getByTestId("open-mobile-nav"));
    const drawer = screen.getByTestId("mobile-nav");
    expect(within(drawer).getByText("Governance")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Close navigation"));
    expect(screen.queryByTestId("mobile-nav")).toBeNull();
  });

  it("the theme toggle flips dark ↔ light and persists", () => {
    api();
    renderWithProviders(<App />, { route: "/how-it-works" });
    expect(document.documentElement).toHaveClass("dark");
    fireEvent.click(screen.getByTestId("theme-toggle"));
    expect(document.documentElement).toHaveClass("light");
    expect(localStorage.getItem(THEME_KEY)).toBe("light");
    expect(screen.getByTestId("theme-toggle")).toHaveAccessibleName("Switch to dark theme");
  });

  it("?chrome=0 renders the page alone: no navbar, no sidebar", async () => {
    api();
    renderWithProviders(<App />, { route: "/how-it-works?chrome=0&shot=1" });
    expect(screen.getByTestId("chromeless")).toBeInTheDocument();
    expect(screen.queryByTestId("navbar")).toBeNull();
    expect(screen.queryByTestId("sidebar")).toBeNull();
    expect(await screen.findByTestId("flow-diagram")).toHaveAttribute("data-still", "1");
  });
});

describe("source pill (CONTRACT §0 rule 2)", () => {
  it("maps tiers: green Lakebase, blue Warehouse, amber Synthetic snapshot", () => {
    expect(sourceMeta("lakebase")).toMatchObject({ label: "Lakebase", tone: "green", degraded: false });
    expect(sourceMeta("warehouse")).toMatchObject({ label: "Warehouse", tone: "blue", degraded: false });
    expect(sourceMeta("snapshot")).toMatchObject({ label: "Synthetic snapshot", tone: "amber", degraded: true });
    expect(sourceMeta(undefined).label).toBe("Connecting…");
    expect(sourceMeta("other")).toMatchObject({ label: "other", tone: "neutral" });
  });

  it("before any page read, shows the tier /api/health reports", async () => {
    mockApi({ "GET /api/health": HEALTH });
    renderWithProviders(<SourcePill />);
    await waitFor(() => expect(screen.getByTestId("source-pill")).toHaveTextContent("Warehouse"));
    expect(screen.getByTestId("source-pill").getAttribute("title")).toContain("/api/health");
    expect(tierFromHealth({ tiers: { lakebase: { ok: true } } })).toBe("lakebase");
    expect(tierFromHealth({ tiers: { snapshot: { ok: true } } })).toBe("snapshot");
    expect(tierFromHealth({})).toBeUndefined();
  });

  it("shows the LOWEST tier of the page's reads whatever order they finish in, with the tally; reset starts over", () => {
    renderWithProviders(<SourcePill />);
    const pill = screen.getByTestId("source-pill");
    act(() => { sourceStore.set({ source: "lakebase" }); });
    expect(pill).toHaveAttribute("data-tone", "green");
    act(() => { sourceStore.set({ source: "snapshot", notes: ["warehouse unavailable"] }); });
    act(() => { sourceStore.set({ source: "lakebase" }); });
    expect(pill).toHaveAttribute("data-source", "snapshot");
    expect(pill).toHaveTextContent("Synthetic snapshot");
    expect(pill).toHaveAttribute("data-tone", "amber");
    expect(pill.getAttribute("title")).toContain("2 Lakebase, 1 Synthetic snapshot");
    expect(pill.getAttribute("title")).toContain("warehouse unavailable");
    act(() => { sourceStore.reset(); sourceStore.set({ source: "warehouse" }); });
    expect(pill).toHaveAttribute("data-source", "warehouse");
    expect(pill).toHaveAttribute("data-tone", "blue");
  });

  it("a page's reads drive the navbar pill; navigation starts a new tally", async () => {
    api({
      "GET /api/platform/resources": env(RESOURCES, "snapshot"),
      "GET /api/pipeline/overview": env({ layers: [{ layer: "bronze", tables: 1, rows: 1 }] }, "lakebase"),
    });
    renderWithProviders(<App />, { route: "/how-it-works" });
    await waitFor(() => expect(screen.getByTestId("source-pill")).toHaveAttribute("data-source", "snapshot"));
    fireEvent.click(screen.getByTestId("nav-pipeline"));
    await waitFor(() => expect(screen.getByTestId("source-pill")).toHaveAttribute("data-source", "lakebase"));
  });

  it("SourceChip renders nothing until a source is known", () => {
    const { container, rerender } = renderWithProviders(<SourceChip />);
    expect(container.querySelector("[data-testid=source-chip]")).toBeNull();
    rerender(<SourceChip source="lakebase" />);
    expect(screen.getByTestId("source-chip")).toHaveTextContent("Lakebase");
  });
});
