import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { replaceGlobal } from "@/test/globals";
import fixture from "./__fixtures__/data-model.json";
import { mockRaster } from "./__fixtures__/raster";
import { toErModel } from "./adapter";
import { ErExplorer } from "./ErExplorer";

const model = toErModel(fixture);
const SLOW = { timeout: 8000 };
/** Canvas nodes paint a tick after the level flips; wait for them instead of racing the render under load. */
const node = (id: string) => screen.findByTestId(id, {}, SLOW);

async function canvasAt(level: string) {
  await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", level), SLOW);
  return screen.getByTestId("erd-canvas");
}

function setup() {
  render(<ErExplorer model={model} filePrefix="mdt-data-model" sourceSlot={<span data-testid="src">Warehouse</span>} />);
  return userEvent.setup();
}

describe("ErExplorer — four levels", () => {
  it("Architecture → Domains → Entities → Columns with the segmented control", async () => {
    const user = setup();
    let c = await canvasAt("architecture");
    expect(c).toHaveAttribute("data-arch", String(model.architecture.nodes.length));
    expect((await node("erd-arch-sor_sap"))).toHaveTextContent("SAP ERP");
    expect((await node("erd-arch-sor_qms"))).toHaveTextContent("QMS");
    expect(screen.getByTestId("src")).toBeInTheDocument();
    expect(screen.getByTestId("erd-zoom-out")).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Domains" }));
    c = await canvasAt("domain");
    expect(c).toHaveAttribute("data-domains", String(model.domains.length));
    for (const l of ["bronze", "silver", "gold", "ml", "gov", "lakebase"]) expect(await node(`erd-lane-${l}`)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Entities" }));
    c = await canvasAt("entity");
    expect(c).toHaveAttribute("data-tables", String(model.tables.length));
    expect((await node("erd-table-mdt_gold.gold_device_trace"))).toHaveTextContent("Device trace");
    await user.click(screen.getByRole("radio", { name: "Columns" }));
    await canvasAt("column");
    expect(within((await node("erd-table-mdt_gold.gold_device_trace"))).getByText("finished_lot_id")).toBeInTheDocument();
    expect(screen.getByTestId("erd-legend")).toHaveTextContent("Logical foreign key");
    expect(screen.getByTestId("erd-legend")).toHaveTextContent("referenced, never written back");
  });

  it("click zooms in (layer → domains → entities → columns); breadcrumb and Zoom out go back up", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click((await node("erd-arch-gold")));
    await canvasAt("domain");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "gold");
    fireEvent.click((await node("erd-domain-recall")));
    await canvasAt("entity");
    expect(screen.getByTestId("erd-focus-summary")).toHaveTextContent("Recall.");
    fireEvent.click((await node("erd-table-mdt_gold.gold_recall_scope")));
    await canvasAt("column");
    expect(screen.getByTestId("erd-breadcrumb")).toHaveTextContent("Recall scope");
    fireEvent.click(screen.getByTestId("erd-zoom-out"));
    await canvasAt("entity");
    fireEvent.click(within(screen.getByTestId("erd-breadcrumb")).getByRole("button", { name: "Architecture" }));
    await canvasAt("architecture");
  });

  it("a table at the Columns level opens the drawer with types, keys and relationships", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click(screen.getByRole("radio", { name: "Columns" }));
    await canvasAt("column");
    fireEvent.click((await node("erd-table-mdt_silver.silver_serial")));
    const dialog = await screen.findByTestId("erd-table-drawer");
    const cols = within(dialog).getByRole("table", { name: "Columns of silver_serial" });
    expect(cols).toHaveTextContent("BOOLEAN");
    expect(cols).toHaveTextContent("FK → mdt_silver.silver_lot.lot_id");
    expect(within(dialog).getByTestId("erd-drawer-relationships")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("erd-table-drawer")).not.toBeInTheDocument());
  });
});

describe("ErExplorer — export", () => {
  it("Export SVG and Download PNG save the current level", async () => {
    mockRaster();
    replaceGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    const saved: { name: string; blob: Blob }[] = [];
    let last: Blob | null = null;
    Object.assign(URL, { createObjectURL: vi.fn((b: Blob) => { last = b; return "blob:x"; }), revokeObjectURL: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved.push({ name: this.download, blob: last! }); });
    const user = setup();
    await canvasAt("architecture");
    await user.click(screen.getByRole("radio", { name: "Entities" }));
    await canvasAt("entity");
    await user.click(screen.getByTestId("erd-export-svg"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded mdt-data-model-entities.svg"), SLOW);
    const svg = await saved[0].blob.text();
    for (const t of ["gold_device_trace", "silver_lot", "alert_triage", "bronze_iot_telemetry", "device_failure_risk", "policy_inventory"]) expect(svg).toContain(t);
    await user.click(screen.getByTestId("erd-export-png"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded mdt-data-model-entities.png"), SLOW);
    expect(saved[1].blob.type).toBe("image/png");
  });
});
