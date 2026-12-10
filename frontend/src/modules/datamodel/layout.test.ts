import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/data-model.json";
import { toErModel } from "./adapter";
import { gridOf, layoutEr, type Rect } from "./layout";
import { LEVELS } from "./types";

const model = toErModel(fixture);
const inside = (a: Rect, b: Rect) => a.x >= b.x - 0.5 && a.y >= b.y - 0.5 && a.x + a.w <= b.x + b.w + 0.5 && a.y + a.h <= b.y + b.h + 0.5;
const overlap = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const pairs = <T,>(xs: T[]) => xs.flatMap((a, i) => xs.slice(i + 1).map((b) => [a, b] as const));

describe("deterministic layout over the device-traceability lanes", () => {
  it("the same model always draws the same picture at every level", () => {
    for (const level of LEVELS) expect(JSON.stringify(layoutEr(model, level))).toBe(JSON.stringify(layoutEr(toErModel(JSON.parse(JSON.stringify(fixture))), level)));
    expect(gridOf(model).lanes.map((l) => l.id)).toEqual(["bronze", "silver", "gold", "ml", "gov", "lakebase"]);
  });

  it("tables sit inside their lane and never overlap; systems of record stay outside the boundary", () => {
    for (const level of ["entity", "column"] as const) {
      const L = layoutEr(model, level);
      expect(L.tables).toHaveLength(model.tables.length);
      for (const t of L.tables) expect(inside(t, L.lanes.find((l) => l.lane.id === t.table.lane)!), `${level} ${t.table.id}`).toBe(true);
      for (const [a, b] of pairs(L.tables)) expect(overlap(a, b), `${a.table.id} vs ${b.table.id}`).toBe(false);
      expect(L.edges.filter((e) => e.kind === "fk")).toHaveLength(model.relationships.length);
      expect(L.externals.map((x) => x.node.label)).toEqual(["SAP ERP", "Salesforce", "MES", "IoT devices", "QMS"]);
      for (const x of L.externals) expect(x.x + x.w).toBeLessThanOrEqual(L.boundary.x);
    }
    const A = layoutEr(model, "architecture");
    for (const b of A.arch.filter((x) => x.node.zone === "outside")) expect(b.x + b.w).toBeLessThan(A.boundary.x);
    for (const [a, b] of pairs(A.arch)) expect(overlap(a, b), `${a.node.id} vs ${b.node.id}`).toBe(false);
  });
});
