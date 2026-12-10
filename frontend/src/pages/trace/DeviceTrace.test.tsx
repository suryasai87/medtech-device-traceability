import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { baseRoutes, env, fail, trace } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import DeviceTrace from "./index";
import { isUdi, kindOf, missedByQms, sagThreshold, udiSerial, upstreamTree } from "./model";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

const DEVICE = `GET /api/trace/device/${trace.SERIAL}`;

function open(routes: Record<string, unknown>, route = "/trace") {
  const m = mockApi({ ...baseRoutes(), ...routes });
  renderWithProviders(<DeviceTrace />, { route });
  return m;
}

describe("Device Trace — model", () => {
  it("detects GS1 UDI strings and extracts the serial", () => {
    expect(isUdi(trace.UDI)).toBe(true);
    expect(isUdi("010085001234001011260305172903051021ABC")).toBe(true);
    expect(isUdi("IP400-260143")).toBe(false);
    expect(isUdi("FL-VT3-26-0018")).toBe(false);
    expect(udiSerial(trace.UDI)).toBe(trace.SERIAL);
  });

  it("builds the upstream tree from closure paths (cell lot under its battery pack)", () => {
    const t = upstreamTree(trace.device.upstream, "FL-IP400-26-0143");
    expect(t.children.map((c) => c.id)).toEqual(["BP-26-0032", "HS-1102", "PCB-26-0210", "PS-3310"]);
    const bp = t.children.find((c) => c.id === "BP-26-0032");
    expect(bp?.children.map((c) => c.id)).toEqual(["CL-24117"]);
    expect(bp?.children[0].supplier).toBe("SUP-VOLT");
    expect(bp?.children[0].coa).toBe("PASS");
  });

  it("timeline kinds, sag threshold from alerts, and the QMS-missed recall link", () => {
    expect(kindOf("FINAL_TEST")).toBe("test");
    expect(kindOf("RECALL")).toBe("recall");
    expect(kindOf("TELEMETRY_ALERT")).toBe("alert");
    expect(kindOf("IMPLANT")).toBe("implant");
    expect(sagThreshold(trace.device.alerts)).toBe(10.8);
    expect(missedByQms(trace.vt3Device.recalls)).toHaveLength(1);
    expect(missedByQms(trace.device.recalls)).toHaveLength(0);
  });
});

