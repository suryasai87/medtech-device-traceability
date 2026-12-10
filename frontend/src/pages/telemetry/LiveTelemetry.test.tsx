import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ADMIN, ME, baseRoutes, env, fail, telemetry } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import LiveTelemetry from "./index";
import { isFailed, isTerminal, tickFinished, triageOf } from "./model";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

function open(over: Record<string, unknown> = {}, me: Record<string, unknown> = ME, props: { refreshMs?: number; pollMs?: number } = {}) {
  const m = mockApi({
    ...baseRoutes(me),
    "GET /api/telemetry/alerts": env(telemetry.alertFeed, "lakebase"),
    "GET /api/telemetry/stream": env(telemetry.stream, "lakebase"),
    ...over,
  });
  renderWithProviders(<LiveTelemetry refreshMs={props.refreshMs ?? 60_000} pollMs={props.pollMs ?? 30} />, { route: "/telemetry" });
  return m;
}

describe("Live Telemetry — model", () => {
  it("reads the latest triage, job states and tick completion", () => {
    expect(triageOf(telemetry.alerts[2]).decision).toBe("ACKNOWLEDGE");
    expect(triageOf({ triage: { decision: "DISMISS_FALSE_POSITIVE", actor: "x@example.com" } }).actor).toBe("x@example.com");
    expect(isTerminal({ state: "RUNNING" })).toBe(false);
    expect(isTerminal({ state: "TERMINATED", result_state: "SUCCESS" })).toBe(true);
    expect(isFailed({ state: "TERMINATED", result_state: "FAILED" })).toBe(true);
    expect(tickFinished({ run_id: 2, state: "TERMINATED" }, "2", "1")).toBe(true);
    expect(tickFinished({ run_id: 1, state: "TERMINATED" }, "", "1")).toBe(false);
    expect(tickFinished({ run_id: 2, state: "RUNNING" }, "", "1")).toBe(false);
    expect(tickFinished({ run_id: 2, state: "TERMINATED" }, "", "1")).toBe(true);
  });
});

