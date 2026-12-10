"""PII handling for silver: keyed SHA-256 tokens, age bands, narrative redaction (CONTRACT §5, HIPAA / GDPR).

Token = ``sha2(concat(<key>, '|', <value>), 256)`` where ``<key>`` is the secret ``pii-token-key`` of the
project's secret scope, read with the SQL ``secret(scope, key)`` function inside the pipeline (the value never
appears in code, configuration or logs). Same input + same key -> same token, so tokens join across tables while
the raw identifier (MRN, contact id) lives only in the row-filtered ``silver_pii_vault``.

``keyed_sha256`` is the pure-Python twin used by the offline tests.
"""
from __future__ import annotations

import hashlib

from synthetic import calibration as cal

AGE_BANDS = ((0, 50, "<50"), (50, 60, "50-59"), (60, 70, "60-69"), (70, 80, "70-79"), (80, 200, "80+"))
EMAIL_RE = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
PHONE_RE = r"\+?[0-9][0-9 ()-]{7,}[0-9]"
MRN_RE = r"(?i)MRN\s*[0-9]{6,}"
NAME_RE = r"(Reported by|Contact|reported by) [A-Z][a-z]+ [A-Z][A-Za-z' -]+?(?=[,.]| for| phone)"


def key_sql(scope: str, key: str = cal.TOKEN_SECRET_KEY) -> str:
    s = scope.replace("'", "''")
    k = key.replace("'", "''")
    return f"secret('{s}', '{k}')"


def token_sql(value_sql: str, key_expr_sql: str) -> str:
    """SQL expression: keyed SHA-256 token of ``value_sql`` (null in -> null out)."""
    return f"CASE WHEN {value_sql} IS NULL THEN NULL ELSE sha2(concat({key_expr_sql}, '|', {value_sql}), 256) END"


def token_col(value_sql: str, key_expr_sql: str):
    from pyspark.sql import functions as F

    return F.expr(token_sql(value_sql, key_expr_sql))


def keyed_sha256(value: str, key: str) -> str:
    return hashlib.sha256(f"{key}|{value}".encode("utf-8")).hexdigest()


def age_band_sql(birth_year_sql: str, reference_year: int) -> str:
    age = f"({reference_year} - CAST({birth_year_sql} AS INT))"
    parts = " ".join(f"WHEN {age} >= {lo} AND {age} < {hi} THEN '{lab}'" for lo, hi, lab in AGE_BANDS)
    return f"CASE WHEN {birth_year_sql} IS NULL THEN NULL {parts} END"


def redact_col(col):
    """Column expression: narrative with names, e-mails, phone numbers and MRNs replaced by [NAME] / [EMAIL] / [PHONE] / [REDACTED] tags."""
    from pyspark.sql import functions as F

    c = F.regexp_replace(col, NAME_RE, "$1 [NAME]")
    c = F.regexp_replace(c, EMAIL_RE, "[EMAIL]")
    c = F.regexp_replace(c, MRN_RE, "MRN [REDACTED]")
    c = F.regexp_replace(c, PHONE_RE, "[PHONE]")
    return c
