import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ADMIN, CREATOR, ME, baseRoutes, env, fail, recall } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import RecallImpact from "./index";
import { asInvestigation, asSim, isCreator, missedLots, parseLots } from "./model";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

const INV_PATH = `/api/recall/investigations/${recall.INV_ID}`;

function routes(over: Record<string, unknown> = {}, me: Record<string, unknown> = ME) {
  return {
    ...baseRoutes(me),
    "GET /api/recall/list": env(recall.list, "lakebase"),
    "GET /api/recall/RCL-2026-007": env(recall.detail, "lakebase"),
    "GET /api/recall/FSN-2026-011": env({ summary: recall.list[1], scope: [], by_status: [{ lifecycle_status: "INSTALLED", units: 1050 }], by_country: [], by_customer: [], devices: [] }, "lakebase"),
    "GET /api/recall/investigations": env(recall.investigations, "lakebase"),
    [`GET ${INV_PATH}`]: env(recall.investigationDetail, "lakebase"),
    ...over,
  };
}

function open(over: Record<string, unknown> = {}, route = "/recall", me: Record<string, unknown> = ME) {
  const m = mockApi(routes(over, me));
  renderWithProviders(<RecallImpact />, { route });
  return m;
}

describe("Recall Impact — model", () => {
  it("lot parsing, missed lots, simulate + investigation shapes, two-person creator check", () => {
    expect(parseLots(" CL-24117, TI-5531\nCL-24117;BP-26-0031 ")).toEqual(["CL-24117", "TI-5531", "BP-26-0031"]);
    expect(missedLots(recall.detail.scope).map((r) => r.lot_id)).toEqual(["FL-VT3-26-0018"]);
    const s = asSim(recall.simulateCell);
    expect(s.finishedLots).toHaveLength(10);
    expect(s.computeMs).toBe(46.7);
    expect(asSim({ finished_lots: [{ lot_id: "FL-A" }], trigger_lots: "X,Y" }).triggerLots).toEqual(["X", "Y"]);
    const inv = asInvestigation(recall.investigationDetail);
    expect(inv.id).toBe(recall.INV_ID);
    expect(inv.scope.units).toBe(1812);
    expect(inv.signatures).toHaveLength(1);
    expect(isCreator(inv, "Creator@Example.com ")).toBe(true);
    expect(asInvestigation({ ...recall.investigation, signatures: [] }).title).toBe("Cell lot CL-24117 what-if");
  });
});

describe("Recall Impact — detail", () => {
  it("RCL-2026-007: the scope-gap callout names FL-VT3-26-0018; scope table, blast radius, status, countries, customers, devices", async () => {
    open();
    const callout = await screen.findByTestId("scope-gap-callout");
    expect(callout).toHaveTextContent("1 lot missed by the QMS scope");
    expect(within(callout).getByTestId("missed-FL-VT3-26-0018")).toHaveTextContent("26 units");
    expect(callout).toHaveTextContent("The QMS declared 9 lots");
    expect(callout).toHaveTextContent("reaches 10 finished lots");
    expect(callout).toHaveTextContent("suspected gap");
    expect(within(screen.getByTestId("scope-FL-VT3-26-0018")).getByTestId("scope-gap-chip")).toHaveAttribute("data-value", "MISSED_BY_QMS");
    expect(screen.getByTestId("recall-blast")).toHaveTextContent("1,812");
    expect(within(screen.getByTestId("recall-blast")).getByTestId("blast-patients")).toHaveTextContent("0");
    expect(screen.getByTestId("by-status-INSTALLED")).toHaveTextContent("1,480");
    expect(within(screen.getByTestId("by-country-DE")).getByTestId("gdpr-chip")).toBeInTheDocument();
    expect(screen.getByTestId("recall-customers")).toHaveTextContent("Klinikum Nordhafen");
    expect(screen.getByTestId("rdev-VT3-260018-0007")).toHaveTextContent("no (Genealogy)");
    expect(screen.getByTestId("list-gap")).toHaveTextContent("1 missed by QMS");
    expect(document.body.textContent).not.toMatch(/root cause confirmed/i);
  });

  it("a firmware-scoped action has no lot scope and no gap callout", async () => {
    open({}, "/recall?recall=FSN-2026-011");
    expect(await screen.findByText("No lot-level scope (firmware-scoped action)")).toBeInTheDocument();
    expect(screen.queryByTestId("scope-gap-callout")).toBeNull();
  });

  it("selecting a recall in the list loads its detail", async () => {
    const m = open();
    await screen.findByTestId("scope-gap-callout");
    fireEvent.click(screen.getByTestId("recall-row-FSN-2026-011"));
    await waitFor(() => expect(screen.getByTestId("recall-detail")).toHaveAttribute("data-recall", "FSN-2026-011"));
    expect(m.calls.some((c) => c.path === "/api/recall/FSN-2026-011")).toBe(true);
  });
});

