"""Bronze: Auto Loader streaming tables over the landing volume (CONTRACT §4) + the reference MVs.

One streaming table per source folder. Every table keeps the source columns as landed (CSV as strings — silver
types them; JSON / Parquet with their own types), Auto Loader's ``_rescued_data`` and adds ``_ingest_file``
(``_metadata.file_path``), ``_ingest_ts`` and ``_source_system``. Schema hints pin identifiers that must stay
strings (GTINs, serials, case numbers) and the telemetry metric types; new telemetry fields — e.g.
``metrics.cell_imbalance_mv`` from IP400 firmware 4.3.0 — are added by schema evolution (``addNewColumns``).
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)

TELEMETRY_HINTS = ", ".join([
    "messageId STRING", "deviceSerial STRING", "productCode STRING", "eventTime STRING", "firmware STRING",
    "metrics.battery_v DOUBLE", "metrics.battery_soc_pct DOUBLE", "metrics.temp_c DOUBLE",
    "metrics.motor_current_ma DOUBLE", "metrics.pressure_kpa DOUBLE", "metrics.flow_rate_ml_h DOUBLE",
    "metrics.lead_impedance_kohm DOUBLE", "metrics.runtime_on_battery_min DOUBLE",
    "connectivity.rssi_dbm INT", "connectivity.gateway_id STRING", "geo.country STRING"])

# table, landing folder, format, source system, schema hints, comment
SOURCES = [
    ("bronze_sap_mara", "sap/mara", "csv", "SAP", None, "SAP material master MARA (ROH / HALB / FERT; EAN11 = GTIN-14)."),
    ("bronze_sap_lfa1", "sap/lfa1", "csv", "SAP", None, "SAP vendor master LFA1 (fictional suppliers)."),
    ("bronze_sap_kna1", "sap/kna1", "csv", "SAP", None,
     "SAP customer master KNA1: initial load + change files (CHANGE_TYPE I/U/D, CHANGED_AT) feeding SCD2."),
    ("bronze_sap_mch1", "sap/mch1", "csv", "SAP", None, "SAP batch master MCH1 (every lot; supplier batch LICHA)."),
    ("bronze_sap_deliveries", "sap/deliveries", "csv", "SAP", None, "SAP outbound deliveries (LIKP/LIPS extract)."),
    ("bronze_sap_serials", "sap/serials", "csv", "SAP", None,
     "SAP serial numbers per delivery item (OBJK/SER01 extract; contains duplicate rows)."),
    ("bronze_sf_account", "salesforce/account", "json", "SALESFORCE",
     "Id STRING, SAP_Customer_Number__c STRING, BillingCountry STRING", "Salesforce Account."),
    ("bronze_sf_contact", "salesforce/contact", "json", "SALESFORCE", "Id STRING, AccountId STRING, Phone STRING",
     "Salesforce Contact (business PII; GDPR erasure deletes rows here — downstream reads skip change commits)."),
    ("bronze_sf_asset", "salesforce/asset", "json", "SALESFORCE", "Id STRING, SerialNumber STRING",
     "Salesforce Asset (installed devices)."),
    ("bronze_sf_case", "salesforce/case", "json", "SALESFORCE",
     "Id STRING, CaseNumber STRING, Device_Serial__c STRING, Lot_Number__c STRING", "Salesforce Case."),
    ("bronze_sf_implant", "salesforce/implant", "json", "SALESFORCE",
     "Id STRING, Device_Serial__c STRING, Patient_MRN__c STRING, Patient_Birth_Year__c INT",
     "Salesforce implant registry custom object (PHI: MRN, initials, birth year — tokenized in silver)."),
    ("bronze_mes_production_order", "mes/production_order", "parquet", "MES", None, "MES production orders."),
    ("bronze_mes_genealogy", "mes/genealogy", "parquet", "MES", None, "MES component consumption (genealogy)."),
    ("bronze_mes_process_measurement", "mes/process_measurement", "parquet", "MES", None,
     "MES in-process measurements (SPC data)."),
    ("bronze_mes_serial_assignment", "mes/serial_assignment", "parquet", "MES", None,
     "MES serial assignment with UDI (DI = GTIN-14, PI = (11)(17)(10)(21)) and final test."),
    ("bronze_iot_telemetry", "iot/telemetry", "json", "IOT", TELEMETRY_HINTS,
     "IoT device telemetry (NDJSON gzip, one file per day; nested metrics / alarms / connectivity / geo)."),
    ("bronze_qms_complaint", "qms/complaint", "json", "QMS", "serial_number STRING, sf_case_id STRING",
     "QMS complaint records."),
    ("bronze_qms_ncr", "qms/ncr", "csv", "QMS", None, "QMS nonconformance reports."),
    ("bronze_qms_capa", "qms/capa", "csv", "QMS", None, "QMS CAPA records."),
    ("bronze_qms_recall", "qms/recall", "json", "QMS", None, "QMS recalls / field actions (arrays of lots, firmware, countries)."),
    ("bronze_qms_supplier_coa", "qms/supplier_coa", "csv", "QMS", None, "Supplier certificates of analysis."),
]
REFS = [
    ("ref_country", "ref/country", "Countries: ISO code, name, region, GDPR scope."),
    ("ref_product", "ref/product", "Product families: classes, connectivity, plant."),
    ("ref_failure_mode", "ref/failure_mode", "Complaint failure-mode taxonomy."),
    ("ref_alarm_code", "ref/alarm_code", "Device alarm codes and their rule family."),
]


def _bronze(table: str, folder: str, fmt: str, system: str, hints: str | None, comment: str) -> None:
    @dp.table(name=C.bronze_t(table), comment=f"{comment} Synthetic data.",
              table_properties={"quality": "bronze", "source_system": system})
    def _ingest():
        r = (spark.readStream.format("cloudFiles")
             .option("cloudFiles.format", fmt)
             .option("cloudFiles.schemaEvolutionMode", "addNewColumns")
             .option("rescuedDataColumn", "_rescued_data"))
        if fmt == "csv":
            r = r.option("header", "true").option("cloudFiles.inferColumnTypes", "false")
        if fmt == "json":
            r = r.option("cloudFiles.inferColumnTypes", "true")
        if hints:
            r = r.option("cloudFiles.schemaHints", hints)
        return (r.load(f"{C.landing}/{folder}/")
                .select("*", F.col("_metadata.file_path").alias("_ingest_file"),
                        F.current_timestamp().alias("_ingest_ts"), F.lit(system).alias("_source_system")))


def _ref(table: str, folder: str, comment: str) -> None:
    @dp.materialized_view(name=C.bronze_t(table), comment=f"{comment} Synthetic data.")
    def _load():
        return (spark.read.format("csv").option("header", "true").option("inferSchema", "true")
                .load(f"{C.landing}/{folder}/")
                .select("*", F.col("_metadata.file_path").alias("_ingest_file"),
                        F.current_timestamp().alias("_ingest_ts"), F.lit("REF").alias("_source_system")))


for _t, _f, _fmt, _sys, _h, _c in SOURCES:
    _bronze(_t, _f, _fmt, _sys, _h, _c)
for _t, _f, _c in REFS:
    _ref(_t, _f, _c)
