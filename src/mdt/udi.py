"""GS1 UDI helpers: GTIN-14 check digit and GS1 application-identifier parsing ``(01)(11)(17)(10)(21)``.

Pure Python for the generator and tests, plus PySpark column expressions for the pipeline (``silver_serial``).
GS1 check digit: weights 3,1,3,1,... from the rightmost data digit; check = (10 - sum mod 10) mod 10.
"""
from __future__ import annotations

import datetime as _dt
import re

AIS = ("01", "11", "17", "10", "21")
_AI_RE = re.compile(r"\((\d{2})\)([^()]*)")


def gtin_check_digit(body: str) -> int:
    """Check digit for the 13 data digits of a GTIN-14 (any length of data digits works)."""
    if not body.isdigit():
        raise ValueError(f"GTIN body must be digits: {body!r}")
    total = 0
    for i, ch in enumerate(reversed(body)):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10


def gtin14(body13: str) -> str:
    if len(body13) != 13:
        raise ValueError("GTIN-14 body must have 13 digits")
    return body13 + str(gtin_check_digit(body13))


def gtin_valid(gtin: str | None) -> bool:
    return bool(gtin) and len(gtin) == 14 and gtin.isdigit() and gtin_check_digit(gtin[:13]) == int(gtin[13])


def build_udi(gtin: str, mfg: _dt.date, expiry: _dt.date, lot: str, serial: str) -> str:
    return f"(01){gtin}{production_identifier(mfg, expiry, lot, serial)}"


def production_identifier(mfg: _dt.date, expiry: _dt.date, lot: str, serial: str) -> str:
    return f"(11){mfg:%y%m%d}(17){expiry:%y%m%d}(10){lot}(21){serial}"


def parse_udi(udi: str) -> dict[str, str]:
    """``(01)…(11)…(17)…(10)…(21)…`` -> ``{"01": gtin, "11": yymmdd, ...}`` (unknown AIs kept)."""
    return {ai: val for ai, val in _AI_RE.findall(udi or "")}


def yymmdd(s: str | None) -> _dt.date | None:
    if not s or len(s) != 6 or not s.isdigit():
        return None
    yy, mm, dd = int(s[:2]), int(s[2:4]), int(s[4:])
    try:
        return _dt.date(2000 + yy, mm, dd if dd else 1)
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------------------ PySpark
def spark_gtin_valid(col):
    """Column expression: True when ``col`` is a 14-digit GTIN with a correct GS1 check digit."""
    from pyspark.sql import functions as F

    digits = [F.substring(col, i + 1, 1).cast("int") for i in range(13)]
    weighted = None
    for i, d in enumerate(digits):
        w = 3 if (12 - i) % 2 == 0 else 1          # rightmost data digit (index 12) gets weight 3
        term = d * F.lit(w)
        weighted = term if weighted is None else weighted + term
    check = (F.lit(10) - weighted % 10) % 10
    return (F.length(col) == 14) & col.rlike("^[0-9]{14}$") & (check == F.substring(col, 14, 1).cast("int"))


def spark_ai(udi_col, ai: str):
    """Column expression extracting the value of GS1 application identifier ``ai`` from a bracketed UDI string."""
    from pyspark.sql import functions as F

    return F.nullif(F.regexp_extract(udi_col, r"\(" + ai + r"\)([^()]*)", 1), F.lit(""))


def spark_yymmdd(col):
    from pyspark.sql import functions as F

    return F.to_date(F.concat(F.lit("20"), col), "yyyyMMdd")
