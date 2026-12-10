import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "@/App";
import { ME_USER, PIPELINE, QUARANTINE_SAMPLE } from "@/test/fixtures/platform";
import { env, mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import { lastUpdateText, latestExpectations, latestTests, layersOf, passRate, testCounts } from "./Pipeline";

function open(routes: Record<string, unknown> = {}) {
  const m = mockApi({
    "GET /api/me": ME_USER,
    "GET /api/pipeline/overview": env(PIPELINE, "warehouse"),
    "GET /api/pipeline/quarantine": env(QUARANTINE_SAMPLE, "warehouse"),
    ...routes,
  });
  renderWithProviders(<App />, { route: "/pipeline" });
  return m;
}

describe("Pipeline & Data Quality", () => {
  it("renders the header, KPIs and the medallion layers in order", async () => {
    open();
    const page = await screen.findByTestId("pipeline-page");
    expect(within(page).getByRole("heading", { level: 1, name: "Pipeline & Data Quality" })).toBeInTheDocument();
    expect(within(page).getByTestId("synthetic-badge")).toBeInTheDocument();
    const kpis = await screen.findByTestId("pipeline-kpis");
    expect(kpis).toHaveTextContent("Tables in Unity Catalog");
    expect(kpis).toHaveTextContent("445"); // 25 + 300 + 120 quarantined
    expect(screen.getByTestId("tests-kpi")).toHaveTextContent("2 PASS");
    expect(kpis).toHaveTextContent("2 pass · 1 warn · 0 fail");
    const layers = within(screen.getByTestId("pipeline-layers")).getAllByRole("listitem").map((li) => li.getAttribute("data-testid"));
    expect(layers).toEqual(["layer-bronze", "layer-silver", "layer-gold", "layer-gov"]);
    expect(screen.getByTestId("layer-bronze")).toHaveTextContent("3.35M rows");
    expect(within(page).getAllByTestId("source-chip")[0]).toHaveTextContent("Warehouse");
  });

  it("expectations show the latest update only, worst first, with a failing-only filter", async () => {
    open();
    const ex = await screen.findByTestId("expectations");
    const rows = within(ex).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("telemetry_known_serial");
    expect(rows[1]).toHaveTextContent("serial_udi_valid");
    expect(rows[1]).toHaveTextContent("25");
    fireEvent.click(within(ex).getByLabelText("Only expectations with failed records"));
    expect(within(ex).getAllByRole("row").slice(1)).toHaveLength(2);
  });

  it("selecting a quarantine rule reads a masked sample for that source table", async () => {
    const m = open();
    const btn = await screen.findByRole("button", { name: /bronze_mes_serial_assignment \(serial_udi_valid\)/ });
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    const sample = await screen.findByTestId("quarantine-sample");
    await waitFor(() => expect(sample).toHaveTextContent("part-0001.parquet"));
    expect(sample).toHaveTextContent("PII masked");
    expect(sample).toHaveTextContent('"operator_email":"***"');
    const call = m.calls.find((c) => c.path === "/api/pipeline/quarantine")!;
    expect(new URL(call.url, "http://x").searchParams.get("source_table")).toBe("main.mdt_bronze.bronze_mes_serial_assignment");
  });

  it("an empty quarantine sample (warehouse down) explains why", async () => {
    open({ "GET /api/pipeline/quarantine": env({ source_table: "x", rows: [] }, "snapshot", ["warehouse unavailable: the sample is live-only"]) });
    fireEvent.click(await screen.findByRole("button", { name: /bronze_iot_telemetry \(telemetry_known_serial\)/ }));
    expect(await screen.findByText("warehouse unavailable: the sample is live-only")).toBeInTheDocument();
  });

  it("tests filter by status; the inventory filters by layer and text", async () => {
    open();
    const tests = await screen.findByTestId("tests");
    expect(within(tests).getAllByRole("row").slice(1)).toHaveLength(3);
    expect(tests).not.toHaveTextContent("OLD-1");
    fireEvent.click(within(tests).getByRole("radio", { name: "Warn 1" }));
    expect(within(tests).getAllByRole("row").slice(1)).toHaveLength(1);
    expect(tests).toHaveTextContent("LAKEBASE-PARITY");
    const inv = screen.getByTestId("inventory");
    fireEvent.change(within(inv).getByLabelText("Layer"), { target: { value: "gold" } });
    expect(within(inv).getAllByRole("row").slice(1)).toHaveLength(1);
    fireEvent.change(within(inv).getByLabelText("Layer"), { target: { value: "all" } });
    fireEvent.change(within(inv).getByLabelText("Filter tables"), { target: { value: "telemetry" } });
    expect(within(inv).getAllByRole("row").slice(1)).toHaveLength(1);
    expect(inv).toHaveTextContent("bronze_iot_telemetry");
  });

  it("an empty payload shows the empty state with the server note; an error is retryable", async () => {
    open({ "GET /api/pipeline/overview": env({ layers: [], tables: [], expectations: [], quarantine: [], tests: [] }, "snapshot", ["pipeline has not run yet"]) });
    expect(await screen.findByText("No pipeline results yet")).toBeInTheDocument();
    expect(screen.getByText("pipeline has not run yet")).toBeInTheDocument();
  });

  it("a failing endpoint shows a retryable error", async () => {
    open({ "GET /api/pipeline/overview": { status: 503, body: { detail: "warehouse unavailable" } } });
    expect(await screen.findByText("Could not load the pipeline overview")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry/ })).toBeInTheDocument();
  });

  it("a partial payload renders what it has", async () => {
    open({ "GET /api/pipeline/overview": env({ tables: PIPELINE.tables, last_update: "2026-12-08T06:00:00Z" }, "snapshot") });
    expect(await screen.findByTestId("pipeline-layers")).toHaveTextContent("Bronze");
    expect(screen.getByText("No expectation results yet")).toBeInTheDocument();
    expect(screen.getByText("Nothing quarantined")).toBeInTheDocument();
  });

  it("helpers", () => {
    expect(layersOf({ tables: PIPELINE.tables }).map((l) => [l.layer, l.tables])).toEqual([["bronze", 1], ["silver", 1], ["gold", 1]]);
    expect(latestExpectations(PIPELINE.expectations)).toHaveLength(3);
    expect(passRate({ passed_records: 3, failed_records: 1 })).toBe(0.75);
    expect(passRate({ pass_rate: 99.5 })).toBeCloseTo(0.995);
    expect(passRate({})).toBeNull();
    expect(testCounts(latestTests(PIPELINE.tests))).toEqual({ PASS: 2, FAIL: 0, WARN: 1 });
    expect(lastUpdateText(PIPELINE.last_update, PIPELINE.pipeline).detail).toBe("pipeline completed");
    expect(lastUpdateText({ update_id: "abcdef123456", update_ts: "2026-12-08T06:00:00Z", state: "COMPLETED" }).detail).toBe("completed · update abcdef12");
  });
});
