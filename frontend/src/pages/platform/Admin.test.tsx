import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "@/App";
import { ADMINS, AUDIT, DIRECTORY, HEALTH, JOBS, JOBS_LATEST_RUN, ME_ADMIN, ME_USER } from "@/test/fixtures/platform";
import { env, mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import { adminsOf, deletedCounts, isRevocable, jobRunsOf, knownEmails, sourceLabel } from "./Admin";

function open(me: Record<string, unknown> = ME_ADMIN, routes: Record<string, unknown> = {}) {
  const m = mockApi({
    "GET /api/me": me, "GET /api/admins": env(ADMINS, "lakebase"), "GET /api/audit": env(AUDIT, "lakebase"), "GET /api/health": HEALTH,
    "GET /api/admin/jobs": env(JOBS, "lakebase"), "GET /api/directory/workspace-users": env(DIRECTORY, "lakebase"),
    "POST /api/admins": { status: 201, body: { admin: { email: "planner@example.com" } } },
    "DELETE /api/admins/qa@example.com": { revoked: { email: "qa@example.com" } },
    ...routes,
  });
  renderWithProviders(<App />, { route: "/admin" });
  return m;
}

describe("Admin", () => {
  it("lists admins with their source; deployment admins are not removable; tiers, jobs and audit render", async () => {
    open();
    const page = await screen.findByTestId("admin-page");
    expect(within(page).getByRole("heading", { level: 1, name: "Admin" })).toBeInTheDocument();
    expect(within(page).getByTestId("synthetic-badge")).toBeInTheDocument();
    const list = await screen.findByTestId("admins");
    expect(within(list).getByTestId("admin-lead@example.com")).toHaveTextContent("deployer");
    expect(within(list).getByTestId("admin-lead@example.com")).toHaveTextContent("not removable");
    expect(within(list).queryByRole("button", { name: "Revoke lead@example.com" })).toBeNull();
    expect(within(list).getByRole("button", { name: "Revoke qa@example.com" })).toBeInTheDocument();
    expect(await screen.findByTestId("tier-lakebase")).toHaveAttribute("data-ok", "false");
    expect(screen.getByTestId("tier-lakebase")).toHaveTextContent("Lakebase unreachable");
    expect(screen.getByTestId("tier-warehouse")).toHaveAttribute("data-ok", "true");
    expect(screen.getByTestId("tier-snapshot")).toHaveTextContent("31 bundled tables");
    expect(await screen.findByText("triage.acknowledge")).toBeInTheDocument();
    expect(screen.getByText("You are an admin · deployer")).toBeInTheDocument();
  });

  it("latest job runs: state chips, duration, run links in a new tab, recent-run history, 'no runs yet' and the not-configured note", async () => {
    open();
    const jobs = await screen.findByTestId("jobs");
    await waitFor(() => expect(within(jobs).getAllByRole("row")).toHaveLength(5));
    const setup = within(jobs).getByTestId("job-Setup");
    expect(setup).toHaveTextContent("Success");
    expect(setup).toHaveTextContent("40 min");
    expect(within(setup).getByRole("link", { name: /9001/ })).toHaveAttribute("target", "_blank");
    expect(within(setup).getByRole("link", { name: /Setup/ })).toHaveAttribute("href", "https://workspace.example/jobs/101");
    expect(within(within(setup).getByTestId("job-history")).getAllByRole("listitem")).toHaveLength(2);
    expect(within(jobs).getByTestId("job-Stream cycle (+6 h telemetry)")).toHaveTextContent("Running");
    expect(within(jobs).getByTestId("job-ML retrain")).toHaveTextContent("no runs yet");
    const gdpr = within(jobs).getByTestId("job-GDPR erasure");
    expect(gdpr).toHaveTextContent("not configured");
    expect(within(gdpr).queryByRole("link")).toBeNull();
  });

  it("grant: workspace-user search suggests people, a reason is required, confirm, then POST {email, reason}", async () => {
    const m = open();
    await screen.findByTestId("admins");
    fireEvent.click(screen.getByTestId("grant-review"));
    expect(screen.getByTestId("grant-error")).toHaveTextContent("valid email");
    const email = screen.getByLabelText("Person");
    fireEvent.focus(email);
    fireEvent.change(email, { target: { value: "plan" } });
    const sugg = await screen.findByTestId("admin-suggestions", {}, { timeout: 3000 });
    await waitFor(() => expect(within(sugg).getByRole("option", { name: /Plant Planner/ })).toBeInTheDocument());
    expect(m.calls.find((c) => c.path === "/api/directory/workspace-users")!.url).toContain("q=plan");
    fireEvent.mouseDown(within(sugg).getByRole("option", { name: /Plant Planner/ }));
    expect(email).toHaveValue("planner@example.com");
    fireEvent.click(screen.getByTestId("grant-review"));
    expect(screen.getByTestId("grant-error")).toHaveTextContent("A reason is required.");
    expect(m.calls.some((c) => c.method === "POST")).toBe(false);
    fireEvent.change(screen.getByLabelText("Reason (required)"), { target: { value: "Runs the plant quality review" } });
    fireEvent.click(screen.getByTestId("grant-review"));
    const dialog = await screen.findByRole("dialog", { name: "Confirm admin grant" });
    expect(dialog).toHaveTextContent("planner@example.com");
    fireEvent.click(within(dialog).getByTestId("grant-confirm"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST" && c.path === "/api/admins")).toBe(true));
    expect(m.calls.find((c) => c.method === "POST")!.body).toEqual({ email: "planner@example.com", reason: "Runs the plant quality review" });
    expect(await screen.findByText("Admin granted")).toBeInTheDocument();
  });

  it("grant: any email works when the directory is unavailable; an existing admin cannot be granted again", async () => {
    const m = open(ME_ADMIN, { "GET /api/directory/workspace-users": { status: 404, body: { detail: "Not Found" } } });
    await screen.findByTestId("admins");
    const email = screen.getByLabelText("Person");
    fireEvent.change(email, { target: { value: "qa" } });
    await waitFor(() => expect(screen.getByTestId("admin-directory-note")).toHaveTextContent("type the full email"), { timeout: 3000 });
    fireEvent.change(email, { target: { value: "QA@example.com" } });
    fireEvent.change(screen.getByLabelText("Reason (required)"), { target: { value: "x" } });
    fireEvent.click(screen.getByTestId("grant-review"));
    expect(screen.getByTestId("grant-error")).toHaveTextContent("already an admin");
    fireEvent.change(email, { target: { value: "new.person@example.com" } });
    fireEvent.click(screen.getByTestId("grant-review"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByTestId("grant-confirm"));
    await waitFor(() => expect(m.calls.find((c) => c.method === "POST")?.body).toEqual({ email: "new.person@example.com", reason: "x" }));
  });

  it("revoke needs a reason and calls DELETE /api/admins/{email}?reason=; a 409 is reported with its detail", async () => {
    const m = open(ME_ADMIN, { "DELETE /api/admins/qa@example.com": { status: 409, body: { detail: "The last admin can't be removed." } } });
    fireEvent.click(await screen.findByRole("button", { name: "Revoke qa@example.com" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByTestId("revoke-confirm"));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("A reason is required.");
    fireEvent.change(within(dialog).getByLabelText("Reason (required)"), { target: { value: "left the team" } });
    fireEvent.click(within(dialog).getByTestId("revoke-confirm"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "DELETE")).toBe(true));
    expect(m.calls.find((c) => c.method === "DELETE")!.url).toContain("reason=left+the+team");
    expect(await screen.findByText("Could not revoke (HTTP 409)")).toBeInTheDocument();
    expect(screen.getByText("The last admin can't be removed.")).toBeInTheDocument();
  });

  it("store down: grants are disabled with the store note", async () => {
    open(ME_ADMIN, { "GET /api/admins": env({ ...ADMINS, can_manage: false, store_note: "Lakebase unavailable: deployment admins only" }, "snapshot") });
    expect(await screen.findByText("Lakebase unavailable: deployment admins only")).toBeInTheDocument();
    expect(screen.queryByTestId("grant-form")).toBeNull();
    expect(screen.queryByRole("button", { name: "Revoke qa@example.com" })).toBeNull();
  });

  it("reset demo: reason required, confirm modal, POST {reason}, shows the deleted counts", async () => {
    const m = open(ME_ADMIN, { "POST /api/admin/reset-demo": { deleted: { alert_triage: 12, recall_investigation: 3, recall_signature: 2, gdpr_request: 1 } } });
    fireEvent.click(await screen.findByTestId("reset-open"));
    const dialog = await screen.findByRole("dialog", { name: "Reset demo state" });
    fireEvent.click(within(dialog).getByTestId("reset-confirm"));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("A reason is required.");
    expect(m.calls.some((c) => c.path === "/api/admin/reset-demo")).toBe(false);
    fireEvent.change(within(dialog).getByLabelText("Reason (required)"), { target: { value: "before the 10:00 demo" } });
    fireEvent.click(within(dialog).getByTestId("reset-confirm"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST" && c.path === "/api/admin/reset-demo")).toBe(true));
    expect(m.calls.find((c) => c.path === "/api/admin/reset-demo")!.body).toEqual({ reason: "before the 10:00 demo" });
    const res = await screen.findByTestId("reset-result");
    expect(res).toHaveTextContent("12 Alert triage");
    expect(res).toHaveTextContent("3 Recall investigation");
    expect(await screen.findByText("Demo state reset")).toBeInTheDocument();
  });

  it("reset demo: a 503 is reported with the server detail", async () => {
    open(ME_ADMIN, { "POST /api/admin/reset-demo": { status: 503, body: { detail: "Lakebase unavailable" } } });
    fireEvent.click(await screen.findByTestId("reset-open"));
    const dialog = await screen.findByRole("dialog", { name: "Reset demo state" });
    fireEvent.change(within(dialog).getByLabelText("Reason (required)"), { target: { value: "x" } });
    fireEvent.click(within(dialog).getByTestId("reset-confirm"));
    expect(await screen.findByText("Could not reset (HTTP 503)")).toBeInTheDocument();
    expect(screen.getByText("Lakebase unavailable")).toBeInTheDocument();
  });

  it("non-admins see a read-only notice and the tiers, and never call the admin endpoints", async () => {
    const m = open(ME_USER);
    expect(await screen.findByTestId("admin-readonly")).toHaveTextContent("Read-only for analyst@example.com");
    expect(await screen.findByTestId("tier-warehouse")).toBeInTheDocument();
    expect(screen.queryByTestId("reset-demo")).toBeNull();
    expect(screen.queryByTestId("jobs")).toBeNull();
    expect(m.calls.some((c) => ["/api/admins", "/api/audit", "/api/admin/jobs"].includes(c.path))).toBe(false);
  });

  it("a failing jobs endpoint is contained to its card", async () => {
    open(ME_ADMIN, { "GET /api/admin/jobs": { status: 503, body: { detail: "jobs API unavailable" } } });
    expect(await screen.findByText("Could not load the job runs")).toBeInTheDocument();
    expect(await screen.findByTestId("admins")).toBeInTheDocument();
  });

  it("helpers", () => {
    expect(isRevocable({ email: "a", source: "deployer" })).toBe(false);
    expect(isRevocable({ email: "a", source: "granted" })).toBe(true);
    expect([sourceLabel({ source: "deployer" }), sourceLabel({ source: "bootstrap" }), sourceLabel({ source: "granted" })]).toEqual(["deployer", "bootstrap", "granted"]);
    expect(knownEmails(ADMINS.admins, AUDIT, "me@example.com")).toEqual(["lead@example.com", "me@example.com", "planner@example.com", "qa@example.com"]);
    expect(adminsOf([{ email: "a@example.com" }, { email: "b@example.com", revoked_at: "2026-12-01T00:00:00Z" }]).map((a) => a.email)).toEqual(["a@example.com"]);
    expect(deletedCounts({ counts: { a: 2, b: "x" } })).toEqual([["a", 2]]);
    expect(jobRunsOf({ jobs: JOBS }).map((j) => j.state)).toEqual(["SUCCESS", "RUNNING", "NO_RUNS", "NO_RUNS"]);
    const old = jobRunsOf(JOBS_LATEST_RUN)[0];
    expect(old).toMatchObject({ job: "medtech-device-traceability-gdpr-erasure", state: "FAILED", message: "request not found", durationSec: 90, runId: "9004" });
    expect(jobRunsOf(null)).toEqual([]);
  });
});