describe("Live Telemetry — page", () => {
  it("alert feed with severity chips and triage state; stream panel; no tick button for non-admins", async () => {
    const m = open();
    const feed = await screen.findByTestId("alert-feed");
    const sag = within(feed).getByTestId("alert-a1f0c9");
    expect(within(sag).getByTestId("severity-chip")).toHaveAttribute("data-value", "HIGH");
    expect(sag).toHaveTextContent("Battery sag");
    expect(sag).toHaveTextContent("10.52 / 10.80");
    const acked = within(feed).getByTestId("alert-c9e002");
    expect(within(acked).getByTestId("triage-chip")).toHaveTextContent("Acknowledged");
    expect(acked).toHaveTextContent("Customer contacted");
    // acknowledged stays open: escalate / dismiss remain, acknowledge does not
    expect(within(acked).getByRole("button", { name: /Escalate alert c9e002/ })).toBeInTheDocument();
    expect(within(acked).queryByRole("button", { name: /^Acknowledge alert/ })).toBeNull();
    const escalated = within(feed).getByTestId("alert-d4a810");
    expect(within(escalated).getByTestId("triage-chip")).toHaveTextContent("Escalated to complaint");
    expect(within(escalated).queryAllByRole("button")).toHaveLength(0);
    expect(feed.closest("section")).toHaveTextContent("3 open (1 high · 1 medium · 1 low) of 4");
    expect(await screen.findByTestId("stream-batch")).toHaveTextContent("#412");
    expect(screen.getByTestId("stream-rows")).toHaveTextContent("6,");
    expect(screen.getByTestId("stream-job")).toHaveTextContent("Terminated");
    expect(screen.getByTestId("stream-latency")).toHaveTextContent("avg 46 s");
    await waitFor(() => expect(m.calls.some((c) => c.path === "/api/me")).toBe(true));
    expect(screen.queryByTestId("tick-button")).toBeNull();
    expect(screen.queryByRole("button", { name: /Advance telemetry/ })).toBeNull();
    expect(m.calls.find((c) => c.path === "/api/telemetry/alerts")?.url).toContain("status=open");
  });

  it("filters change the alert query", async () => {
    const m = open();
    await screen.findByTestId("alert-a1f0c9");
    fireEvent.click(screen.getByRole("radio", { name: "All" }));
    fireEvent.change(screen.getByLabelText("Severity"), { target: { value: "HIGH" } });
    fireEvent.change(screen.getByLabelText("Product"), { target: { value: "IP400" } });
    await waitFor(() => expect(m.calls.some((c) => c.path === "/api/telemetry/alerts" && c.url.includes("status=all") && c.url.includes("severity=HIGH") && c.url.includes("product_code=IP400"))).toBe(true));
  });

  it("escalate posts {decision, note} to the alert's triage endpoint and refreshes the feed", async () => {
    const m = open({ "POST /api/telemetry/alerts/a1f0c9/triage": { triage_id: "t-1", alert_id: "a1f0c9", decision: "ESCALATE_COMPLAINT" } });
    await screen.findByTestId("alert-a1f0c9");
    fireEvent.click(screen.getByRole("button", { name: "Escalate alert a1f0c9 to a complaint" }));
    const dlg = await screen.findByTestId("triage-dialog");
    expect(within(dlg).getByRole("radio", { name: /Escalate to complaint/ })).toBeChecked();
    fireEvent.change(within(dlg).getByLabelText(/Note/), { target: { value: "  Runtime on battery fell below 150 min; customer reports shutdown.  " } });
    const before = m.calls.filter((c) => c.path === "/api/telemetry/alerts").length;
    fireEvent.click(screen.getByTestId("triage-submit"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST" && c.path === "/api/telemetry/alerts/a1f0c9/triage")).toBe(true));
    const post = m.calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({ decision: "ESCALATE_COMPLAINT", note: "Runtime on battery fell below 150 min; customer reports shutdown." });
    expect(await screen.findByText("Triage recorded: escalate to complaint")).toBeInTheDocument();
    await waitFor(() => expect(m.calls.filter((c) => c.path === "/api/telemetry/alerts").length).toBeGreaterThan(before));
  });

  it("an acknowledged alert's triage dialog offers only escalate / dismiss", async () => {
    open();
    await screen.findByTestId("alert-c9e002");
    fireEvent.click(screen.getByRole("button", { name: "Escalate alert c9e002 to a complaint" }));
    const dlg = await screen.findByTestId("triage-dialog");
    expect(within(dlg).queryByRole("radio", { name: /^Acknowledge/ })).toBeNull();
    expect(within(dlg).getAllByRole("radio")).toHaveLength(2);
  });

  it("dismissing requires a note; a 409 is explained in plain words", async () => {
    const m = open({ "POST /api/telemetry/alerts/b7c311/triage": { status: 409, body: { detail: "alert b7c311 is already dismissed", code: "alert_closed" } } });
    await screen.findByTestId("alert-b7c311");
    fireEvent.click(screen.getByRole("button", { name: "Dismiss alert b7c311 as a false positive" }));
    await screen.findByTestId("triage-dialog");
    fireEvent.click(screen.getByTestId("triage-submit"));
    expect(await screen.findByText("A reason is required to dismiss an alert as a false positive.")).toBeInTheDocument();
    expect(m.calls.some((c) => c.method === "POST")).toBe(false);
    fireEvent.change(screen.getByLabelText(/Note/), { target: { value: "Electrode reseated during a scheduled visit." } });
    fireEvent.click(screen.getByTestId("triage-submit"));
    const err = await screen.findByTestId("triage-error");
    expect(err).toHaveAttribute("data-status", "409");
    expect(err).toHaveTextContent("Already recorded");
    expect(err).toHaveTextContent("alert b7c311 is already dismissed");
    expect(m.calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "DISMISS_FALSE_POSITIVE", note: "Electrode reseated during a scheduled visit." });
  });

  it("admin: Advance telemetry +6 h posts the tick, polls the stream until the run finishes, then refreshes the feed", async () => {
    let streamCalls = 0;
    let ticked = false;
    const m = open({
      "POST /api/telemetry/tick": () => {
        ticked = true;
        return { job: "stream_cycle", job_id: 4471, run_id: 778900, run_page_url: "https://workspace.example.com/jobs/4471/runs/778900" };
      },
      "GET /api/telemetry/stream": () => {
        if (!ticked) return env(telemetry.stream, "lakebase");
        streamCalls += 1;
        return env(streamCalls < 3 ? telemetry.running : telemetry.finished, "lakebase");
      },
    }, ADMIN);
    const btn = await screen.findByTestId("tick-button");
    expect(btn).toHaveTextContent("Advance telemetry +6 h");
    await screen.findByTestId("stream-batch");
    fireEvent.click(btn);
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST" && c.path === "/api/telemetry/tick")).toBe(true));
    expect(await screen.findByTestId("tick-status")).toHaveTextContent(/Stream cycle running \(run 778900\)/);
    await waitFor(() => expect(screen.getByTestId("tick-status")).toHaveTextContent("Telemetry advanced 6 h: run 778900 finished, batch 413 processed 6,012 events"), { timeout: 4000 });
    expect(screen.getByTestId("stream-batch")).toHaveTextContent("#413");
    expect(screen.getByRole("link", { name: /Open the job run/ })).toHaveAttribute("href", "https://workspace.example.com/jobs/4471/runs/778900");
    const alertReads = m.calls.filter((c) => c.path === "/api/telemetry/alerts").length;
    expect(alertReads).toBeGreaterThanOrEqual(2);
  });

  it("empty and failing reads", async () => {
    open({ "GET /api/telemetry/alerts": env({ alerts: [], counts: { total: 0, open: 0 } }, "lakebase"), "GET /api/telemetry/stream": fail });
    expect(await screen.findByText("No open alerts for this filter")).toBeInTheDocument();
    expect(await screen.findByTestId("error-card")).toHaveTextContent("upstream query failed");
  });
});
