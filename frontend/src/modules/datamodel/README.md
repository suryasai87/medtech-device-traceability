# Data-model explorer (Architecture → Domains → Entities → Columns)

A zoomable ER explorer for a Databricks app's data page: systems of record outside the Databricks boundary,
Unity Catalog medallion layers + Lakebase as swimlanes, business domains, entities and columns with logical FKs.
Mouse-wheel / pinch zoom, pan, Fit to screen, click to zoom in, breadcrumb / Zoom out, hover traces relationships,
table drawer, **Export SVG** (vector, logos embedded) and **Download PNG** (2×) of the current level.

Ported from the IQVIA Knowledge app ERD (`iqvia-knowledge-orchestration/frontend/src/pages/data-model/`): the
curve / crow's-foot / anchor geometry, the SVG exporter and the xyflow overlay technique come from there.

## Files

| File | Role | App-specific? |
|---|---|---|
| `types.ts` | The generic `ErModel` (tables, domains, relationships, lanes, architecture) | no |
| `adapter.ts` | `toErModel(payload)` — this app's `/api/data-model` → `ErModel`; derives what a payload lacks (incl. the five systems of record from bronze prefixes) | **yes** |
| `config.ts` | Databricks products + lanes (bronze · silver · gold · ML · governance · Lakebase `mdt_ops`) | defaults |
| `layout.ts` | Deterministic layouts for the 4 levels (one shared lanes × domain-columns grid) | no |
| `ErExplorer.tsx` | Toolbar, breadcrumb, animated level changes, drawers, export | no |
| `ErCanvas.tsx` | `@xyflow/react` canvas (lazy chunk) | no |
| `exportSvg.ts` | `renderErSvg`, `svgToPngBlob`, `exportLevel` (loaded on first export) | no |
| `Drawers.tsx`, `Legend.tsx`, `paint.tsx`, `relations.ts`, `ui.tsx`, `logos/` | details, colours, primitives, logos | no |

The module depends only on `react`, `framer-motion`, `lucide-react` and `@xyflow/react@12.12.1`, plus the usual
design-token utility classes (`bg-card`, `border-border`, `text-muted-foreground`, `bg-primary`, `bg-muted`, …).

## Drop it into another app

1. `npm install --save-exact @xyflow/react@12.12.1 --registry https://registry.npmjs.org/`
2. Copy this folder to `frontend/src/modules/datamodel/` (no `index.tsx`, so a module-page glob won't pick it up).
3. Replace `adapter.ts` with one for your payload (or shape your endpoint like this app's — see below). Keep
   `TABLE_LABELS` for nicer entity names; set lanes in `config.ts` if your layers differ.
4. Mount it:
   ```tsx
   import { ErExplorer, toErModel } from "@/modules/datamodel";
   const model = useMemo(() => toErModel(data), [data]);
   <ErExplorer model={model} sourceSlot={<SourcePill />} filePrefix="myapp-data-model" dark={theme === "dark"} />
   ```
5. vitest: jsdom lacks `DOMMatrixReadOnly` (xyflow reads the zoom from it) — add the shim from
   `frontend/src/test/setup.ts`.

## Payload this adapter reads (`GET /api/data-model`, CONTRACT §10)

`{catalog, schemas[{name, layer, full_name}], lakebase{schema, database, project, tier}, tables[{name, table, schema,
full_name, layer: bronze|ref|silver|gold|gov|ml|lakebase, store: uc|lakebase, comment, row_count, columns[{name, type,
comment}], primary_key, primary_key_source, domain}], domains[{id, name, summary, tables[ids]}], relationships[{id,
from, to, label, from_table, from_columns, to_table, to_columns, kind}], architecture{nodes[{id, label, vendor, kind,
zone, col, row, lane, products, logo, mono, summary, facts, items, tables, rows, targets}], edges[{from, to, label,
kind}]}}`

The CONTRACT §6 minimum (`tables[{name, schema, layer, columns, comment, primary_key}]`, `domains[{name, description}]`
with each table's `domain` naming one, `relationships[{from: "table.col", to: "table.col", label}]`) also works.
Table ids are `<physical schema>.<table>`. Lanes: `ref_*` tables share the bronze lane; job-written model outputs in the
gold schema (`ml_*`, `device_failure_risk*`) get the ML lane; `mdt_gov` (layer `gov`) the governance lane; Lakebase
tables (`store: lakebase` or `layer: lakebase`) the Lakebase lane.

Missing `domains` → one domain per layer; missing `relationships` → derived from `*_id` columns that match another
table's single-column key; missing `architecture` → one node per layer + Lakebase + the app, and the systems of record
(SAP ERP, Salesforce, MES, IoT devices, QMS) from the `bronze_sap_` / `bronze_sf_` / `bronze_mes_` / `bronze_iot_` /
`bronze_qms_` tables, outside the boundary ("referenced, never written"); missing keys → leading `*_id` column. The UI
says what was derived.
