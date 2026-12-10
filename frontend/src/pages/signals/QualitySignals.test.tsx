import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { baseRoutes, env, fail, signals } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import QualitySignals from "./index";
import { firstViolation, pareto, serverLead, sortCatalog, spcLead, spcPoints } from "./model";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

function routes(over: Record<string, unknown> = {}) {
  return {
    ...baseRoutes(),
    "GET /api/signals/spc/catalog": env(signals.catalog, "lakebase"),
    "GET /api/signals/spc": env(signals.spcPayload, "lakebase"),
    "GET /api/signals/complaints": env(signals.complaintSignals, "lakebase"),
    "GET /api/signals/complaints/series": env(signals.complaintSeries, "lakebase"),
    "GET /api/signals/ncr-pareto": env(signals.ncrPayload, "lakebase"),
    "GET /api/signals/suppliers": env(signals.suppliers, "warehouse"),
    ...over,
  };
}

function open(over: Record<string, unknown> = {}, route = "/signals") {
  const m = mockApi(routes(over));
  renderWithProviders(<QualitySignals />, { route });
  return m;
}

describe("Quality Signals — model", () => {
  it("S2: the seal-temperature series is the default; SPC leads the LEAK-SEAL complaint signal by 7 weeks", () => {
    expect(sortCatalog(signals.catalog)[0].parameter).toBe("seal_temp_c");
    const pts = spcPoints(signals.spcPoints);
    expect(firstViolation(signals.spcPoints, pts)).toBe(signals.FIRST_VIOLATION);
    const lead = spcLead("PP20", signals.FIRST_VIOLATION, signals.complaintSignals);
    expect(lead?.signal.failure_mode_code).toBe("LEAK-SEAL");
    expect(lead?.days).toBe(53);
    expect(lead?.weeks).toBe(7);
    expect(spcLead("PP20", "2026-12-01", signals.complaintSignals)).toBeUndefined();
    // the server's lead wins when the payload carries one (one computation path); null = the server found none
    expect(serverLead(signals.spcPayload, "PP20")?.weeks).toBe(7);
    expect(serverLead({ ...signals.spcPayload, lead: null }, "PP20")).toBeNull();
    expect(serverLead(signals.spcPoints, "PP20")).toBeUndefined();
  });

  it("Pareto sorts by NCR count with a cumulative share ending at 100 %", () => {
    const p = pareto(signals.ncrPareto);
    expect(p[0].defect).toBe("SEAL-LEAK");
    expect(p[p.length - 1].cumShare).toBeCloseTo(1);
    expect(p.map((b) => b.ncrs)).toEqual([...p.map((b) => b.ncrs)].sort((a, b) => b - a));
  });
});