describe("Device Trace — page", () => {
  it("idle state invites a search", async () => {
    open({});
    expect(screen.getByTestId("trace-idle")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Device Trace" })).toBeInTheDocument();
    expect(screen.getByTestId("synthetic-badge")).toBeInTheDocument();
  });

  it("lot search lists units; picking one opens the device thread", async () => {
    open({ "GET /api/trace/search": env(trace.searchLot, "lakebase"), [DEVICE]: env(trace.device, "lakebase") });
    fireEvent.change(screen.getByLabelText("Serial, GS1 UDI or lot"), { target: { value: "FL-IP400-26-0143" } });
    fireEvent.click(screen.getByRole("button", { name: "Trace" }));
    const row = await screen.findByTestId(`result-${trace.SERIAL}`);
    expect(screen.getByTestId("trace-results")).toHaveTextContent("IP400-260143-0043");
    fireEvent.click(row);
    expect(await screen.findByTestId("device-view")).toHaveAttribute("data-serial", trace.SERIAL);
    expect(screen.getByTestId("location")).toHaveTextContent(`/trace?serial=${trace.SERIAL}`);
  });

  it("an exact serial match opens the device directly", async () => {
    const m = open({ "GET /api/trace/search": env(trace.searchSerial, "lakebase"), [DEVICE]: env(trace.device, "lakebase") }, `/trace?q=${trace.SERIAL}`);
    expect(await screen.findByTestId("device-view")).toBeInTheDocument();
    expect(m.calls.some((c) => c.path === "/api/trace/search" && c.url.includes(`q=${trace.SERIAL}`))).toBe(true);
  });

  it("a pasted GS1 UDI goes straight to the device endpoint (no search)", async () => {
    const m = open({ [`GET /api/trace/device/${trace.UDI}`]: env(trace.device, "lakebase") });
    fireEvent.change(screen.getByLabelText("Serial, GS1 UDI or lot"), { target: { value: trace.UDI } });
    fireEvent.click(screen.getByRole("button", { name: "Trace" }));
    expect(await screen.findByTestId("device-view")).toBeInTheDocument();
    expect(m.calls.filter((c) => c.path === "/api/trace/search")).toHaveLength(0);
    expect(m.calls.some((c) => c.path === `/api/trace/device/${trace.UDI}`)).toBe(true);
  });

  it("device view: header, real-time lookup badge, under-recall banner, timeline, genealogy, health, complaints", async () => {
    window.history.replaceState(null, "", "/trace?shot=1");
    open({ [DEVICE]: env(trace.device, "lakebase") }, `/trace?serial=${trace.SERIAL}`);
    await screen.findByTestId("device-view");
    expect(screen.getByTestId("device-serial")).toHaveTextContent(trace.SERIAL);
    expect(screen.getByTestId("lookup-badge")).toHaveTextContent("real-time lookup · 38 ms · Lakebase");
    expect(screen.getByTestId("under-recall-banner")).toHaveTextContent("RCL-2026-007");
    expect(screen.queryByTestId("missed-scope-banner")).toBeNull();
    expect(screen.getAllByTestId("risk-chip")[0]).toHaveAttribute("data-value", "HIGH");
    // timeline oldest first: mfg … complaint … alert
    const items = within(screen.getByTestId("timeline")).getAllByRole("listitem").map((li) => li.getAttribute("data-testid"));
    expect(items[0]).toBe("timeline-mfg");
    expect(items).toContain("timeline-complaint");
    expect(items).toContain("timeline-recall");
    expect(items[items.length - 1]).toBe("timeline-alert");
    // genealogy: CL-24117 nested under BP-26-0032, supplier + CoA
    const bp = screen.getByTestId("upstream-BP-26-0032");
    const cl = within(bp).getByTestId("upstream-CL-24117");
    expect(cl).toHaveTextContent("Voltacell Energy");
    expect(within(cl).getByTestId("coa-chip")).toHaveAttribute("data-value", "PASS");
    expect(within(screen.getByTestId("upstream-HS-1102")).getByTestId("coa-chip")).toHaveAttribute("data-value", "CONCESSION");
    // health: battery voltage by default with the 10.8 V threshold, alarm days marked
    expect(screen.getByTestId("device-health").closest("section")).toHaveTextContent("battery-sag alert threshold 10.8 V");
    await waitFor(() => expect(screen.getAllByTestId("alarm-dot").length).toBe(7));
    expect(screen.getByTestId(`complaint-QC-2026-004811`)).toHaveTextContent("BATT-SHUTDOWN");
    expect(screen.getByTestId("device-alerts")).toHaveTextContent("Battery sag");
    expect(document.body.textContent).not.toMatch(/root cause confirmed/i);
  });

  it("switching the health metric relabels the chart", async () => {
    open({ [DEVICE]: env(trace.device, "lakebase") }, `/trace?serial=${trace.SERIAL}`);
    await screen.findByTestId("device-view");
    fireEvent.change(screen.getByLabelText("Health metric"), { target: { value: "runtime_on_battery_min_avg" } });
    await waitFor(() => expect(screen.getByTestId("device-health").closest("section")).toHaveTextContent("Runtime on battery (daily avg), one point per day"));
    expect(screen.getByTestId("device-health").closest("section")).not.toHaveTextContent("alert threshold");
  });

  it("a unit of the QMS-missed lot shows the scope-gap banner", async () => {
    open({ [`GET /api/trace/device/${trace.VT3_SERIAL}`]: env(trace.vt3Device, "warehouse") }, `/trace?serial=${trace.VT3_SERIAL}`);
    const banner = await screen.findByTestId("missed-scope-banner");
    expect(banner).toHaveTextContent("Missed by the QMS-declared recall scope");
    expect(banner).toHaveTextContent("FL-VT3-26-0018");
    expect(banner).toHaveTextContent("suspected scope gap");
    expect(screen.queryByTestId("under-recall-banner")).toBeNull();
    expect(screen.getByTestId("lookup-badge")).toHaveTextContent("Warehouse");
    expect(screen.getByTestId("risk-none")).toBeInTheDocument();
  });

  it("an implanted unit shows the patient only as a token", async () => {
    open({ "GET /api/trace/device/TK9-260212-0031": env(trace.implantDevice, "lakebase") }, "/trace?serial=TK9-260212-0031");
    await screen.findByTestId("device-view");
    const chip = screen.getAllByTestId("entity-chip").find((e) => e.getAttribute("data-entity") === "patient");
    expect(chip).toHaveTextContent("pt_5c1…4e8a9b0c".slice(0, 6));
    expect(chip).toHaveAttribute("title", expect.stringContaining("keyed hash"));
    expect(screen.getByTestId("device-health").closest("section")).toHaveTextContent("Not enrolled in remote monitoring");
  });

  it("an empty search renders the empty state", async () => {
    open({ "GET /api/trace/search": env([], "lakebase") }, "/trace?q=zzz");
    expect(await screen.findByText("No device matches")).toBeInTheDocument();
    expect(screen.queryByTestId("device-view")).toBeNull();
  });

  it("deep-linked unknown serial renders a 404 card; a failing search renders an error card", async () => {
    open({ "GET /api/trace/device/NOPE-1": { status: 404, body: { detail: "device not found" } } }, "/trace?serial=NOPE-1");
    expect(await screen.findByText('No device found for "NOPE-1"')).toBeInTheDocument();
  });

  it("failing search shows the error card", async () => {
    open({ "GET /api/trace/search": fail }, "/trace?q=IP400");
    const card = await screen.findByTestId("error-card");
    expect(card).toHaveTextContent("upstream query failed");
  });
});
