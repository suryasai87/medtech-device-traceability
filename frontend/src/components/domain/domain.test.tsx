import { configure, fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "@/App";
import { ApiError } from "@/lib/api";
import { PAGES } from "@/pages/registry";
import { baseRoutes, env, overview, recall } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import {
  BarList, ChartCard, ClassificationChip, CountryTable, DataBadges, Drawer, EntityChip, ErrorCard, GdprChip, KpiTile, RiskBandChip,
  ScopeGapChip, SimpleTable, StatusBars, asShare, chartColors, countPairs, daysBetween, entityHref, errorHint, fmtDay, fmtMonth, fmtMs,
  fmtShare, fmtTs, labelOf, parseDrivers, sameText, shortToken, splitList, statusPairs, useWrite, worstSource,
} from "./index";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

describe("domain formatting + data helpers", () => {
  it("formats days, months, shares, ms and labels without NaN", () => {
    expect(fmtDay("2026-08-27")).toBe("Aug 27, 2026");
    expect(fmtDay(null)).toBe("—");
    expect(fmtMonth("2026-11-01")).toBe("Nov 2026");
    expect(fmtTs("2026-12-07T18:00:00Z")).toBe("Dec 7, 2026, 18:00 UTC");
    expect(fmtShare(0.973)).toBe("97.3%");
    expect(fmtShare(97.3)).toBe("97.3%");
    expect(asShare(64)).toBeCloseTo(0.64);
    expect(fmtMs(38.4)).toBe("38 ms");
    expect(fmtMs(4.25)).toBe("4.3 ms");
    expect(fmtMs(1250)).toBe("1.25 s");
    expect(fmtMs(undefined)).toBe("—");
    expect(labelOf("MISSED_BY_QMS")).toBe("Missed by QMS");
    expect(labelOf("BATTERY_SAG")).toBe("Battery sag");
    expect(daysBetween("2026-08-27", "2026-10-19")).toBe(53);
    expect(shortToken("pt_5c1e9a7b3f2d4e8a9b0c")).toBe("pt_5c1…9b0c");
  });

  it("lists, count pairs, drivers, tier ranking, email match", () => {
    expect(splitList("FL-1, FL-2,,FL-3")).toEqual(["FL-1", "FL-2", "FL-3"]);
    expect(countPairs({ IN_DC: 3, SHIPPED: "4" }, [], [])).toEqual([["IN_DC", 3], ["SHIPPED", 4]]);
    expect(countPairs([{ lifecycle_status: "INSTALLED", units: 9 }], ["lifecycle_status"], ["units"])).toEqual([["INSTALLED", 9]]);
    expect(statusPairs({ INSTALLED: 2, IN_DC: 1 }).map(([k]) => k)).toEqual(["IN_DC", "INSTALLED"]);
    expect(parseDrivers('[{"feature":"battery_v_min_slope_28d","value":-0.05,"direction":"up"}]')[0].feature).toBe("battery_v_min_slope_28d");
    expect(parseDrivers("not json")).toEqual([]);
    expect(worstSource([{ data: 1, source: "lakebase" }, { data: 1, source: "snapshot", notes: ["degraded"] }, undefined])).toMatchObject({ source: "snapshot", notes: ["degraded"] });
    expect(sameText(" A@B.com", "a@b.com")).toBe(true);
    expect(sameText("", "")).toBe(false);
    expect(entityHref("serial", "IP400-1")).toBe("/trace?serial=IP400-1");
    expect(entityHref("lot", "CL-24117")).toBe("/genealogy?lot=CL-24117");
    expect(entityHref("capa", "CAPA-1")).toBeNull();
  });

  it("chart palette: fixed product slots per theme (colour follows the entity)", () => {
    const d = chartColors("dark");
    const l = chartColors("light");
    expect(d.product("IP400")).toBe(d.series[0]);
    expect(d.product("SS60")).toBe(d.series[5]);
    expect(d.product("UNKNOWN")).toBe(d.series[7]);
    expect(l.product("IP400")).not.toBe(d.product("IP400"));
  });

  it("plain-word 409s: two-person rule, stale scope, already recorded", () => {
    expect(errorHint(new ApiError(409, "approver must differ from the creator", "/x", "two_person_rule")).title).toMatch(/Two-person rule/);
    expect(errorHint(new ApiError(409, "self-approval is not allowed", "/x")).title).toMatch(/Two-person rule/);
    expect(errorHint(new ApiError(409, "scope_hash mismatch", "/x")).title).toBe("The recall scope changed since you reviewed it");
    expect(errorHint(new ApiError(409, "alert already triaged", "/x")).title).toBe("Already recorded");
    expect(errorHint(new ApiError(503, "down", "/x")).title).toBe("Operational store unavailable");
    expect(errorHint(new ApiError(403, "no", "/x")).title).toBe("Not allowed");
  });
});

describe("domain components", () => {
  it("chips pair colour with an icon + label and tolerate unknown values", () => {
    renderWithProviders(<>
      <ClassificationChip value="FIRMWARE_RELATED" />
      <ScopeGapChip value="MISSED_BY_QMS" />
      <RiskBandChip value="high" />
      <RiskBandChip value="WEIRD_BAND" />
      <RiskBandChip value={null} />
      <GdprChip on />
      <GdprChip on={false} />
    </>);
    expect(screen.getByTestId("classification-chip")).toHaveTextContent("Firmware-related");
    expect(screen.getByTestId("scope-gap-chip")).toHaveTextContent("Missed by QMS scope");
    const bands = screen.getAllByTestId("risk-chip");
    expect(bands).toHaveLength(2);
    expect(bands[0]).toHaveTextContent("High risk");
    expect(bands[1]).toHaveTextContent("Weird band");
    expect(screen.getAllByTestId("gdpr-chip")).toHaveLength(1);
  });

  it("chart card: skeleton, error, empty, content + source chip; data badges carry the synthetic badge", () => {
    const { rerender } = renderWithProviders(<ChartCard title="T" loading empty><div>chart</div></ChartCard>);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    rerender(<ChartCard title="T" error={new ApiError(500, "boom", "/x")} empty><div>chart</div></ChartCard>);
    expect(screen.getByTestId("error-card")).toHaveTextContent("boom");
    rerender(<ChartCard title="T" empty emptyTitle="Nothing here"><div>chart</div></ChartCard>);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    rerender(<ChartCard title="T" empty={false} error={new Error("reload failed")} envelopes={[{ data: [], source: "lakebase" }, { data: [], source: "warehouse" }]}><div>chart</div></ChartCard>);
    expect(screen.getByText("chart")).toBeInTheDocument();
    expect(screen.getByTestId("source-chip")).toHaveAttribute("data-source", "warehouse");
    rerender(<DataBadges envelopes={[{ data: [], source: "snapshot" }]} />);
    expect(screen.getByTestId("data-badges")).toHaveTextContent("Synthetic data");
    expect(screen.getByTestId("source-chip")).toHaveAttribute("data-source", "snapshot");
  });

  it("KPI tile, error card statuses, entity chips (patient = token, no link)", () => {
    renderWithProviders(<>
      <KpiTile label="Units in market" value="47.8K" sub="shipped" testId="k" />
      <ErrorCard error={new ApiError(409, "approver must differ from the creator", "/x", "two_person_rule")} testId="e409" />
      <EntityChip type="serial" id="IP400-260143-0042" />
      <EntityChip type="patient" id="pt_5c1e9a7b3f2d4e8a9b0c" />
    </>);
    expect(screen.getByTestId("k")).toHaveTextContent("47.8K");
    expect(screen.getByTestId("e409")).toHaveAttribute("data-status", "409");
    expect(screen.getByTestId("e409")).toHaveTextContent("second reviewer");
    const chips = screen.getAllByTestId("entity-chip");
    expect(chips[0]).toHaveAttribute("href", "/trace?serial=IP400-260143-0042");
    expect(chips[1].tagName).toBe("SPAN");
    expect(chips[1]).toHaveTextContent("pt_5c1…9b0c");
  });

  it("status bars, bar list, country table (GDPR marker) and the simple table", () => {
    renderWithProviders(<>
      <StatusBars byStatus={recall.detail.by_status} />
      <BarList testId="bl" items={[{ key: "SEAL-LEAK", value: 39, display: "39 · cum 48%" }]} />
      <CountryTable byCountry={recall.detail.by_country} />
      <SimpleTable rows={overview.suppliers} caption="s" rowKey={(r) => String(r.supplier_id)} max={2} cols={[{ key: "n", header: "Name", render: (r) => String(r.supplier_name) }]} />
    </>);
    expect(screen.getByTestId("by-status-INSTALLED")).toHaveTextContent("1,480");
    expect(screen.getByTestId("bl-SEAL-LEAK")).toHaveTextContent("39 · cum 48%");
    expect(screen.getByTestId("by-country-GB")).toHaveTextContent("UK");
    expect(screen.getByTestId("by-country-GB")).toHaveTextContent("GDPR");
    expect(screen.getByTestId("by-country-US")).not.toHaveTextContent("GDPR");
    expect(screen.getByText("Showing 2 of 5 rows.")).toBeInTheDocument();
  });

  it("drawer closes on Escape; useWrite toasts the server detail with a plain-word title", async () => {
    let closed = false;
    function Probe() {
      const w = useWrite();
      return <button type="button" onClick={() => void w.run(() => Promise.reject(new ApiError(503, "Lakebase pool exhausted", "/x")), "ok")}>write</button>;
    }
    renderWithProviders(<><Drawer open onClose={() => { closed = true; }} title="Inv"><p>body</p></Drawer><Probe /></>);
    expect(screen.getByRole("dialog", { name: "Inv" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(closed).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "write" }));
    expect(await screen.findByText("Operational store unavailable")).toBeInTheDocument();
    expect(screen.getByText(/Lakebase pool exhausted/)).toBeInTheDocument();
  });
});

describe("domain pages in the registry", () => {
  const DOMAIN = [
    ["/command-center", "Quality Command Center", "Overview", 2],
    ["/trace", "Device Trace", "Traceability", 3],
    ["/genealogy", "Lot Genealogy", "Traceability", 4],
    ["/signals", "Quality Signals", "Quality Intelligence", 5],
    ["/predictive", "Predictive Failure", "Quality Intelligence", 6],
    ["/telemetry", "Live Telemetry", "Quality Intelligence", 7],
    ["/recall", "Recall Impact", "Recall", 8],
  ] as const;

  it("registers entries 2–8 in CONTRACT §11 order and groups", () => {
    DOMAIN.forEach(([path, label, group, order]) => {
      const p = PAGES.find((x) => x.path === path);
      expect(p, path).toBeDefined();
      expect(p).toMatchObject({ label, group, order });
    });
    const orders = PAGES.map((p) => p.order);
    expect(orders).toEqual([...orders].sort((a, b) => a - b));
  });

  it.each(DOMAIN)("%s renders inside the app shell with its header and the synthetic badge", async (path, label) => {
    mockApi({ ...baseRoutes(), "GET /api/overview": env(overview.overview, "lakebase") });
    renderWithProviders(<App />, { route: path });
    expect(await screen.findByRole("heading", { level: 1, name: label }, { timeout: 5000 })).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByTestId("synthetic-badge").length).toBeGreaterThanOrEqual(1));
  });
});

describe("blastTilesFor scrapped note", () => {
  it("explains units scrapped at final test on the Units tile", async () => {
    const { blastTilesFor } = await import("./BlastRadius");
    const tiles = blastTilesFor({ units: 1801, by_status: [{ lifecycle_status: "INSTALLED", units: 1774 }, { lifecycle_status: "SCRAPPED", units: 27 }] });
    expect(tiles.find((t) => t.key === "units")?.note).toBe("incl. 27 scrapped at final test (no field action)");
    expect(blastTilesFor({ affected_units: 1774, by_status: [{ lifecycle_status: "INSTALLED", units: 1774 }] }).find((t) => t.key === "units")?.note).toBeUndefined();
  });
});
