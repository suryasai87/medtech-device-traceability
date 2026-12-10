import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { baseRoutes, env, fail, predictive } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import PredictiveFailure from "./index";
import { bandMatrix, kOf, leadBins, leadStats, metric, sortDevices } from "./model";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

function open(over: Record<string, unknown> = {}, route = "/predictive") {
  const m = mockApi({
    ...baseRoutes(),
    "GET /api/predictive/summary": env(predictive.summary, "lakebase"),
    "GET /api/predictive/devices": env(predictive.devices, "lakebase"),
    ...over,
  });
  renderWithProviders(<PredictiveFailure />, { route });
  return m;
}

describe("Predictive Failure — model", () => {
  it("metrics by kind + split, band matrix, lead bins and stats, HIGH-first ordering", () => {
    expect(metric(predictive.summary.metrics, "roc_auc").value).toBe(0.874);
    expect(metric(predictive.summary.metrics, "roc_auc", "train").value).toBe(0.912);
    expect(kOf(metric(predictive.summary.metrics, "precision_at_k").name)).toBe("100");
    const m = bandMatrix(predictive.summary.distribution);
    expect(m.map((r) => r.product)).toEqual(["IP400", "VT3", "PP20", "CM7"]);
    expect(m[0].HIGH).toBe(121);
    expect(m[0].total).toBe(2400);
    const bins = leadBins(predictive.summary.lead_time.rows);
    expect(bins.reduce((s, b) => s + b.n, 0)).toBe(predictive.summary.lead_time.rows.length);
    expect(bins[bins.length - 1].label).toBe("42+ d");
    expect(leadStats(predictive.summary.lead_time.summary, predictive.summary.lead_time.rows).median).toBe(21);
    expect(leadStats({}, predictive.summary.lead_time.rows).median).toBe(21);
    expect(sortDevices([...predictive.devices].reverse()).map((d) => d.risk_band)).toEqual(["HIGH", "HIGH", "MEDIUM"]);
  });
});

describe("Predictive Failure — page", () => {
  it("model card, importance, lead-time callout + histogram, risk matrix and the at-risk list linking to trace", async () => {
    window.history.replaceState(null, "", "/predictive?shot=1");
    const m = open();
    const card = await screen.findByTestId("model-card");
    expect(within(card).getByTestId("model-name")).toHaveTextContent("main.mdt_gold.device_failure_model");
    expect(card).toHaveTextContent("version 3");
    expect(card).toHaveTextContent("alias champion");
    expect(screen.getByTestId("metric-roc")).toHaveTextContent("0.874");
    expect(screen.getByTestId("metric-pr")).toHaveTextContent("0.412");
    expect(screen.getByTestId("metric-pk")).toHaveTextContent("precision@100");
    expect(screen.getByTestId("metric-pk")).toHaveTextContent("63%");
    expect(within(screen.getByTestId("importance-bars")).getByTestId("importance-bars-battery_v_min_slope_28d")).toHaveTextContent("0.142");
    expect(screen.getByTestId("lead-callout")).toHaveTextContent("Median: flagged 21 days before the failure complaint");
    expect(screen.getByTestId("lead-callout")).toHaveTextContent("96 failed devices");
    expect(screen.getByTestId("metric-lead")).toHaveTextContent("73% of failed devices");
    expect(screen.getByTestId("lead-s1")).toHaveTextContent("61 failed · median lead 24 days · 79% were HIGH risk");
    await waitFor(() => expect(screen.getByTestId("lead-histogram").querySelectorAll(".recharts-bar-rectangle").length).toBeGreaterThan(0));
    expect(screen.getByTestId("band-IP400")).toHaveTextContent("121");
    const row = screen.getByTestId("risk-IP400-260143-0042");
    expect(within(row).getByTestId("entity-chip")).toHaveAttribute("href", "/trace?serial=IP400-260143-0042");
    expect(within(row).getByTestId("risk-chip")).toHaveAttribute("data-value", "HIGH");
    expect(screen.getByTestId("risk-IP400-260146-0118")).toHaveTextContent("failed");
    expect(m.calls.some((c) => c.path === "/api/predictive/devices" && c.url.includes("risk_band=HIGH"))).toBe(true);
  });

  it("band and product filters refetch the device list", async () => {
    const m = open();
    await screen.findByTestId("model-card");
    fireEvent.change(screen.getByLabelText("Risk band"), { target: { value: "all" } });
    fireEvent.change(screen.getByLabelText("Product"), { target: { value: "CM7" } });
    await waitFor(() => expect(m.calls.some((c) => c.path === "/api/predictive/devices" && c.url.includes("product_code=CM7") && !c.url.includes("risk_band"))).toBe(true));
  });

  it("empty payloads render empty states", async () => {
    open({ "GET /api/predictive/summary": env({ metrics: [], importance: [], lead_time: { summary: {}, rows: [] }, distribution: [], champion: {} }, "lakebase"), "GET /api/predictive/devices": env([], "lakebase") });
    await waitFor(() => expect(screen.getAllByTestId("empty-state").length).toBeGreaterThanOrEqual(4));
    expect(screen.getByTestId("metric-roc")).toHaveTextContent("—");
  });

  it("failing reads render error cards", async () => {
    open({ "GET /api/predictive/summary": fail, "GET /api/predictive/devices": fail });
    await waitFor(() => expect(screen.getAllByTestId("error-card").length).toBeGreaterThanOrEqual(3));
  });
});
