import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "@/App";
import {
  GDPR_APPLY, GDPR_LOG, GDPR_REQUESTS, GOV_AUDIT, GOV_OVERVIEW, LINEAGE, LINEAGE_TRACE, ME_ADMIN, ME_USER, POLICY_BOTH, POLICY_ONE_SIDED,
} from "@/test/fixtures/platform";
import { env, mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import { accessTone, controlsOf, isMasked, personasOf, policySides } from "./Governance";
import { layoutLineage, lineageGraph } from "./lineage";

const SLOW = { timeout: 8000 };

function open(me: Record<string, unknown> = ME_ADMIN, routes: Record<string, unknown> = {}) {
  const m = mockApi({
    "GET /api/me": me,
    "GET /api/governance/overview": env(GOV_OVERVIEW, "lakebase"),
    "GET /api/governance/lineage": env(LINEAGE, "warehouse"),
    "GET /api/governance/lineage?table=main.mdt_gold.gold_device_trace": env(LINEAGE_TRACE, "snapshot"),
    "GET /api/governance/audit": env(GOV_AUDIT, "lakebase"),
    "GET /api/governance/policy-check": env(POLICY_BOTH, "warehouse"),
    "GET /api/governance/gdpr-requests": env(GDPR_REQUESTS, "lakebase"),
    "GET /api/ds/gdpr_log": env(GDPR_LOG, "lakebase"),
    "POST /api/governance/gdpr-requests": { status: 201, body: { request_id: "33333333-cccc", status: "REQUESTED" } },
    "POST /api/governance/gdpr-requests/11111111-aaaa/apply": GDPR_APPLY,
    ...routes,
  });
  renderWithProviders(<App />, { route: "/governance" });
  return m;
}

describe("Governance", () => {
  it("renders the persona × access matrix, tags / policies / grants and the controls", async () => {
    open();
    const page = await screen.findByTestId("governance-page");
    expect(within(page).getByRole("heading", { level: 1, name: "Governance" })).toBeInTheDocument();
    expect(within(page).getByTestId("synthetic-badge")).toBeInTheDocument();
    const matrix = await screen.findByTestId("access-matrix");
    const heads = within(matrix).getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(["Persona", "Device trace", "Complaints", "Contacts", "Patients"]);
    expect(within(screen.getByTestId("persona-quality")).getByText("Region filtered")).toBeInTheDocument();
    expect(screen.getByTestId("persona-quality")).toHaveTextContent("Own regions only");
    expect(screen.getByTestId("persona-privacy")).toHaveTextContent("Unmasked via PII vault");
    const tables = screen.getByTestId("gov-policy-tables");
    expect(tables).toHaveTextContent("silver_contact");
    expect(tables).toHaveTextContent("PHI_TOKEN");
    fireEvent.click(screen.getByRole("radio", { name: "Policies · 2" }));
    expect(screen.getByTestId("gov-policy-tables")).toHaveTextContent("fn_region_filter");
    fireEvent.click(screen.getByRole("radio", { name: "Grants · 2" }));
    expect(screen.getByTestId("gov-policy-tables")).toHaveTextContent("Skipped no group");
    const controls = screen.getByTestId("controls");
    expect(within(controls).getByTestId("controls-HIPAA")).toHaveTextContent("Minimum necessary");
    expect(within(controls).getByTestId("controls-GDPR")).toHaveTextContent("Right to erasure");
    expect(within(controls).getByTestId("controls-21 CFR Part 11")).toHaveTextContent("Electronic signatures");
    expect(controls).toHaveTextContent("not a claim of compliance");
  });

  it("policy check, both sides: you vs the app with the filtered region and masked values called out", async () => {
    open();
    const verdict = await screen.findByTestId("policy-verdict");
    await waitFor(() => expect(verdict).toHaveAttribute("data-mode", "both"));
    expect(verdict).toHaveTextContent("rows in EU are filtered for you");
    expect(verdict).toHaveTextContent("contact details are masked for you");
    expect(screen.getByTestId("policy-side-user")).toHaveAttribute("data-available", "true");
    expect(screen.getByTestId("policy-side-app")).toHaveTextContent("app service principal");
    expect(screen.getByTestId("policy-user-region-EU")).toHaveTextContent("0");
    expect(screen.getByTestId("policy-app-region-EU")).toHaveTextContent("640");
    expect(screen.getByTestId("policy-query")).toHaveTextContent("GROUP BY region");
    expect(screen.getAllByText("****@****")[0].closest("[data-masked]")).not.toBeNull();
  });

  it("policy check, one side: says it is one-sided and why", async () => {
    open(ME_ADMIN, { "GET /api/governance/policy-check": env(POLICY_ONE_SIDED, "warehouse") });
    const verdict = await screen.findByTestId("policy-verdict");
    await waitFor(() => expect(verdict).toHaveAttribute("data-mode", "one-sided"));
    expect(verdict).toHaveTextContent("No user token forwarded");
    expect(screen.getByTestId("policy-side-user")).toHaveAttribute("data-available", "false");
    expect(screen.getByTestId("policy-side-app")).toHaveAttribute("data-available", "true");
    expect(screen.getByTestId("policy-app-region-EU")).toHaveTextContent("640");
  });

  it("lineage: graph of upstream ← table → downstream; picking another table refetches with ?table=", async () => {
    const m = open();
    await waitFor(() => expect(screen.getByTestId("lineage-canvas")).toHaveAttribute("data-nodes", "5"), SLOW);
    expect(screen.getByTestId("lineage-canvas")).toHaveAttribute("data-edges", "4");
    await waitFor(() => expect(screen.getByTestId("lineage-node-main.mdt_gold.gold_recall_scope")).toBeInTheDocument(), SLOW);
    expect(screen.getByTestId("lineage-lists")).toHaveTextContent("Upstream (3)");
    expect(screen.getByTestId("lineage-lists")).toHaveTextContent("gold_recall_summary");
    fireEvent.change(screen.getByLabelText("Table"), { target: { value: "main.mdt_gold.gold_device_trace" } });
    await waitFor(() => expect(m.calls.some((c) => c.url.includes("table=main.mdt_gold.gold_device_trace"))).toBe(true));
    await waitFor(() => expect(screen.getByTestId("lineage-canvas")).toHaveAttribute("data-nodes", "3"), SLOW);
    expect(screen.getByText("declared graph")).toBeInTheDocument();
    expect(screen.getByText(/showing the declared pipeline graph/)).toBeInTheDocument();
  });

  it("audit: Unity Catalog and app tabs", async () => {
    open();
    const audit = await screen.findByTestId("audit");
    await waitFor(() => expect(audit).toHaveTextContent("getTable"));
    fireEvent.click(screen.getByRole("radio", { name: "App · 1" }));
    expect(screen.getByTestId("audit")).toHaveTextContent("gdpr.request");
  });

  it("GDPR, admin: create needs a reason and POSTs the request; apply confirms then POSTs to /apply", async () => {
    const m = open();
    const form = await screen.findByTestId("gdpr-create");
    fireEvent.change(within(form).getByLabelText("Contact id (Salesforce)"), { target: { value: "003DEMOERASE0009" } });
    fireEvent.click(within(form).getByTestId("gdpr-create-submit"));
    expect(screen.getByTestId("gdpr-error")).toHaveTextContent("A reason is required.");
    expect(m.calls.some((c) => c.method === "POST")).toBe(false);
    fireEvent.change(within(form).getByLabelText("Reason (required)"), { target: { value: "Subject asked via DPO" } });
    fireEvent.click(within(form).getByTestId("gdpr-create-submit"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST" && c.path === "/api/governance/gdpr-requests")).toBe(true));
    expect(m.calls.find((c) => c.method === "POST")!.body).toEqual({ subject_type: "CONTACT", subject_id: "003DEMOERASE0009", request_type: "ERASURE", reason: "Subject asked via DPO" });
    expect(await screen.findByText("Erasure request recorded")).toBeInTheDocument();
    // apply only on the REQUESTED request (APPLIED and FAILED cannot be applied again)
    expect(screen.queryByTestId("gdpr-apply-22222222-bbbb")).toBeNull();
    expect(screen.queryByTestId("gdpr-apply-33333333-dddd")).toBeNull();
    expect(screen.getByRole("link", { name: "4242" })).toHaveAttribute("target", "_blank");
    fireEvent.click(screen.getByTestId("gdpr-apply-11111111-aaaa"));
    const dialog = await screen.findByRole("dialog", { name: "Apply GDPR erasure" });
    fireEvent.click(within(dialog).getByTestId("gdpr-apply-confirm"));
    await waitFor(() => expect(m.calls.some((c) => c.path === "/api/governance/gdpr-requests/11111111-aaaa/apply")).toBe(true));
    expect(await screen.findByText("Erasure job started")).toBeInTheDocument();
    expect(screen.getByText("run 5151")).toBeInTheDocument();
    expect(screen.getByTestId("gdpr")).toHaveTextContent("silver_contact");
  });

  it("GDPR, admin: a 409 (request already pending) shows the server's detail", async () => {
    open(ME_ADMIN, { "POST /api/governance/gdpr-requests": { status: 409, body: { detail: "An erasure request for this subject is already pending." } } });
    const form = await screen.findByTestId("gdpr-create");
    fireEvent.change(within(form).getByLabelText("Contact id (Salesforce)"), { target: { value: "003DEMOERASE0001" } });
    fireEvent.change(within(form).getByLabelText("Reason (required)"), { target: { value: "again" } });
    fireEvent.click(within(form).getByTestId("gdpr-create-submit"));
    expect(await screen.findByText("Could not record the request (HTTP 409)")).toBeInTheDocument();
    expect(screen.getByText("An erasure request for this subject is already pending.")).toBeInTheDocument();
  });

  it("GDPR, non-admin: sees the requests and evidence but no create form and no apply buttons", async () => {
    const m = open(ME_USER);
    expect(await screen.findByTestId("gdpr-readonly")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("gdpr")).toHaveTextContent("003DEMOERASE0001"));
    expect(screen.queryByTestId("gdpr-create")).toBeNull();
    expect(screen.queryByTestId("gdpr-apply-11111111-aaaa")).toBeNull();
    expect(screen.queryByRole("button", { name: /Apply erasure/ })).toBeNull();
    expect(m.calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("every section tolerates a failing overview; other sections keep working", async () => {
    open(ME_ADMIN, { "GET /api/governance/overview": { status: 500, body: { detail: "boom" } } });
    expect((await screen.findAllByText("Could not load the governance overview")).length).toBeGreaterThan(0);
    expect(await screen.findByTestId("policy-verdict")).toBeInTheDocument();
  });

  it("helpers", () => {
    expect(personasOf(GOV_OVERVIEW.personas).areas).toEqual(["device_trace", "complaints", "contacts", "patients"]);
    expect(personasOf({ personas: [{ name: "X", access: { a: "FULL" } }], areas: ["b"] }).areas).toEqual(["b", "a"]);
    expect([accessTone("FULL"), accessTone("MASKED"), accessTone("REGION_FILTERED"), accessTone("NONE")]).toEqual(["success", "teal", "warning", "neutral"]);
    expect(controlsOf({ controls: GOV_OVERVIEW.controls }).map((c) => c.framework)).toEqual(["HIPAA", "GDPR", "21 CFR Part 11"]);
    expect(policySides({}).user).toBeNull();
    expect(policySides(POLICY_ONE_SIDED).app!.regions).toEqual([["NA", 900], ["EU", 640]]);
    expect([isMasked("****@****"), isMasked("[MASKED]"), isMasked("ana@example.com")]).toEqual([true, true, false]);
    const g = lineageGraph(LINEAGE);
    expect(g.nodes.find((n) => n.id.endsWith("silver_genealogy"))!.depth).toBe(-2);
    expect(g.edges).toContainEqual({ from: "main.mdt_silver.silver_genealogy", to: "main.mdt_gold.gold_lot_closure" });
    const t = lineageGraph(LINEAGE_TRACE);
    expect(t.nodes.map((n) => [n.label, n.depth])).toEqual([["gold_device_trace", 0], ["silver_serial", -1], ["serving_device_trace", 1]]);
    expect(layoutLineage(t).get("main.mdt_gold.gold_device_trace")!.x).toBeGreaterThan(layoutLineage(t).get("main.mdt_silver.silver_serial")!.x);
    expect(lineageGraph(null).nodes).toEqual([]);
  });
});
