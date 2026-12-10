"""Data-quality rules of the silver layer and the quarantine helper (CONTRACT §5).

Every rule is named ``<entity>_<rule>`` and is a SQL boolean over the *prepared* (typed) silver columns. Rules are
wrapped null-safe (``coalesce((rule), false)``) so the Lakeflow expectation and the quarantine flow agree exactly on
which rows fail. Actions:

    drop   ``@dp.expect_all_or_drop`` on the silver dataset + the failing rows appended to ``silver_quarantine``
    flag   ``@dp.expect_all`` (row kept, flagged in the data) + a copy appended to ``silver_quarantine``
    warn   ``@dp.expect_all`` only (metric in the event log; nothing quarantined)

``quarantine_rows`` turns a prepared DataFrame (batch or streaming) into ``silver_quarantine`` rows:
``source_table, rule_name, record_json, _ingest_file, quarantined_at`` — one row per (record, failed rule).
"""
from __future__ import annotations

from synthetic import calibration as cal

ISO_COUNTRIES = tuple(c[0] for c in cal.COUNTRIES)
_ISO = ", ".join(f"'{c}'" for c in ISO_COUNTRIES)
FUTURE_LIMIT = f"greatest(TIMESTAMP'{cal.AS_OF_ISO.replace('T', ' ').rstrip('Z')}', current_timestamp()) + INTERVAL 1 DAY"

# entity -> {rule_name: (sql, action)}
RULES: dict[str, dict[str, tuple[str, str]]] = {
    "silver_material": {
        "material_id_not_null": ("material_id IS NOT NULL", "drop"),
        "material_type_valid": ("material_type IN ('ROH', 'HALB', 'FERT')", "drop"),
        "material_fert_gtin_valid": ("material_type <> 'FERT' OR gtin_valid", "flag"),
    },
    "silver_supplier": {"supplier_id_not_null": ("supplier_id IS NOT NULL", "drop")},
    "silver_customer": {
        "customer_id_not_null": ("customer_id IS NOT NULL", "drop"),
        "customer_type_valid": ("customer_type IN ('HOSP', 'IDN', 'DIST', 'CLIN') OR change_type = 'D'", "drop"),
        "customer_country_valid": (f"country_code IN ({_ISO}) OR change_type = 'D'", "drop"),
    },
    "silver_account": {
        "account_id_not_null": ("account_id IS NOT NULL", "drop"),
        "account_country_valid": (f"country_code IN ({_ISO})", "flag"),
    },
    "silver_contact": {
        "contact_id_not_null": ("contact_id IS NOT NULL", "drop"),
        "contact_account_not_null": ("account_id IS NOT NULL", "drop"),
    },
    "silver_lot": {
        "lot_id_not_null": ("lot_id IS NOT NULL", "drop"),
        "lot_material_not_null": ("material_id IS NOT NULL", "drop"),
    },
    "silver_genealogy": {
        "genealogy_ids_not_null": ("assembly_lot_id IS NOT NULL AND component_lot_id IS NOT NULL", "drop"),
        "genealogy_no_self_loop": ("assembly_lot_id <> component_lot_id", "drop"),
        "genealogy_qty_positive": ("qty_consumed > 0", "drop"),
    },
    "silver_serial": {
        "serial_number_not_null": ("serial_number IS NOT NULL", "drop"),
        "serial_lot_not_null": ("lot_id IS NOT NULL", "drop"),
        "serial_udi_check_digit": ("gtin_check_ok", "flag"),
    },
    "silver_delivery_serial": {
        "delivery_serial_not_null": ("serial_number IS NOT NULL AND delivery_id IS NOT NULL", "drop"),
    },
    "silver_asset": {"asset_serial_not_null": ("serial_number IS NOT NULL", "drop")},
    "silver_implant": {
        "implant_serial_not_null": ("serial_number IS NOT NULL", "drop"),
        "implant_date_not_null": ("implant_date IS NOT NULL", "drop"),
    },
    "silver_case": {"case_id_not_null": ("case_id IS NOT NULL", "drop")},
    "silver_complaint": {
        "complaint_id_not_null": ("complaint_id IS NOT NULL", "drop"),
        "complaint_failure_mode_not_null": ("failure_mode_code IS NOT NULL", "drop"),
        "complaint_event_before_received": ("event_date IS NULL OR event_date <= received_date", "warn"),
    },
    "silver_ncr": {"ncr_id_not_null": ("ncr_id IS NOT NULL", "drop")},
    "silver_capa": {"capa_id_not_null": ("capa_id IS NOT NULL", "drop")},
    "silver_recall": {"recall_id_not_null": ("recall_id IS NOT NULL", "drop")},
    "silver_coa": {"coa_result_valid": ("result IN ('PASS', 'FAIL', 'CONCESSION')", "drop")},
    "silver_process_measurement": {
        "measurement_value_not_null": ("value IS NOT NULL", "drop"),
        "measurement_spec_consistent": ("lsl IS NULL OR usl IS NULL OR lsl <= usl", "drop"),
    },
    "silver_device_telemetry": {
        "telemetry_serial_registered": ("registered", "drop"),
        "telemetry_event_time_parsed": ("event_ts IS NOT NULL", "drop"),
        "telemetry_event_time_not_future": (f"event_ts IS NULL OR event_ts <= {FUTURE_LIMIT}", "drop"),
        "telemetry_battery_v_range": ("battery_v IS NULL OR (battery_v >= 0 AND battery_v <= 20)", "drop"),
    },
}
SOURCE_SYSTEM = {"sap": "SAP", "sf": "SALESFORCE", "mes": "MES", "iot": "IOT", "qms": "QMS", "ref": "REF"}


