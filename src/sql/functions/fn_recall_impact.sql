-- Analyst table function: recall blast radius for a comma-separated list of lots (any level: supplier component
-- lot, sub-assembly lot or finished lot). Created by the governance_apply job task; ${catalog} / ${gold} are the
-- job's catalog and <schema_prefix>gold schema.
--
--   SELECT * FROM main.mdt_gold.fn_recall_impact('CL-24117');
--   SELECT country_code, count(*) FROM main.mdt_gold.fn_recall_impact('TI-5531') GROUP BY 1;
--
-- One row per affected serialized device: every finished (FERT) lot reachable downstream of a trigger lot through
-- gold_lot_closure (depth 0 = the lot itself, so a finished lot id works too) joined to gold_device_trace. A device
-- reached from several trigger lots appears once, with all of them in trigger_lots. Same genealogy semantics as the
-- app's recall simulator (serving_lot_closure ⋈ serving_device_trace in Lakebase).
CREATE OR REPLACE FUNCTION `${catalog}`.`${gold}`.fn_recall_impact(lot_ids STRING COMMENT 'Comma-separated lot ids (component, sub-assembly or finished lots), e.g. CL-24117,TI-5531')
RETURNS TABLE (
  serial_number      STRING COMMENT 'Affected device serial number',
  product_code       STRING COMMENT 'Product family code',
  finished_lot_id    STRING COMMENT 'Finished (FERT) lot the device was built in',
  trigger_lots       STRING COMMENT 'Trigger lot(s) from the input that reach this device (comma-separated)',
  genealogy_path     STRING COMMENT 'Shortest genealogy path trigger lot > ... > finished lot',
  depth              INT    COMMENT 'Genealogy levels between the trigger lot and the finished lot (0 = same lot)',
  lifecycle_status   STRING COMMENT 'IN_DC | SHIPPED | INSTALLED | IMPLANTED | RETURNED | SCRAPPED',
  customer_id        STRING COMMENT 'SAP customer the device shipped to',
  customer_name      STRING COMMENT 'Customer name (synthetic)',
  country_code       STRING COMMENT 'ISO country of the customer',
  region             STRING COMMENT 'Market region',
  install_account_id STRING COMMENT 'Salesforce account where the device is installed / implanted',
  patient_token      STRING COMMENT 'Keyed pseudonymous patient token for implants (never an MRN)',
  complaint_count    INT    COMMENT 'Complaints linked to the device',
  under_recall       BOOLEAN COMMENT 'Device already in scope of an existing recall'
)
COMMENT 'Recall impact (blast radius) of a comma-separated list of lots: every affected serialized device downstream through the lot genealogy closure, with where it is (customer, country, install / implant). Synthetic data; a what-if for investigation, not a recall decision.'
RETURN
  WITH trigger AS (
    SELECT DISTINCT trim(lot) AS lot_id
    FROM (SELECT explode(split(coalesce(lot_ids, ''), ',')) AS lot)
    WHERE trim(lot) <> ''
  ),
  reach AS (
    SELECT c.downstream_lot_id AS finished_lot_id,
           array_join(array_sort(collect_set(c.upstream_lot_id)), ',') AS trigger_lots,
           min_by(c.path, c.depth) AS genealogy_path,
           min(c.depth) AS depth
    FROM `${catalog}`.`${gold}`.gold_lot_closure AS c
    JOIN trigger AS t ON c.upstream_lot_id = t.lot_id
    WHERE c.downstream_material_type = 'FERT'
    GROUP BY c.downstream_lot_id
  )
  SELECT d.serial_number, d.product_code, d.finished_lot_id, r.trigger_lots, r.genealogy_path, r.depth,
         d.lifecycle_status, d.customer_id, d.customer_name, d.country_code, d.region, d.install_account_id,
         d.patient_token, d.complaint_count, d.under_recall
  FROM reach AS r
  JOIN `${catalog}`.`${gold}`.gold_device_trace AS d ON d.finished_lot_id = r.finished_lot_id
