import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/data-model.json";
import { SOURCE_SYSTEMS, humanize, inferPrimaryKey, laneOf, parseEnd, toErModel } from "./adapter";

describe("toErModel — full payload (CONTRACT §10 data-model shape)", () => {
  const m = toErModel(fixture);

  it("keeps every table with its store, lane, domain, columns and declared keys", () => {
    expect(m.tables).toHaveLength(fixture.tables.length);
    const trace = m.tables.find((t) => t.id === "mdt_gold.gold_device_trace")!;
    expect(trace).toMatchObject({ store: "uc", lane: "gold", domain: "traceability", pkSource: "declared", label: "Device trace" });
    expect(trace.columns.find((c) => c.name === "serial_number")!.pk).toBe(true);
    expect(m.tables.find((t) => t.id === "mdt_ops.alert_triage")).toMatchObject({ store: "lakebase", lane: "lakebase", domain: "governed-ops" });
    expect(m.tables.find((t) => t.id === "mdt_bronze.ref_country")!.lane).toBe("bronze");
    // job-written model outputs live in the gold schema but get the ML lane; mdt_gov gets the governance lane
    expect(m.tables.find((t) => t.id === "mdt_gold.device_failure_risk")!.lane).toBe("ml");
    expect(m.tables.find((t) => t.id === "mdt_gold.ml_model_metrics")!.lane).toBe("ml");
    expect(m.tables.find((t) => t.id === "mdt_gov.policy_inventory")!.lane).toBe("gov");
  });

  it("lanes run bronze → silver → gold → ML → governance → Lakebase; nothing is derived", () => {
    expect(m.lanes.map((l) => l.id)).toEqual(["bronze", "silver", "gold", "ml", "gov", "lakebase"]);
    expect(m.lanes.find((l) => l.id === "lakebase")!.storage).toBe("Lakebase · mdt_ops (lakebase)");
    expect(m.derived).toEqual({ domains: false, relationships: false, architecture: false, primaryKeys: false });
    expect(m.domains.map((d) => d.id)).toEqual(fixture.domains.map((d) => d.id));
    expect(m.domains.flatMap((d) => d.tables).sort()).toEqual(m.tables.map((t) => t.id).sort());
    expect(m.domains.find((d) => d.id === "recall")!.summary).toContain("genealogy");
  });

  it("keeps declared relationships and the five systems of record outside the boundary", () => {
    expect(m.relationships).toHaveLength(fixture.relationships.length);
    expect(m.relationships[0]).toMatchObject({ from: { table: "mdt_bronze.bronze_sap_serials", columns: ["CHARG"] }, to: { table: "mdt_bronze.bronze_sap_mch1" } });
    const out = m.architecture.nodes.filter((n) => n.zone === "outside");
    expect(out.map((n) => n.label)).toEqual(["SAP ERP", "Salesforce", "MES", "IoT devices", "QMS"]);
    expect(out[0].targets).toContain("mdt_bronze.bronze_sap_serials");
    expect(out[0].facts).toEqual([{ label: "Write-back", value: "None (referenced, never written)" }]);
    expect(m.architecture.edges.filter((e) => e.label === "referenced, never written")).toHaveLength(5);
    expect(m.architecture.nodes.find((n) => n.id === "ml")!.lane).toBe("ml");
    expect(m.boundaryNote).toContain("never written back");
    expect(m.footnote).toContain("synthetic");
  });
});