describe("Quality Signals — page", () => {
  it("control chart with violation markers, first-violation rule and the SPC lead-time callout", async () => {
    window.history.replaceState(null, "", "/signals?shot=1");
    const m = open();
    const callout = await screen.findByTestId("spc-lead-callout");
    expect(callout).toHaveTextContent("SPC flagged on Aug 27, 2026 — 7 weeks before the complaint signal");
    expect(callout).toHaveTextContent("PP20 · LEAK-SEAL");
    expect(callout).toHaveTextContent("suspected");
    const expected = signals.spcPoints.filter((p) => p.rule_any).length;
    await waitFor(() => expect(screen.getAllByTestId("spc-violation")).toHaveLength(expected));
    expect(screen.getAllByTestId("spc-violation")[0]).toHaveAttribute("data-date", signals.FIRST_VIOLATION);
    expect(screen.getByTestId("spc-chart").textContent).toContain("first violation");
    expect(screen.getByTestId("spc-chart").textContent).toContain("USL 188.0");
    const spcCall = m.calls.find((c) => c.path === "/api/signals/spc");
    expect(spcCall?.url).toContain("plant_id=PLT-IE1");
    expect(spcCall?.url).toContain("line_id=IE1-L2");
    expect(spcCall?.url).toContain("parameter=seal_temp_c");
  });

  it("complaint signal table: classification chips, observed vs expected, top lots / firmware; row → weekly series", async () => {
    const m = open();
    const t = await screen.findByTestId("signals-table");
    const cm7 = within(t).getByTestId("signal-CM7-FW-FALSE-ALARM");
    expect(within(cm7).getByTestId("classification-chip")).toHaveAttribute("data-value", "FIRMWARE_RELATED");
    expect(cm7).toHaveTextContent("3.8.0");
    const pp = within(t).getByTestId("signal-PP20-LEAK-SEAL");
    expect(within(pp).getByTestId("classification-chip")).toHaveTextContent("Lot-related");
    expect(pp).toHaveTextContent("6 / 0.9");
    expect(within(t).getByTestId("signal-TK9-LOOSENING")).toHaveTextContent("Diffuse");
    expect(within(t).getByTestId("signal-SS60-MISFIRE")).toHaveTextContent("below threshold");
    fireEvent.click(pp);
    await waitFor(() => expect(screen.getByTestId("signal-series").closest("section")).toHaveTextContent("PP20 · LEAK-SEAL"));
    await waitFor(() => expect(m.calls.some((c) => c.path === "/api/signals/complaints/series" && c.url.includes("failure_mode_code=LEAK-SEAL"))).toBe(true));
  });

  it("NCR Pareto defaults to the SPC series' plant + product and refetches on a filter change; suppliers render", async () => {
    const m = open();
    const p = await screen.findByTestId("pareto");
    const seal = signals.ncrPareto.filter((r) => r.defect_code === "SEAL-LEAK").reduce((a, r) => a + r.ncr_count, 0);
    expect(within(p).getByTestId("pareto-SEAL-LEAK")).toHaveTextContent(`${seal} · cum`);
    await waitFor(() => expect(m.calls.some((c) => c.path === "/api/signals/ncr-pareto" && c.url.includes("plant_id=PLT-IE1") && c.url.includes("product_code=PP20"))).toBe(true));
    fireEvent.change(screen.getByLabelText("NCR product"), { target: { value: "all" } });
    await waitFor(() => expect(m.calls.some((c) => c.path === "/api/signals/ncr-pareto" && !c.url.includes("product_code"))).toBe(true));
    expect(within(screen.getByTestId("supplier-SUP-ALTI")).getByTestId("tier-chip")).toHaveAttribute("data-value", "HIGH");
    expect(screen.getByTestId("supplier-SUP-ALTI")).toHaveTextContent("Alpine Titanium");
  });

  it("when the server reports no later complaint signal, the callout says so", async () => {
    open({ "GET /api/signals/spc": env({ ...signals.spcPayload, lead: null }, "lakebase") });
    expect(await screen.findByTestId("spc-lead-callout")).toHaveTextContent("SPC flagged on Aug 27, 2026 — no later complaint signal for PP20 yet");
  });

  it("empty reads render empty states", async () => {
    open({
      "GET /api/signals/spc/catalog": env([], "lakebase"), "GET /api/signals/complaints": env([], "lakebase"),
      "GET /api/signals/ncr-pareto": env({ pareto: [], monthly: [], filters: {} }, "lakebase"), "GET /api/signals/suppliers": env([], "lakebase"),
    });
    await waitFor(() => expect(screen.getAllByTestId("empty-state").length).toBeGreaterThanOrEqual(4));
    expect(screen.queryByTestId("spc-lead-callout")).toBeNull();
  });

  it("failing reads render error cards", async () => {
    open({ "GET /api/signals/spc/catalog": fail, "GET /api/signals/complaints": fail, "GET /api/signals/ncr-pareto": fail, "GET /api/signals/suppliers": fail });
    await waitFor(() => expect(screen.getAllByTestId("error-card").length).toBeGreaterThanOrEqual(4));
  });
});