def null_safe(sql: str) -> str:
    return f"coalesce(({sql}), false)"


def expectations(entity: str, actions: tuple[str, ...]) -> dict[str, str]:
    """{rule_name: null-safe sql} of the entity's rules with one of ``actions``."""
    return {k: null_safe(s) for k, (s, act) in RULES[entity].items() if act in actions}


def quarantine_rules(entity: str) -> dict[str, str]:
    return expectations(entity, ("drop", "flag"))


def source_system(source_table: str) -> str:
    part = source_table.split("_")[1] if source_table.startswith("bronze_") else source_table.split("_")[0]
    return SOURCE_SYSTEM.get(part, "OTHER")


def quarantine_rows(df, rules: dict[str, str], source_table: str, record_cols: list[str] | None = None):
    """Rows of ``df`` failing any rule -> silver_quarantine shape (one row per failed rule)."""
    from pyspark.sql import functions as F

    cols = record_cols or [c for c in df.columns if not c.startswith("__")]
    failed = F.filter(F.array(*[F.when(~F.expr(sql), F.lit(name)) for name, sql in rules.items()]),
                      lambda x: x.isNotNull())
    ingest = F.col("_ingest_file") if "_ingest_file" in df.columns else F.lit(None).cast("string")
    return (df.select(F.to_json(F.struct(*[F.col(c) for c in cols])).alias("record_json"),
                      ingest.alias("_ingest_file"), failed.alias("_failed"))
            .where(F.size("_failed") > 0)
            .select(F.lit(source_table).alias("source_table"), F.explode("_failed").alias("rule_name"),
                    "record_json", "_ingest_file", F.current_timestamp().alias("quarantined_at")))


def split_sql(text: str) -> list[str]:
    """Split a SQL script on top-level ``;`` (quotes, backticks and ``--`` comments respected)."""
    out, buf = [], []
    i, n = 0, len(text)
    quote = None
    while i < n:
        ch = text[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                if i + 1 < n and text[i + 1] == quote:     # doubled quote escape
                    buf.append(text[i + 1])
                    i += 1
                else:
                    quote = None
        elif ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
        elif ch == "-" and i + 1 < n and text[i + 1] == "-":
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif ch == ";":
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
        else:
            buf.append(ch)
        i += 1
    s = "".join(buf).strip()
    if s:
        out.append(s)
    return out