describe("toErModel — minimal CONTRACT §6 payload", () => {
  const minimal = {
    tables: [
      { name: "bronze_mes_serial_assignment", schema: "mdt_bronze", layer: "bronze", comment: "MES serials", columns: [{ name: "serial_id", type: "STRING" }, { name: "lot_id", type: "STRING" }] },
      { name: "bronze_qms_complaint", schema: "mdt_bronze", layer: "bronze", columns: [{ name: "complaint_id", type: "STRING" }, { name: "lot_id", type: "STRING" }] },
      { name: "silver_lot", schema: "mdt_silver", layer: "silver", columns: [{ name: "lot_id", type: "STRING" }, { name: "material_id", type: "STRING" }], primary_key: ["lot_id"] },
      { name: "gold_lot_summary", schema: "mdt_gold", layer: "gold", columns: [{ name: "summary_key", type: "STRING" }, { name: "lot_id", type: "STRING" }], domain: "Manufacturing Quality" },
      { name: "alert_triage", schema: "mdt_ops", layer: "lakebase", columns: [{ name: "triage_id", type: "uuid" }] },
    ],
    domains: [{ name: "Manufacturing Quality", description: "Lots and SPC" }],
  };

  it("derives domains, relationships, keys and architecture (with the systems of record), and says so", () => {
    const m = toErModel({ data: minimal, source: "snapshot" });
    expect(m.tables.map((t) => t.lane)).toEqual(["bronze", "bronze", "silver", "gold", "lakebase"]);
    expect(m.tables.find((t) => t.name === "alert_triage")!.store).toBe("lakebase");
    expect(m.derived).toEqual({ domains: true, relationships: true, architecture: true, primaryKeys: true });
    expect(m.domains.find((d) => d.id === "Manufacturing Quality")).toMatchObject({ summary: "Lots and SPC", tables: ["mdt_gold.gold_lot_summary"] });
    expect(m.tables.find((t) => t.name === "bronze_qms_complaint")!.primaryKey).toEqual(["complaint_id"]);
    expect(m.relationships.some((r) => r.from.table === "mdt_gold.gold_lot_summary" && r.to.table === "mdt_silver.silver_lot")).toBe(true);
    const ids = m.architecture.nodes.map((n) => n.id);
    expect(ids).toEqual(["sor_mes", "sor_qms", "bronze", "silver", "gold", "lakebase", "app"]);
    expect(m.architecture.nodes.find((n) => n.id === "sor_mes")).toMatchObject({ zone: "outside", targets: ["mdt_bronze.bronze_mes_serial_assignment"] });
    expect(m.architecture.edges.find((e) => e.from === "sor_qms")).toMatchObject({ to: "bronze", label: "referenced, never written" });
  });

  it("an architecture without outside systems gets them added from the bronze prefixes", () => {
    const m = toErModel({ ...minimal, architecture: { nodes: [{ id: "bronze", label: "Bronze", kind: "layer", lane: "bronze", col: 1 }], edges: [] } });
    expect(m.architecture.nodes.filter((n) => n.zone === "outside").map((n) => n.id)).toEqual(["sor_mes", "sor_qms"]);
    expect(m.derived.architecture).toBe(true);
  });

  it("never throws on junk", () => {
    for (const p of [null, undefined, 42, "x", [], { tables: "no" }, { tables: [{}] }]) expect(() => toErModel(p)).not.toThrow();
    expect(toErModel(null).tables).toEqual([]);
  });

  it("helpers", () => {
    expect(humanize("gold_lot_summary")).toBe("Lot summary");
    expect(humanize("bronze_sap_mara")).toBe("Sap mara");
    expect(inferPrimaryKey([{ name: "lot_id" }, { name: "x" }])).toEqual(["lot_id"]);
    expect(inferPrimaryKey([{ name: "x" }])).toEqual([]);
    expect(parseEnd("silver_lot.lot_id", new Set(["mdt_silver.silver_lot"]))).toEqual({ table: "mdt_silver.silver_lot", columns: ["lot_id"] });
    expect(parseEnd("a.b.(x, y)")).toEqual({ table: "a.b", columns: ["x", "y"] });
    expect([laneOf("mdt_ops"), laneOf("mdt_gov", "gov"), laneOf("mdt_bronze", "ref"), laneOf("mdt_gold", "gold", "ml_lead_time"), laneOf("mdt_gold", "gold", "gold_spc_points")])
      .toEqual(["lakebase", "gov", "bronze", "ml", "gold"]);
    expect(SOURCE_SYSTEMS.map((s) => s.label)).toEqual(["SAP ERP", "Salesforce", "MES", "IoT devices", "QMS"]);
  });
});
