import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { baseRoutes, env, fail, overview } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import CommandCenter from "./index";
import { activeSignals, openMonth, pivot, productsOf, sortRecalls } from "./model";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

function open(data: unknown = overview.overview, source = "lakebase") {
  mockApi({ ...baseRoutes(), "GET /api/overview": typeof data === "object" && data && "status" in (data as object) ? data : env(data, source) });
  renderWithProviders(<CommandCenter />, { route: "/command-center" });
}

describe("Command Center — model", () => {
  it("pivots monthly rows by product, drops the open month, orders products per CONTRACT §3", () => {
    const rows = overview.monthly;
    expect(productsOf(rows)).toEqual(["IP400", "VT3", "PP20", "CM7", "TK9", "SS60"]);
    const p = pivot(rows, "complaints_per_1k_installed", openMonth("2026-12-08T00:00:00Z"));
    expect(p.map((r) => r.month)).not.toContain("2026-12-01");
    expect(p).toHaveLength(11);
    const nov = p.find((r) => r.month === "2026-11-01");
    expect(Number(nov?.IP400)).toBeGreaterThan(Number(p[0].IP400) * 4);
    const fpy = pivot([{ month: "2026-09-01", product_code: "PP20", first_pass_yield: 95.1 }], "first_pass_yield");
    expect(fpy[0].PP20).toBeCloseTo(0.951);
  });

  it("recalls with a scope gap sort first; signals strongest first", () => {
    expect(sortRecalls([...overview.recalls].reverse())[0].recall_id).toBe("RCL-2026-007");
    expect(activeSignals(overview.signals).map((s) => s.product_code)).toEqual(["IP400", "CM7", "PP20"]);
  });
});

describe("Command Center — page", () => {
  it("renders KPIs, both trend charts, signals with classification chips, the scope-gap callout, market and suppliers", async () => {
    open();
    expect(await screen.findByTestId("cc-kpis")).toBeInTheDocument();
    expect(screen.getByTestId("kpi-units")).toHaveTextContent("47.8K");
    expect(screen.getByTestId("kpi-high-risk")).toHaveTextContent("148");
    expect(screen.getByTestId("kpi-scope-gap")).toHaveTextContent("1");
    expect(screen.getByTestId("synthetic-badge")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Quality Command Center" })).toBeInTheDocument();
    // charts render real SVG (measured-width frame) with one line per product
    await waitFor(() => expect(screen.getByTestId("cc-cpk").querySelectorAll(".recharts-line").length).toBe(6));
    expect(screen.getByTestId("cc-fpy").querySelectorAll(".recharts-line").length).toBe(6);
    const sig = screen.getByTestId("cc-signal-CM7-FW-FALSE-ALARM");
    expect(within(sig).getByTestId("classification-chip")).toHaveAttribute("data-value", "FIRMWARE_RELATED");
    expect(sig).toHaveTextContent("3.8.0");
    expect(within(screen.getByTestId("cc-signal-IP400-BATT-SHUTDOWN")).getByTestId("classification-chip")).toHaveTextContent("Lot-related");
    const gap = screen.getByTestId("cc-scope-gap");
    expect(gap).toHaveTextContent("1 lot missed by the QMS scope");
    expect(gap).toHaveAttribute("href", "/recall?recall=RCL-2026-007");
    expect(within(screen.getByTestId("cc-market-DE")).getByTestId("gdpr-chip")).toBeInTheDocument();
    expect(within(screen.getByTestId("cc-market-US")).queryByTestId("gdpr-chip")).toBeNull();
    expect(within(screen.getByTestId("cc-supplier-SUP-VOLT")).getByTestId("tier-chip")).toHaveAttribute("data-value", "HIGH");
    expect(screen.getAllByTestId("source-chip")[0]).toHaveAttribute("data-source", "lakebase");
    expect(document.body.textContent).not.toMatch(/root cause confirmed/i);
  });

  it("highlighting a product switches to the emphasis form with an end label; the table twin lists every product", async () => {
    window.history.replaceState(null, "", "/command-center?shot=1"); // still mode: series render without animation
    open();
    await screen.findByTestId("cc-kpis");
    fireEvent.change(screen.getByLabelText("Highlight product"), { target: { value: "IP400" } });
    await waitFor(() => expect(screen.getByTestId("cc-cpk-end-label")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /Show table/ }));
    const t = await screen.findByTestId("cc-trend-table");
    expect(t).toHaveTextContent("SS60 · per 1k / FPY");
    expect(t).toHaveTextContent("Nov 2026");
  });

  it("degraded tier shows the snapshot chip", async () => {
    open(overview.overview, "snapshot");
    await screen.findByTestId("cc-kpis");
    expect(screen.getAllByTestId("source-chip")[0]).toHaveAttribute("data-source", "snapshot");
  });

  it("empty payload renders empty states, never a crash", async () => {
    open({ kpis: {}, monthly: [], signals: [], recalls: [], market: [], suppliers: [] });
    await waitFor(() => expect(screen.getAllByTestId("empty-state").length).toBeGreaterThanOrEqual(5));
    expect(screen.getByTestId("kpi-units")).toHaveTextContent("—");
  });

  it("a failed read shows the error card with retry", async () => {
    open(fail);
    expect(await screen.findAllByTestId("error-card")).not.toHaveLength(0);
    expect(screen.getAllByText("upstream query failed").length).toBeGreaterThan(0);
  });
});
