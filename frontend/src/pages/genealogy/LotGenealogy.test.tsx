import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { baseRoutes, env, fail, genealogy } from "@/test/fixtures/domain";
import { mockApi } from "@/test/mockApi";
import { renderWithProviders } from "@/test/render";
import LotGenealogy from "./index";
import { badgesOf, graphCounts, layoutGraph } from "./layout";

// Multi-step flows (fetch → render → write → refetch) can exceed RTL's 1 s default under a loaded parallel run.
configure({ asyncUtilTimeout: 5000 });

function open(routes: Record<string, unknown>, route = "/genealogy") {
  const m = mockApi({ ...baseRoutes(), ...routes });
  renderWithProviders(<LotGenealogy />, { route });
  return m;
}

describe("Lot Genealogy — layout", () => {
  it("columns by signed depth, edges component → assembly, badges for hold / NCR / complaints / CoA", () => {
    const g = layoutGraph(genealogy.graph, "CL-24117");
    expect(g.columns).toEqual([0, 1, 2]);
    expect(g.nodes.find((n) => n.id === "CL-24117")?.x).toBe(0);
    expect(g.nodes.find((n) => n.id === "FL-VT3-26-0018")?.depth).toBe(2);
    expect(g.edges).toHaveLength(4 + 9 + 1);
    expect(g.edges.every((e) => (g.nodes.find((n) => n.id === e.source)?.depth ?? 0) < (g.nodes.find((n) => n.id === e.target)?.depth ?? 0))).toBe(true);
    expect(badgesOf({ batch_status: "QUALITY_HOLD", ncr_count: 2, complaint_count: 1, coa_status: "CONCESSION" }).map((b) => b.label))
      .toEqual(["QUALITY HOLD", "CoA CONCESSION", "2 NCR", "1 complaint"]);
    const c = graphCounts(g);
    expect(c.downstream).toBe(14);
    expect(c.upstream).toBe(0);
  });

  it("caps a wide column with a summary node and keeps flagged lots", () => {
    const nodes = [{ lot_id: "HS-1", material_type: "ROH", depth: 0 }, ...Array.from({ length: 60 }, (_, i) => ({ lot_id: `FL-X-${String(i).padStart(3, "0")}`, material_type: "FERT", depth: 1, complaint_count: i === 59 ? 3 : 0 }))];
    const g = layoutGraph({ lot: nodes[0], nodes, edges: [] }, "HS-1");
    expect(g.hidden).toBe(21);
    expect(g.nodes.some((n) => n.more === 21)).toBe(true);
    expect(g.nodes.some((n) => n.id === "FL-X-059")).toBe(true);
  });
});

describe("Lot Genealogy — page", () => {
  it("renders the graph with badges, the lot panel and the table twin; clicking a lot re-centres", async () => {
    const m = open({
      "GET /api/genealogy/CL-24117": env(genealogy.graph, "lakebase"),
      "GET /api/genealogy/BP-26-0036": env(genealogy.packGraph, "lakebase"),
    }, "/genealogy?lot=CL-24117");
    const graph = await screen.findByTestId("genealogy-graph", undefined, { timeout: 5000 });
    expect(graph).toHaveAttribute("data-nodes", "15");
    await waitFor(() => expect(screen.getByTestId("gnode-CL-24117")).toHaveAttribute("data-center", "1"));
    expect(within(screen.getByTestId("gnode-BP-26-0036")).getByTestId("badge-hold")).toHaveTextContent("QUALITY HOLD");
    expect(within(screen.getByTestId("gnode-BP-26-0032")).getByTestId("badge-ncr")).toHaveTextContent("1 NCR");
    expect(within(screen.getByTestId("gnode-FL-IP400-26-0141")).getByTestId("badge-complaints")).toBeInTheDocument();
    expect(screen.getByTestId("lot-panel")).toHaveTextContent("Voltacell Energy");
    expect(within(screen.getByTestId("lot-panel")).getByTestId("coa-chip")).toHaveAttribute("data-value", "PASS");
    expect(screen.getByTestId("simulate-link")).toHaveAttribute("href", "/recall?simulate=CL-24117");
    expect(screen.getByTestId("gen-row-FL-VT3-26-0018")).toBeInTheDocument();
    expect(screen.getByTestId("gen-counts")).toHaveTextContent("14 downstream");
    // re-centre from the graph
    fireEvent.click(screen.getByTestId("gnode-BP-26-0036"));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/genealogy?lot=BP-26-0036"));
    await waitFor(() => expect(screen.getByTestId("gnode-BP-26-0036")).toHaveAttribute("data-center", "1"));
    expect(m.calls.some((c) => c.url.includes("/api/genealogy/BP-26-0036?direction=both"))).toBe(true);
    // re-centre from the table twin
    fireEvent.click(within(screen.getByTestId("gen-row-CL-24117")).getByRole("button", { name: "CL-24117" }));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/genealogy?lot=CL-24117"));
  });

  it("the direction toggle refetches with ?direction=", async () => {
    const m = open({ "GET /api/genealogy/BP-26-0036": env(genealogy.packGraph, "warehouse") }, "/genealogy?lot=BP-26-0036");
    await screen.findByTestId("genealogy-graph", undefined, { timeout: 5000 });
    fireEvent.click(screen.getByRole("radio", { name: "Upstream" }));
    await waitFor(() => expect(m.calls.some((c) => c.url.includes("direction=up"))).toBe(true));
    expect(screen.getByTestId("location")).toHaveTextContent("direction=up");
  });

  it("search → result list → graph", async () => {
    open({ "GET /api/genealogy/search": env(genealogy.search, "lakebase"), "GET /api/genealogy/CL-24117": env(genealogy.graph, "lakebase") });
    fireEvent.change(screen.getByLabelText(/Lot id/), { target: { value: "CL-2411" } });
    fireEvent.click(screen.getByRole("button", { name: "Find lot" }));
    fireEvent.click(await screen.findByTestId("gen-hit-CL-24117"));
    expect(await screen.findByTestId("genealogy-graph", undefined, { timeout: 5000 })).toBeInTheDocument();
  });

  it("empty and failing reads", async () => {
    open({ "GET /api/genealogy/search": env([], "lakebase") }, "/genealogy?q=ZZ-1");
    expect(await screen.findByText("No lot matches")).toBeInTheDocument();
  });

  it("a failing graph read shows the error card", async () => {
    open({ "GET /api/genealogy/CL-24117": fail }, "/genealogy?lot=CL-24117");
    expect(await screen.findByTestId("error-card")).toHaveTextContent("upstream query failed");
    expect(screen.getByTestId("synthetic-badge")).toBeInTheDocument();
  });
});
