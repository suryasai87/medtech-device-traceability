import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "@/App";
import { edgePaths } from "@/components/flow/FlowDiagram";
import { ME_USER, RESOURCES } from "@/test/fixtures/platform";
import { env, mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import { EDGES, NODES, STEPS, resourceGroupsOf } from "./HowItWorks";
import { safeHref } from "./shared";

function open(routes: Record<string, unknown> = {}, route = "/how-it-works") {
  const m = mockApi({ "GET /api/me": ME_USER, "GET /api/platform/resources": env(RESOURCES, "warehouse"), ...routes });
  renderWithProviders(<App />, { route });
  return m;
}

describe("How It Works", () => {
  it("is the default page: header with purpose + Synthetic badge, the animated flow with every lane, and a 10-step legend", async () => {
    open({}, "/");
    const page = await screen.findByTestId("how-it-works-page");
    expect(within(page).getByRole("heading", { level: 1, name: "How It Works" })).toBeInTheDocument();
    expect(within(page).getByTestId("synthetic-badge")).toBeInTheDocument();
    for (const id of ["sap", "sf", "mes", "iot", "qms", "autoloader", "stream_in", "bronze", "silver", "gold", "ml", "alerts", "lakebase", "app", "uc"]) {
      expect(screen.getByTestId(`flow-node-${id}`)).toBeInTheDocument();
    }
    expect(screen.getByTestId("flow-node-sap")).toHaveTextContent("SAP ERP");
    expect(screen.getByTestId("flow-node-iot")).toHaveTextContent("IoT devices");
    expect(screen.getByTestId("flow-node-silver")).toHaveTextContent("expectations");
    expect(screen.getByTestId("flow-node-ml")).toHaveTextContent("MLflow");
    expect(screen.getByTestId("flow-node-uc")).toHaveTextContent("Unity Catalog governance");
    expect(screen.getByTestId("flow-zone-outside")).toHaveTextContent("Systems of record");
    for (const e of EDGES) expect(screen.getByTestId(`flow-edge-${e.from}-${e.to}`)).toBeInTheDocument();
    // riding dots (SMIL) are on in normal mode
    expect(document.querySelectorAll("animateMotion").length).toBeGreaterThan(EDGES.length);
    const steps = screen.getByTestId("hiw-steps");
    expect(within(steps).getAllByRole("listitem")).toHaveLength(10);
    expect(steps).toHaveTextContent("Structured Streaming");
    expect(screen.getByTestId("hiw-tiers")).toHaveTextContent("Synthetic snapshot");
  });

  it("Where it runs: links open in a new tab with noopener, items without a url render as text, unsafe urls are never links", async () => {
    open();
    const where = await screen.findByTestId("where-it-runs");
    await waitFor(() => expect(within(where).getByRole("link", { name: /^App/ })).toHaveAttribute("target", "_blank"));
    const cat = within(where).getByRole("link", { name: /Catalog/ });
    expect(cat).toHaveAttribute("rel", "noopener noreferrer");
    expect(cat).toHaveAttribute("href", "https://workspace.example/explore/data/main");
    expect(within(where).getByRole("link", { name: /Medallion pipeline/ })).toHaveAttribute("target", "_blank");
    expect(within(where).queryByRole("link", { name: /Gold/ })).toBeNull();
    expect(where).toHaveTextContent("main.mdt_gold");
    expect(within(where).queryByRole("link", { name: /Unsafe/ })).toBeNull();
    expect(within(where).getByText("Unsafe")).toBeInTheDocument();
    expect(screen.queryByTestId("resource-group-Empty group")).toBeNull();
    expect(screen.getByText(/opening one uses your own permissions/)).toBeInTheDocument();
    expect(within(where.closest("section")!).getByTestId("source-chip")).toHaveTextContent("Warehouse");
  });

  it("a failing resources endpoint never fails the page; an empty one says so", async () => {
    open({ "GET /api/platform/resources": { status: 500, body: { detail: "boom" } } });
    expect(await screen.findByTestId("where-it-runs-unavailable")).toBeInTheDocument();
    expect(screen.getByTestId("flow-node-lakebase")).toBeInTheDocument();
  });

  it("an empty resources list renders the empty note", async () => {
    open({ "GET /api/platform/resources": env([], "snapshot") });
    expect(await screen.findByTestId("where-it-runs-empty")).toBeInTheDocument();
  });

  it("?shot=1 renders still: no riding dots, no travelling dash", async () => {
    open({}, "/how-it-works?shot=1");
    expect(await screen.findByTestId("flow-diagram")).toHaveAttribute("data-still", "1");
    expect(document.querySelectorAll("animateMotion")).toHaveLength(0);
    expect(document.querySelector(".flow-still")).not.toBeNull();
  });

  it("helpers: every edge resolves, missing endpoints are dropped, resource groups tolerate {groups}", () => {
    expect(edgePaths(NODES, EDGES)).toHaveLength(EDGES.length);
    expect(edgePaths(NODES, [{ from: "sap", to: "nowhere" }])).toEqual([]);
    expect(STEPS.map((s) => s.n)).toEqual(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
    expect(resourceGroupsOf({ groups: [{ title: "X", items: [{ label: "a" }] }, { group: "Y", items: [] }] })).toEqual([{ group: "X", items: [{ label: "a" }] }]);
    expect(resourceGroupsOf(null)).toEqual([]);
    expect([safeHref("https://a.example/x"), safeHref("/apps/x"), safeHref("//evil"), safeHref("javascript:x"), safeHref(null)]).toEqual(["https://a.example/x", "/apps/x", null, null, null]);
  });
});
