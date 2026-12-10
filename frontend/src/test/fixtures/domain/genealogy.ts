// GET /api/genealogy/search + GET /api/genealogy/{lot_id}?direction= (CONTRACT §10 Lot Genealogy): S1 cell lot
// CL-24117 → battery packs BP-26-0031/32/33/36 → 9 IP400 finished lots + FL-VT3-26-0018.
type LotRow = Record<string, unknown> & { lot_id: string };
const lot = (o: LotRow): LotRow => ({
  material_desc: "", supplier_id: null, supplier_name: null, plant_id: "PLT-US1", line_id: null, mfg_date: "2026-02-10", expiry_date: null,
  batch_status: "UNRESTRICTED", qty_produced: 0, units_serialized: 0, units_shipped: 0, units_in_field: 0, ncr_count: 0, complaint_count: 0,
  complaints_per_1k: 0, spc_violation_count: 0, coa_status: "NA", capa_ids: "", recall_ids: "", downstream_finished_lots: 0, downstream_units: 0, ...o,
});

const root = lot({
  lot_id: "CL-24117", material_id: "MAT-CELL-18650", material_desc: "Li-ion cell 18650, 3.4 Ah", material_type: "ROH", product_code: null,
  supplier_id: "SUP-VOLT", supplier_name: "Voltacell Energy", mfg_date: "2026-01-20", qty_produced: 4800, coa_status: "PASS",
  capa_ids: "CAPA-2026-031", recall_ids: "RCL-2026-007", downstream_finished_lots: 10, downstream_units: 1812, depth: 0,
});

const packs = ["BP-26-0031", "BP-26-0032", "BP-26-0033", "BP-26-0036"].map((id, i) => lot({
  lot_id: id, material_id: "HALB-BP-IP400", material_desc: "Battery pack 4S, IP-400 / VT-3", material_type: "HALB", product_code: null,
  line_id: "US1-L2", mfg_date: `2026-02-${String(2 + i * 3).padStart(2, "0")}`, qty_produced: 480, ncr_count: i === 1 ? 1 : 0,
  batch_status: i === 3 ? "QUALITY_HOLD" : "UNRESTRICTED", capa_ids: "CAPA-2026-031", recall_ids: "RCL-2026-007", depth: 1,
  downstream_finished_lots: i === 3 ? 3 : 2, downstream_units: i === 3 ? 420 : 460,
}));

const ip = Array.from({ length: 9 }, (_, i) => lot({
  lot_id: `FL-IP400-26-01${41 + i}`, material_id: "FG-IP400-STD", material_desc: "IP-400 infusion pump, standard", material_type: "FERT",
  product_code: "IP400", line_id: "US1-L1", mfg_date: `2026-03-${String(1 + i * 2).padStart(2, "0")}`, qty_produced: 180 + i * 3,
  units_serialized: 180 + i * 3, units_shipped: 170 + i * 3, units_in_field: 166 + i * 3, complaint_count: 12 + (i % 4) * 3,
  complaints_per_1k: 70 + i * 4, recall_ids: "RCL-2026-007", capa_ids: "CAPA-2026-031", depth: 2,
}));

const vt3 = lot({
  lot_id: "FL-VT3-26-0018", material_id: "FG-VT3-STD", material_desc: "VT-3 portable ventilator", material_type: "FERT", product_code: "VT3",
  line_id: "US1-L2", mfg_date: "2026-03-09", qty_produced: 26, units_serialized: 26, units_shipped: 26, units_in_field: 25,
  complaint_count: 2, complaints_per_1k: 80, recall_ids: "", depth: 2,
});

export const graph = {
  lot: root,
  nodes: [root, ...packs, ...ip, vt3],
  edges: [
    ...packs.map((p) => ({ from: "CL-24117", to: p.lot_id, qty: 120 })),
    ...ip.map((f, i) => ({ from: packs[Math.min(3, Math.floor(i / 2.5))].lot_id, to: f.lot_id, qty: f.qty_produced })),
    { from: "BP-26-0036", to: "FL-VT3-26-0018", qty: 26 },
  ],
};

export const search = [
  { lot_id: "CL-24117", material_id: "MAT-CELL-18650", material_type: "ROH", material_desc: "Li-ion cell 18650, 3.4 Ah", supplier_id: "SUP-VOLT", product_code: null },
  { lot_id: "CL-24118", material_id: "MAT-CELL-18650", material_type: "ROH", material_desc: "Li-ion cell 18650, 3.4 Ah", supplier_id: "SUP-VOLT", product_code: null },
];

export const packGraph = {
  lot: packs[3],
  nodes: [{ ...root, depth: -1 }, { ...packs[3], depth: 0 }, ...ip.slice(7).map((n) => ({ ...n, depth: 1 })), { ...vt3, depth: 1 }],
  edges: [
    { from: "CL-24117", to: "BP-26-0036", qty: 120 },
    ...ip.slice(7).map((f) => ({ from: "BP-26-0036", to: f.lot_id, qty: f.qty_produced })),
    { from: "BP-26-0036", to: "FL-VT3-26-0018", qty: 26 },
  ],
};
