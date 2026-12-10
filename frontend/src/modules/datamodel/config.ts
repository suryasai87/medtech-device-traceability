// Presentation defaults shared by every adapter: Databricks products (badges + legend) and the swimlanes of this
// solution: bronze → silver → gold → ML → governance (Unity Catalog) + Lakebase operational state.
import type { ErLane, ErProduct } from "./types";

export const PRODUCTS: Record<string, ErProduct> = {
  "unity-catalog": { key: "unity-catalog", label: "Unity Catalog", role: "Governed tables, tags, row filters, column masks, lineage and audit for every analytical layer" },
  "delta-lake": { key: "delta-lake", label: "Delta Lake", role: "Open table format of the medallion layers (Change Data Feed on silver)" },
  lakebase: { key: "lakebase", label: "Lakebase", role: "Managed Postgres for serving copies, live alerts, the app's governed writes and the audit trail" },
  mlflow: { key: "mlflow", label: "MLflow", role: "Experiments and the failure model registered in Unity Catalog (alias champion)" },
  "databricks-apps": { key: "databricks-apps", label: "Databricks Apps", role: "The app itself: reads governed data products, writes only its own state" },
  databricks: { key: "databricks", label: "Databricks", role: "The platform boundary" },
};

/** Products the legend explains, in order. */
export const LEGEND_PRODUCTS = ["unity-catalog", "delta-lake", "lakebase", "mlflow", "databricks-apps"];

export const MEDALLION_LANES: ErLane[] = [
  { id: "bronze", title: "Bronze", tag: "source landing", hue: 22, sat: 78, products: ["unity-catalog", "delta-lake"],
    meaning: "SAP, Salesforce, MES, IoT and QMS exactly as Auto Loader landed them (bronze_*), plus reference data (ref_*)", storage: "Unity Catalog streaming tables" },
  { id: "silver", title: "Silver", tag: "conformed", hue: 214, sat: 22, products: ["unity-catalog", "delta-lake"],
    meaning: "Typed, deduplicated, validated entities joined on serial / UDI, lot and customer, with quarantine, SCD2 history and tokens", storage: "Unity Catalog Delta tables" },
  { id: "gold", title: "Gold", tag: "data products", hue: 40, sat: 88, products: ["unity-catalog", "delta-lake"],
    meaning: "Traceability, quality KPIs, signals and recall impact (Lakeflow Spark Declarative Pipelines) plus job-written alerts and DQ results", storage: "Unity Catalog materialized views + Delta tables" },
  { id: "ml", title: "ML", tag: "models + scores", hue: 140, sat: 50, products: ["unity-catalog", "mlflow"],
    meaning: "Failure-risk scores, model metrics, feature importance and prediction lead time written by the ML jobs", storage: "Unity Catalog Delta tables" },
  { id: "gov", title: "Governance", tag: "policies + audit", hue: 262, sat: 45, products: ["unity-catalog"],
    meaning: "Classification and policy inventories, the grant plan, Unity Catalog audit events and the GDPR erasure log", storage: "Unity Catalog Delta tables" },
  { id: "lakebase", title: "Lakebase", tag: "operational", hue: 183, sat: 70, products: ["lakebase"],
    meaning: "Serving copies of the gold datasets, live device alerts, and the app's governed writes and audit trail", storage: "Lakebase Postgres" },
];

/** A lane for a layer the defaults do not know (kept neutral so it never looks like a status colour). */
export function fallbackLane(id: string): ErLane {
  return { id, title: id.charAt(0).toUpperCase() + id.slice(1), tag: "layer", hue: 220, sat: 10, products: ["unity-catalog"],
    meaning: "", storage: "" };
}