describe("Recall Impact — simulator + investigation", () => {
  it("suggested lot → simulate posts {lot_ids} and shows the blast radius with compute_ms", async () => {
    const m = open({ "POST /api/recall/simulate": (c: { body: { lot_ids: string[] } }) => env(c.body.lot_ids.includes("TI-5531") ? recall.simulateImplant : recall.simulateCell, "lakebase") });
    await screen.findByTestId("recall-list");
    fireEvent.click(screen.getByTestId("suggest-CL-24117"));
    expect(screen.getByLabelText("Trigger lot ids")).toHaveValue("CL-24117");
    fireEvent.click(screen.getByTestId("sim-run"));
    const badge = await screen.findByTestId("compute-ms");
    expect(badge).toHaveTextContent("blast radius computed in 47 ms · Lakebase");
    expect(m.calls.find((c) => c.method === "POST" && c.path === "/api/recall/simulate")?.body).toEqual({ lot_ids: ["CL-24117"] });
    const tiles = screen.getByTestId("sim-tiles");
    expect(within(tiles).getByTestId("blast-finished_lots")).toHaveTextContent("10");
    expect(within(tiles).getByTestId("blast-units")).toHaveTextContent("1,812");
    expect(screen.getByTestId("sim-finished-lots")).toHaveTextContent("FL-VT3-26-0018");
    expect(screen.getByTestId("sim-status-INSTALLED")).toHaveTextContent("1,480");
  });

  it("TI-5531 implant what-if: patients counted, shown only as tokens", async () => {
    open({ "POST /api/recall/simulate": env(recall.simulateImplant, "warehouse") }, "/recall?simulate=TI-5531");
    const tiles = await screen.findByTestId("sim-tiles");
    expect(within(tiles).getByTestId("blast-patients")).toHaveTextContent("222");
    expect(screen.getByTestId("compute-ms")).toHaveTextContent("32 ms · Warehouse");
    const tokenChips = screen.getAllByTestId("entity-chip").filter((e) => e.getAttribute("data-entity") === "patient");
    expect(tokenChips.length).toBeGreaterThan(0);
    expect(tokenChips[0].textContent).toMatch(/^pt_5c1…/);
  });

  it("Open investigation posts title, trigger lots, hazard class and rationale, then opens the drawer", async () => {
    const m = open({
      "POST /api/recall/simulate": env(recall.simulateCell, "lakebase"),
      "POST /api/recall/investigations": { status: 201, body: recall.created },
    }, "/recall?simulate=CL-24117");
    fireEvent.click(await screen.findByTestId("open-investigation"));
    const dlg = await screen.findByTestId("inv-dialog");
    fireEvent.click(screen.getByTestId("inv-create"));
    expect(await within(dlg).findByText("A title and a rationale are required.")).toBeInTheDocument();
    fireEvent.change(within(dlg).getByLabelText(/Rationale/), { target: { value: "Battery sag on IP400 + VT3 units built from CL-24117 packs." } });
    fireEvent.click(screen.getByTestId("inv-create"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST" && c.path === "/api/recall/investigations")).toBe(true));
    expect(m.calls.find((c) => c.method === "POST" && c.path === "/api/recall/investigations")?.body).toEqual({
      title: "Recall investigation: CL-24117", trigger_lot_ids: ["CL-24117"], hazard_class: "CLASS_II",
      rationale: "Battery sag on IP400 + VT3 units built from CL-24117 packs.",
    });
    const drawer = await screen.findByTestId("inv-drawer");
    await waitFor(() => expect(within(drawer).getByTestId("scope-hash")).toHaveTextContent(recall.SCOPE_HASH));
    expect(screen.getByTestId("location")).toHaveTextContent(`inv=${recall.INV_ID}`);
  });

  it("drawer: scope snapshot, two-person rule, signature history and the notification CSV link", async () => {
    open({}, `/recall?inv=${recall.INV_ID}`);
    const drawer = await screen.findByTestId("inv-drawer");
    await within(drawer).findByTestId("inv-body");
    expect(within(drawer).getByTestId("inv-tiles")).toHaveTextContent("1,812");
    expect(within(drawer).getByTestId("inv-device-count")).toHaveTextContent("1,812 devices frozen in the snapshot");
    expect(within(drawer).getByTestId("two-person-rule")).toHaveTextContent("creator (creator@example.com)");
    expect(within(drawer).getByTestId("sig-0")).toHaveTextContent("Reviewed");
    expect(within(drawer).getByTestId("sig-0")).toHaveTextContent("two-person rule met");
    expect(within(drawer).getByTestId("seal-ok")).toHaveTextContent("seal verified");
    expect(within(drawer).getByTestId("scope-drift")).toHaveTextContent("still matches the live genealogy scope");
    expect(within(drawer).queryByTestId("rescope-open")).toBeNull();
    expect(within(drawer).getByTestId("csv-link")).toHaveAttribute("href", `${INV_PATH}/notifications.csv`);
    expect(screen.getByTestId("inv-list")).toHaveTextContent("Cell lot CL-24117 what-if");
  });
});

describe("Recall Impact — scope drift", () => {
  it("a drifted scope is flagged and re-scope posts the reason", async () => {
    const m = open({
      [`GET ${INV_PATH}`]: env(recall.driftedDetail, "lakebase"),
      [`POST ${INV_PATH}/rescope`]: { investigation: recall.investigation, devices: 1838, changed: true },
    }, `/recall?inv=${recall.INV_ID}`);
    const drawer = await screen.findByTestId("inv-drawer");
    expect(await within(drawer).findByTestId("scope-drift")).toHaveTextContent("Live data now gives a different scope (1,838 units)");
    fireEvent.click(within(drawer).getByTestId("rescope-open"));
    const dlg = await screen.findByTestId("rescope-dialog");
    fireEvent.click(screen.getByTestId("rescope-submit"));
    expect(await within(dlg).findByText("A reason is required.")).toBeInTheDocument();
    fireEvent.change(within(dlg).getByLabelText(/Reason/), { target: { value: "New VT3 lot shipped from the same packs." } });
    fireEvent.click(screen.getByTestId("rescope-submit"));
    await waitFor(() => expect(m.calls.find((c) => c.method === "POST" && c.path === `${INV_PATH}/rescope`)?.body).toEqual({ reason: "New VT3 lot shipped from the same packs." }));
    expect(await screen.findByText("Scope recomputed from current data")).toBeInTheDocument();
  });
});

describe("Recall Impact — e-signature", () => {
  async function openSign(over: Record<string, unknown> = {}, me: Record<string, unknown> = ME) {
    const m = open(over, `/recall?inv=${recall.INV_ID}`, me);
    const drawer = await screen.findByTestId("inv-drawer");
    await within(drawer).findByTestId("inv-body");
    await waitFor(() => expect(m.calls.filter((c) => c.path === "/api/me").length).toBeGreaterThan(0));
    fireEvent.click(within(drawer).getByTestId("sign-open"));
    return { m, dlg: await screen.findByTestId("sign-dialog") };
  }

  it("validation: reason required and the re-typed email must match; then posts meaning, reason, email and scope hash", async () => {
    const { m, dlg } = await openSign({ [`POST ${INV_PATH}/sign`]: { signature_id: "s-2", meaning: "APPROVED" } });
    await within(dlg).findByText(/Signing as/);
    fireEvent.click(within(dlg).getByRole("radio", { name: /Approved/ }));
    fireEvent.change(within(dlg).getByLabelText(/Re-type your email/), { target: { value: "someone.else@example.com" } });
    fireEvent.click(screen.getByTestId("sign-submit"));
    expect(await within(dlg).findByText(/A reason is required for an electronic signature/)).toBeInTheDocument();
    expect(within(dlg).getByText("The email must match your sign-in identity exactly.")).toBeInTheDocument();
    fireEvent.change(within(dlg).getByLabelText(/Reason/), { target: { value: "ok" } });
    fireEvent.click(screen.getByTestId("sign-submit"));
    expect(within(dlg).getByText(/at least 3 characters/)).toBeInTheDocument();
    expect(m.calls.some((c) => c.method === "POST")).toBe(false);
    fireEvent.change(within(dlg).getByLabelText(/Reason/), { target: { value: "Scope matches genealogy incl. FL-VT3-26-0018." } });
    fireEvent.change(within(dlg).getByLabelText(/Re-type your email/), { target: { value: "Reviewer@Example.com" } });
    expect(within(dlg).queryByTestId("self-approve-warning")).toBeNull();
    fireEvent.click(screen.getByTestId("sign-submit"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST" && c.path === `${INV_PATH}/sign`)).toBe(true));
    expect(m.calls.find((c) => c.method === "POST")?.body).toEqual({
      meaning: "APPROVED", reason: "Scope matches genealogy incl. FL-VT3-26-0018.", confirm_email: "Reviewer@Example.com", scope_hash: recall.SCOPE_HASH,
    });
    expect(await screen.findByText("Signature recorded: approved")).toBeInTheDocument();
  });

  it("self-approval: the creator is warned and the server's 409 is explained as the two-person rule", async () => {
    const { dlg } = await openSign({
      [`POST ${INV_PATH}/sign`]: { status: 409, body: { detail: "Two-person rule: the creator of an investigation cannot approve it — another person must sign the approval.", code: "two_person_rule" } },
    }, CREATOR);
    fireEvent.click(within(dlg).getByRole("radio", { name: /Approved/ }));
    expect(within(dlg).getByTestId("self-approve-warning")).toHaveTextContent("your approval will be refused");
    expect(within(dlg).queryByRole("checkbox")).toBeNull();
    fireEvent.change(within(dlg).getByLabelText(/Reason/), { target: { value: "Approving." } });
    fireEvent.change(within(dlg).getByLabelText(/Re-type your email/), { target: { value: "creator@example.com" } });
    fireEvent.click(screen.getByTestId("sign-submit"));
    const err = await within(dlg).findByTestId("sign-error");
    expect(err).toHaveAttribute("data-status", "409");
    expect(err).toHaveTextContent("Two-person rule: you cannot approve your own investigation");
    expect(err).toHaveTextContent("the creator of an investigation cannot approve it");
  });

  it("an admin creator can waive the rule for the demo (waive_two_person: true)", async () => {
    const adminCreator = { ...ADMIN, email: "creator@example.com" };
    const { m, dlg } = await openSign({ [`POST ${INV_PATH}/sign`]: { signature_id: "s-3", meaning: "APPROVED", two_person_rule: "WAIVED_DEMO" } }, adminCreator);
    fireEvent.click(within(dlg).getByRole("radio", { name: /Approved/ }));
    fireEvent.click(within(dlg).getByRole("checkbox", { name: /Waive the two-person rule/ }));
    fireEvent.change(within(dlg).getByLabelText(/Reason/), { target: { value: "Demo waiver." } });
    fireEvent.change(within(dlg).getByLabelText(/Re-type your email/), { target: { value: "creator@example.com" } });
    fireEvent.click(screen.getByTestId("sign-submit"));
    await waitFor(() => expect(m.calls.some((c) => c.method === "POST")).toBe(true));
    expect(m.calls.find((c) => c.method === "POST")?.body).toMatchObject({ meaning: "APPROVED", waive_two_person: true });
  });

  it("a stale scope hash 409 says the scope changed since review", async () => {
    const { dlg } = await openSign({ [`POST ${INV_PATH}/sign`]: { status: 409, body: { detail: "The scope changed since you reviewed it — reload the investigation and review the current scope before signing.", code: "stale_scope" } } });
    fireEvent.change(within(dlg).getByLabelText(/Reason/), { target: { value: "Reviewed." } });
    fireEvent.change(within(dlg).getByLabelText(/Re-type your email/), { target: { value: "reviewer@example.com" } });
    fireEvent.click(screen.getByTestId("sign-submit"));
    expect(await within(dlg).findByTestId("sign-error")).toHaveTextContent("The recall scope changed since you reviewed it");
  });
});

describe("Recall Impact — states", () => {
  it("empty lists render empty states", async () => {
    open({ "GET /api/recall/list": env([], "lakebase"), "GET /api/recall/investigations": env([], "lakebase") });
    expect(await screen.findByText("No recall or field action")).toBeInTheDocument();
    expect(screen.getByText("No investigation yet")).toBeInTheDocument();
  });

  it("failing reads and a failing simulation render error cards", async () => {
    open({ "GET /api/recall/list": fail, "GET /api/recall/investigations": fail, "POST /api/recall/simulate": { status: 503, body: { detail: "Lakebase and warehouse unavailable" } } }, "/recall?simulate=CL-24117");
    await waitFor(() => expect(screen.getAllByTestId("error-card").length).toBeGreaterThanOrEqual(3));
    expect(screen.getByText("Lakebase and warehouse unavailable")).toBeInTheDocument();
  });
});
