"""Silver commercial: delivery serials (deduplicated, point-in-time customer), Salesforce assets (orphan flag),
implants (patient tokenized — no MRN, initials or surgeon) and cases (narrative redacted) (CONTRACT §5).
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion, tokenize
from mdt.medallion import CDF, expect, latest, quarantine_flow
from synthetic import calibration as cal

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)
KEY = tokenize.key_sql(C.secret_scope)


# ------------------------------------------------------------------------------------------------ delivery serials
def prep_delivery_serial(df):
    return df.select(F.col("VBELN").alias("delivery_id"), F.col("POSNR").alias("delivery_item"),
                     F.col("MATNR").alias("material_id"), F.col("CHARG").alias("lot_id"),
                     F.col("SERNR").alias("serial_number"), "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_delivery_serial"), table_properties=CDF,
                      comment="One row per shipped serial: SAP delivery x serial numbers (duplicate serial rows "
                              "removed) with the ship-to customer version valid at the ship date (SCD2 "
                              "point-in-time join). Synthetic data.")
@expect(dp, "silver_delivery_serial")
def silver_delivery_serial():
    ser = (prep_delivery_serial(spark.read.table(C.bronze_t("bronze_sap_serials")))
           .dropDuplicates(["delivery_id", "delivery_item", "material_id", "lot_id", "serial_number"]))
    dl = latest(spark.read.table(C.bronze_t("bronze_sap_deliveries")), ["VBELN", "POSNR"], ["_ingest_ts"]).select(
        F.col("VBELN").alias("delivery_id"), F.col("POSNR").alias("delivery_item"), F.col("KUNNR").alias("customer_id"),
        F.col("VSTEL").alias("ship_from_dc"), F.to_date("WADAT_IST").alias("ship_date"),
        F.col("LFIMG").cast("int").alias("delivery_qty"), F.upper("LAND1").alias("ship_to_country"))
    cust = spark.read.table(C.silver_t("silver_customer")).select(
        "customer_id", F.col("customer_name"), "customer_type", F.col("country_code").alias("customer_country"),
        F.col("__START_AT").alias("customer_version_from"), F.col("__END_AT").alias("_end"))
    j = ser.drop("_ingest_file", "_ingest_ts").join(dl, ["delivery_id", "delivery_item"], "left")
    at = F.to_timestamp(F.col("ship_date")) + F.expr("INTERVAL 12 HOURS")
    pit = (j.alias("d").join(cust.alias("c"), (F.col("d.customer_id") == F.col("c.customer_id")) &
                             (at >= F.col("c.customer_version_from")) &
                             (F.col("c._end").isNull() | (at < F.col("c._end"))), "left")
           .select("d.*", "c.customer_name", "c.customer_type", "c.customer_country", "c.customer_version_from"))
    return pit.withColumn("country_code", F.coalesce("ship_to_country", "customer_country"))


quarantine_flow(dp, spark, C, "silver_delivery_serial", "bronze_sap_serials", prep_delivery_serial)


# ------------------------------------------------------------------------------------------------ assets
def prep_asset(df):
    return df.select(F.col("Id").alias("asset_id"), F.col("AccountId").alias("account_id"),
                     F.col("SerialNumber").alias("serial_number"), F.col("Product_Code__c").alias("product_code"),
                     F.to_date("InstallDate").alias("install_date"), F.col("Status").alias("status"),
                     F.col("Firmware_Version__c").alias("firmware_version"),
                     F.to_timestamp("LastModifiedDate").alias("last_modified_ts"), "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_asset"), table_properties=CDF,
                      comment="Salesforce installed assets; orphan = serial unknown to SAP / MES (kept, flagged). "
                              "Synthetic data.")
@expect(dp, "silver_asset")
def silver_asset():
    a = latest(prep_asset(spark.read.table(C.bronze_t("bronze_sf_asset"))), ["asset_id"],
               ["last_modified_ts", "_ingest_ts"])
    known = spark.read.table(C.silver_t("silver_serial")).select("serial_number").withColumn("_k", F.lit(True))
    return a.join(known, "serial_number", "left").withColumn("orphan", F.col("_k").isNull()).drop("_k")


quarantine_flow(dp, spark, C, "silver_asset", "bronze_sf_asset", prep_asset)


# ------------------------------------------------------------------------------------------------ implants
def prep_implant(df):
    return df.select(
        F.col("Id").alias("implant_id"), F.col("Hospital_Account__c").alias("hospital_account_id"),
        F.col("Device_Serial__c").alias("serial_number"), F.col("Lot_Number__c").alias("lot_id"),
        F.to_date("Implant_Date__c").alias("implant_date"), F.col("Procedure__c").alias("procedure"),
        tokenize.token_col("Patient_MRN__c", KEY).alias("patient_token"),
        F.expr(tokenize.age_band_sql("Patient_Birth_Year__c", cal.AS_OF_DATE.year)).alias("age_band"),
        F.col("Patient_Sex__c").alias("sex"), F.to_timestamp("LastModifiedDate").alias("last_modified_ts"),
        "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_implant"), table_properties=CDF,
                      comment="Implant records: patient_token = keyed SHA-256 of the MRN (secret pii-token-key), age "
                              "band and sex only; MRN, initials and surgeon never leave bronze / the PII vault. "
                              "Synthetic data.")
@expect(dp, "silver_implant")
def silver_implant():
    return latest(prep_implant(spark.read.table(C.bronze_t("bronze_sf_implant"))), ["implant_id"],
                  ["last_modified_ts", "_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_implant", "bronze_sf_implant", prep_implant)


# ------------------------------------------------------------------------------------------------ cases
def prep_case(df):
    return df.select(
        F.col("Id").alias("case_id"), F.col("CaseNumber").alias("case_number"), F.col("AccountId").alias("account_id"),
        F.col("ContactId").alias("contact_id"), F.col("AssetId").alias("asset_id"),
        F.col("Device_Serial__c").alias("serial_number"), F.col("Lot_Number__c").alias("lot_id"),
        F.col("Type").alias("case_type"), F.col("Subject").alias("subject"),
        tokenize.redact_col(F.col("Description")).alias("description_redacted"), F.col("Origin").alias("origin"),
        F.col("Priority").alias("priority"), F.col("Status").alias("status"),
        F.col("Patient_Involved__c").cast("boolean").alias("patient_involved"),
        F.to_timestamp("CreatedDate").alias("created_ts"), F.to_timestamp("ClosedDate").alias("closed_ts"),
        "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_case"), table_properties=CDF,
                      comment="Salesforce service cases (complaint intake); narrative redacted. Synthetic data.")
@expect(dp, "silver_case")
def silver_case():
    return latest(prep_case(spark.read.table(C.bronze_t("bronze_sf_case"))), ["case_id"], ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_case", "bronze_sf_case", prep_case)
