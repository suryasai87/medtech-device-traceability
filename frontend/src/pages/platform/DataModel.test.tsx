import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "@/App";
import dataModel from "@/modules/datamodel/__fixtures__/data-model.json";
import { toErModel } from "@/modules/datamodel";
import { ME_USER } from "@/test/fixtures/platform";
import { env, mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import { filterTables } from "./DataModel";

const SLOW = { timeout: 8000 };

function open(payload: unknown = env(dataModel, "warehouse")) {
  mockApi({ "GET /api/me": ME_USER, "GET /api/data-model": payload });
  renderWithProviders(<App />, { route: "/data-model" });
}

describe("Data Model page", () => {
  it("mounts the ER explorer at Architecture with the systems of record outside the boundary, the exports and the catalogue", async () => {
    open();
    const page = await screen.findByTestId("data-model-page");
    expect(within(page).getByRole("heading", { level: 1, name: "Data Model" })).toBeInTheDocument();
    expect(within(page).getByTestId("synthetic-badge")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "architecture"), SLOW);
    for (const id of ["sor_sap", "sor_salesforce", "sor_mes", "sor_iot", "sor_qms"]) expect(screen.getByTestId(`erd-arch-${id}`)).toBeInTheDocument();
    expect(screen.getByTestId("erd-export-svg")).toBeInTheDocument();
    expect(screen.getByTestId("erd-export-png")).toBeInTheDocument();
    expect(screen.getByText("main")).toBeInTheDocument();
    const cat = screen.getByTestId("dm-catalogue");
    expect(within(cat).getAllByRole("listitem")).toHaveLength(dataModel.tables.length);
  });

  it("zoom levels from the segmented control: Domains shows every lane, Columns shows columns", async () => {
    open();
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "architecture"), SLOW);
    fireEvent.click(screen.getByRole("radio", { name: "Domains" }));
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "domain"), SLOW);
    for (const l of ["bronze", "silver", "gold", "ml", "gov", "lakebase"]) expect(await screen.findByTestId(`erd-lane-${l}`, {}, SLOW)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Columns" }));
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "column"), SLOW);
    const sig = await screen.findByTestId("erd-table-mdt_ops.recall_signature", {}, SLOW);
    expect(within(sig).getByText("scope_hash")).toBeInTheDocument();
  });

  it("the catalogue filters by text and by layer", async () => {
    open();
    await screen.findByTestId("dm-catalogue");
    fireEvent.change(screen.getByLabelText("Filter tables and columns"), { target: { value: "scope_gap" } });
    await waitFor(() => expect(within(screen.getByTestId("dm-catalogue")).getAllByRole("listitem")).toHaveLength(1));
    expect(screen.getByTestId("dm-table-mdt_gold.gold_recall_scope")).toHaveTextContent("scope_gap");
    fireEvent.change(screen.getByLabelText("Filter tables and columns"), { target: { value: "" } });
    fireEvent.click(within(screen.getByRole("radiogroup", { name: "Layer" })).getByRole("radio", { name: /Lakebase/ }));
    await waitFor(() => expect(within(screen.getByTestId("dm-catalogue")).getAllByRole("listitem")).toHaveLength(dataModel.tables.filter((t) => t.store === "lakebase").length));
  });

  it("an empty contract shows the reason", async () => {
    open(env({ tables: [], domains: [], relationships: [], architecture: { nodes: [], edges: [] }, error: "contract.json not generated yet" }, "snapshot"));
    expect(await screen.findByText("No tables reported yet")).toBeInTheDocument();
    expect(screen.getByText("contract.json not generated yet")).toBeInTheDocument();
  });

  it("a failing endpoint shows a retryable error", async () => {
    open({ status: 500, body: { detail: "boom" } });
    expect(await screen.findByText("Could not load the data model")).toBeInTheDocument();
  });

  it("filterTables matches names, comments and columns within a lane", () => {
    const m = toErModel(dataModel);
    expect(filterTables(m, "", "all")).toHaveLength(dataModel.tables.length);
    expect(filterTables(m, "", "ml").map((t) => t.name)).toEqual(["device_failure_risk", "ml_model_metrics"]);
    expect(filterTables(m, "watermark", "all")).toEqual([]);
    expect(filterTables(m, "two-person", "all")).toEqual([]);
    expect(filterTables(m, "privacy readers", "all").map((t) => t.name)).toEqual(["silver_pii_vault"]);
  });
});
