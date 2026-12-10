"""GS1 UDI parsing for the device lookup (FDA UDI rule 21 CFR 801 Subpart B / EU MDR Art. 27 UDI carriers).

Accepted forms:

* Human-readable interpretation with parentheses: ``(01)00812345678905(11)260115(17)310115(10)FL-IP400-26-0141(21)SN1``
* Element string with GS (``\\x1d``) — or the printable ``<GS>`` / ``|`` stand-ins — after variable-length fields, with
  an optional symbology identifier (``]d2``, ``]C1``, ``]Q3``): ``0100812345678905…10FL-…\\x1d21SN1``

Application identifiers: ``01`` UDI-DI (GTIN-14, fixed 14), ``11`` production date and ``17`` expiry (YYMMDD, fixed 6),
``10`` lot and ``21`` serial (UDI-PI, variable ≤ 20). The GTIN-14 check digit is verified (``di_valid``).
:func:`parse` returns ``None`` for anything that is not a UDI (a plain serial or lot id).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

FIXED = {"01": 14, "11": 6, "17": 6}
VARIABLE = {"10": 20, "21": 20}
_HRI = re.compile(r"\((\d{2})\)([^()]*)")
_SYMBOLOGY = re.compile(r"^\][A-Za-z]\d")
GS = "\x1d"


def gtin_check_digit_ok(gtin: str) -> bool:
    """GS1 mod-10 check digit of a GTIN-14 (weights 3,1,3,… from the right, excluding the check digit)."""
    if not re.fullmatch(r"\d{14}", gtin or ""):
        return False
    digits = [int(c) for c in gtin]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def _yymmdd(v: str) -> str | None:
    if not re.fullmatch(r"\d{6}", v or ""):
        return None
    yy, mm, dd = int(v[:2]), int(v[2:4]), int(v[4:])
    try:
        # GS1: DD = 00 means "last day of the month"; years 00–49 → 2000s, 50–99 → 1900s (GS1 GenSpec 7.12)
        year = 2000 + yy if yy < 50 else 1900 + yy
        if dd == 0:
            nxt = dt.date(year + (mm == 12), mm % 12 + 1, 1)
            return (nxt - dt.timedelta(days=1)).isoformat()
        return dt.date(year, mm, dd).isoformat()
    except ValueError:
        return None


def _element_string(s: str) -> dict[str, str] | None:
    s = _SYMBOLOGY.sub("", s).replace("<GS>", GS).replace("|", GS)
    out: dict[str, str] = {}
    i = 0
    while i < len(s):
        if s[i] == GS:
            i += 1
            continue
        ai = s[i:i + 2]
        if ai in FIXED:
            n = FIXED[ai]
            val = s[i + 2:i + 2 + n]
            if len(val) != n or not val.isdigit():
                return None
            out[ai] = val
            i += 2 + n
        elif ai in VARIABLE:
            end = s.find(GS, i + 2)
            end = len(s) if end < 0 else end
            val = s[i + 2:end]
            if not val or len(val) > VARIABLE[ai]:
                return None
            out[ai] = val
            i = end
        else:
            return None
    return out


def parse(text: Any) -> dict[str, Any] | None:
    """``{di, di_valid, mfg_date, expiry_date, lot, serial, raw}`` or None when ``text`` is not a GS1 UDI."""
    s = str(text or "").strip()
    if not s:
        return None
    fields: dict[str, str] | None
    if s.startswith("("):
        pairs = _HRI.findall(s)
        if not pairs or "".join(f"({a}){v}" for a, v in pairs) != s:
            return None
        fields = {a: v.strip() for a, v in pairs if a in FIXED or a in VARIABLE}
        if len(fields) != len(pairs):
            return None
        for a, v in fields.items():
            if a in FIXED and (len(v) != FIXED[a] or not v.isdigit()):
                return None
            if a in VARIABLE and (not v or len(v) > VARIABLE[a]):
                return None
    elif re.match(r"^(\][A-Za-z]\d)?01\d{14}", s):
        fields = _element_string(s)
    else:
        return None
    if not fields or "01" not in fields:
        return None
    di = fields["01"]
    return {"di": di, "di_valid": gtin_check_digit_ok(di), "mfg_date": _yymmdd(fields.get("11", "")),
            "expiry_date": _yymmdd(fields.get("17", "")), "lot": fields.get("10"), "serial": fields.get("21"),
            "raw": s}


def format_hri(di: str, serial: str | None = None, lot: str | None = None, mfg_date: str | None = None,
               expiry_date: str | None = None) -> str:
    """The human-readable UDI for a device (inverse of :func:`parse`, dates as YYMMDD)."""
    def yymmdd(d: str | None) -> str:
        return d[2:4] + d[5:7] + d[8:10] if d and len(d) >= 10 else ""
    parts = [f"(01){di}"]
    if yymmdd(mfg_date):
        parts.append(f"(11){yymmdd(mfg_date)}")
    if yymmdd(expiry_date):
        parts.append(f"(17){yymmdd(expiry_date)}")
    if lot:
        parts.append(f"(10){lot}")
    if serial:
        parts.append(f"(21){serial}")
    return "".join(parts)
