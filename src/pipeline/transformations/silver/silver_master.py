"""Silver master data: materials, suppliers, customers (AUTO CDC SCD Type 2), Salesforce accounts and contacts
(AUTO CDC SCD Type 1 with UC column masks), the row-filtered PII vault and the quarantine target (CONTRACT §5).

PII: customer street / phone / e-mail and contact names / e-mail / phone go to ``silver_pii_vault`` (row filter
``fn_pii_vault_filter``). ``silver_contact`` keeps business contact attributes under column masks
(``fn_mask_name`` / ``fn_mask_email`` / ``fn_mask_phone``) plus a keyed SHA-256 ``contact_token``. Readers of
``bronze_sf_contact`` skip change commits (GDPR erasure deletes rows there).
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion, tokenize, udi
from mdt.medallion import CDF, country_sql, expect, latest, quarantine_flow

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)
KEY = tokenize.key_sql(C.secret_scope)
QUAR = C.silver_t("silver_quarantine")

dp.create_streaming_table(
    name=QUAR,
    comment="Records rejected by silver expectations (drop) or copied for stewardship (flag), one row per failed "
            "rule: source table, expectation name, the record as JSON, source file. Synthetic data.",
    schema="source_table STRING COMMENT 'Bronze source table.', "
           "rule_name STRING COMMENT 'Expectation name (<entity>_<rule>).', "
           "record_json STRING COMMENT 'The prepared record as JSON.', "
           "_ingest_file STRING COMMENT 'Landing file.', "
           "quarantined_at TIMESTAMP COMMENT 'When the record was quarantined.'",
    table_properties=CDF)


# ------------------------------------------------------------------------------------------------ material
def prep_material(df):
    gtin = F.expr("nullif(trim(EAN11), '')")
    return df.select(
        F.col("MATNR").alias("material_id"), F.col("MAKTX").alias("material_desc"),
        F.col("MTART").alias("material_type"), F.col("MATKL").alias("material_group"), F.col("MEINS").alias("uom"),
        F.expr("nullif(PRDHA, '')").alias("product_code"), gtin.alias("gtin"),
        F.coalesce(udi.spark_gtin_valid(gtin), F.lit(False)).alias("gtin_valid"),
        F.expr("nullif(LIFNR, '')").alias("default_supplier_id"), F.to_date("ERSDA").alias("created_date"),
        "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_material"), table_properties=CDF,
                      comment="SAP material master (SCD Type 1: latest extract per material). Synthetic data.")
@expect(dp, "silver_material")
def silver_material():
    return latest(prep_material(spark.read.table(C.bronze_t("bronze_sap_mara"))), ["material_id"], ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_material", "bronze_sap_mara", prep_material)


# ------------------------------------------------------------------------------------------------ supplier
def prep_supplier(df):
    return df.select(F.col("LIFNR").alias("supplier_id"), F.col("NAME1").alias("supplier_name"),
                     F.upper("LAND1").alias("country_code"), F.col("ORT01").alias("city"),
                     F.col("KTOKK").alias("account_group"),
                     (F.coalesce(F.col("SPERR"), F.lit("")) == "X").alias("blocked"), "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_supplier"), table_properties=CDF,
                      comment="SAP vendor master (fictional suppliers). Synthetic data.")
@expect(dp, "silver_supplier")
def silver_supplier():
    return latest(prep_supplier(spark.read.table(C.bronze_t("bronze_sap_lfa1"))), ["supplier_id"], ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_supplier", "bronze_sap_lfa1", prep_supplier)


# ------------------------------------------------------------------------------------------------ customer (SCD2)
def prep_customer(df):
    return df.select(
        F.col("KUNNR").alias("customer_id"), F.col("NAME1").alias("customer_name"),
        F.col("KTOKD").alias("customer_type"), F.expr(country_sql("LAND1")).alias("country_code"),
        F.col("ORT01").alias("city"), F.col("PSTLZ").alias("postal_code"),
        (F.coalesce(F.col("LOEVM"), F.lit("")) == "X").alias("deletion_flag"),
        F.upper("CHANGE_TYPE").alias("change_type"), F.to_timestamp("CHANGED_AT").alias("changed_at"),
        "_ingest_file", "_ingest_ts")


@dp.temporary_view(name="kna1_changes")
@expect(dp, "silver_customer")
def kna1_changes():
    return prep_customer(spark.readStream.table(C.bronze_t("bronze_sap_kna1")))


dp.create_streaming_table(
    name=C.silver_t("silver_customer"), table_properties=CDF,
    comment="Customers as SCD Type 2 (AUTO CDC from SAP KNA1 change files; CHANGE_TYPE D closes the current "
            "version). __START_AT / __END_AT bound each version; no street, phone or e-mail (PII vault). "
            "Synthetic data.")
dp.create_auto_cdc_flow(
    target=C.silver_t("silver_customer"), source="kna1_changes", keys=["customer_id"], sequence_by="changed_at",
    stored_as_scd_type=2, apply_as_deletes=F.expr("change_type = 'D'"),
    except_column_list=["change_type", "_ingest_file", "_ingest_ts"],
    track_history_except_column_list=["changed_at"])
quarantine_flow(dp, spark, C, "silver_customer", "bronze_sap_kna1", prep_customer)


# ------------------------------------------------------------------------------------------------ account (SCD1)
def prep_account(df):
    return df.select(
        F.col("Id").alias("account_id"), F.col("Name").alias("account_name"),
        F.col("SAP_Customer_Number__c").alias("customer_id"), F.col("Type").alias("account_type"),
        F.col("BillingCountry").alias("billing_country_raw"),
        F.expr(country_sql("BillingCountry")).alias("country_code"), F.col("BillingCity").alias("city"),
        F.col("Region__c").alias("region"), F.col("IsDeleted").cast("boolean").alias("is_deleted"),
        F.to_timestamp("LastModifiedDate").alias("last_modified_ts"), "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_account"), table_properties=CDF,
                      comment="Salesforce accounts (SCD Type 1) linked to SAP customers; BillingCountry conformed "
                              "to ISO alpha-2 (UK -> GB, lower case -> upper). Synthetic data.")
@expect(dp, "silver_account")
def silver_account():
    return latest(prep_account(spark.read.table(C.bronze_t("bronze_sf_account"))), ["account_id"],
                  ["last_modified_ts", "_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_account", "bronze_sf_account", prep_account)


# ------------------------------------------------------------------------------------------------ contact (SCD1, masks)
def prep_contact(df):
    return df.select(
        F.col("Id").alias("contact_id"), F.col("AccountId").alias("account_id"),
        tokenize.token_col("Id", KEY).alias("contact_token"),
        F.col("FirstName").alias("first_name"), F.col("LastName").alias("last_name"), F.col("Email").alias("email"),
        F.col("Phone").alias("phone"), F.col("Title").alias("title"),
        F.expr(country_sql("MailingCountry")).alias("country_code"),
        F.col("GDPR_Consent__c").cast("boolean").alias("gdpr_consent"),
        F.coalesce(F.col("IsDeleted").cast("boolean"), F.lit(False)).alias("is_deleted"),
        F.to_timestamp("LastModifiedDate").alias("last_modified_ts"), "_ingest_file", "_ingest_ts")


@dp.temporary_view(name="contact_changes")
@expect(dp, "silver_contact")
def contact_changes():
    return prep_contact(spark.readStream.option("skipChangeCommits", "true")
                        .table(C.bronze_t("bronze_sf_contact")))


_N = C.gov_fn("fn_mask_name")
dp.create_streaming_table(
    name=C.silver_t("silver_contact"), table_properties=CDF,
    comment="Salesforce business contacts (AUTO CDC SCD Type 1). Names, e-mail and phone carry UC column masks; "
            "contact_token = keyed SHA-256 of the contact id. Synthetic data.",
    schema=("contact_id STRING COMMENT 'Salesforce contact id.', account_id STRING COMMENT 'Salesforce account.', "
            "contact_token STRING COMMENT 'Keyed SHA-256 token of the contact id.', "
            f"first_name STRING COMMENT 'First name (masked).' MASK {_N}, "
            f"last_name STRING COMMENT 'Last name (masked).' MASK {_N}, "
            f"email STRING COMMENT 'E-mail (masked).' MASK {C.gov_fn('fn_mask_email')}, "
            f"phone STRING COMMENT 'Phone (masked).' MASK {C.gov_fn('fn_mask_phone')}, "
            "title STRING COMMENT 'Job title.', country_code STRING COMMENT 'ISO country.', "
            "gdpr_consent BOOLEAN COMMENT 'Marketing consent recorded in Salesforce.', "
            "is_deleted BOOLEAN COMMENT 'Salesforce soft delete.', "
            "last_modified_ts TIMESTAMP COMMENT 'Salesforce LastModifiedDate.'"))
dp.create_auto_cdc_flow(
    target=C.silver_t("silver_contact"), source="contact_changes", keys=["contact_id"],
    sequence_by="last_modified_ts", stored_as_scd_type=1, apply_as_deletes=F.expr("is_deleted = true"),
    except_column_list=["_ingest_file", "_ingest_ts"])
quarantine_flow(dp, spark, C, "silver_contact", "bronze_sf_contact", prep_contact, skip_change_commits=True)


# ------------------------------------------------------------------------------------------------ PII vault
dp.create_streaming_table(
    name=C.silver_t("silver_pii_vault"), table_properties=CDF,
    comment="PII vault: one row per (token, attribute) for contacts, customers' address data and implant patients. "
            "Row filter fn_pii_vault_filter: privacy readers only. Synthetic data.",
    schema=("token STRING COMMENT 'Keyed SHA-256 token (contact id / customer id / MRN).', "
            "pii_class STRING COMMENT 'CONTACT | PATIENT.', subject_id STRING COMMENT 'Data subject id.', "
            "attribute STRING COMMENT 'Attribute name.', value STRING COMMENT 'Clear value.', "
            "source_table STRING COMMENT 'Bronze source table.'"),
    row_filter=f"ROW FILTER {C.gov_fn('fn_pii_vault_filter')} ON (pii_class)")


def _vault(df, token_value_sql: str, subject_sql: str, pii_class: str, attrs: dict, source: str):
    stack = ", ".join(f"'{k}', CAST({v} AS STRING)" for k, v in attrs.items())
    return (df.select(tokenize.token_col(token_value_sql, KEY).alias("token"), F.lit(pii_class).alias("pii_class"),
                      F.expr(subject_sql).alias("subject_id"),
                      F.expr(f"stack({len(attrs)}, {stack}) AS (attribute, value)"))
            .where("value IS NOT NULL").withColumn("source_table", F.lit(source)))


@dp.append_flow(target=C.silver_t("silver_pii_vault"), name="vault_contacts")
def vault_contacts():
    df = spark.readStream.option("skipChangeCommits", "true").table(C.bronze_t("bronze_sf_contact"))
    return _vault(df, "Id", "Id", "CONTACT", {"first_name": "FirstName", "last_name": "LastName", "email": "Email",
                                              "phone": "Phone"}, "bronze_sf_contact") \
        .dropDuplicates(["subject_id", "attribute", "value"])


@dp.append_flow(target=C.silver_t("silver_pii_vault"), name="vault_customers")
def vault_customers():
    df = spark.readStream.table(C.bronze_t("bronze_sap_kna1")).where("CHANGE_TYPE IN ('I', 'U')")
    return _vault(df, "KUNNR", "KUNNR", "CONTACT", {"street": "STRAS", "phone": "TELF1", "email": "SMTP_ADDR"},
                  "bronze_sap_kna1").dropDuplicates(["subject_id", "attribute", "value"])


@dp.append_flow(target=C.silver_t("silver_pii_vault"), name="vault_patients")
def vault_patients():
    df = spark.readStream.table(C.bronze_t("bronze_sf_implant"))
    return _vault(df, "Patient_MRN__c", "Patient_MRN__c", "PATIENT",
                  {"mrn": "Patient_MRN__c", "initials": "Patient_Initials__c",
                   "birth_year": "Patient_Birth_Year__c", "sex": "Patient_Sex__c"}, "bronze_sf_implant") \
        .dropDuplicates(["subject_id", "attribute", "value"])
