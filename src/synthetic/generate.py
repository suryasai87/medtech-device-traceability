"""Build the synthetic MedTech world and write the landing files of CONTRACT §4.

    world = build_world(include_telemetry=True)      # deterministic for a numpy version (calibration.SEED)
    write_landing(world, "/Volumes/<catalog>/<prefix>bronze/landing")

``World.tables`` maps the landing folder (``sap/mara`` …) to a list of ``(file name, DataFrame)``; telemetry is
produced day by day (``World.telemetry_days()``) so the 2.9 M readings never sit in memory at once.
``World.units`` / ``World.lots`` / ``World.edges`` / ``World.complaints`` are the generator's own truth, used by the
offline invariant tests (never by the pipeline — the pipeline reads only the landing files).
"""
from __future__ import annotations

import datetime as _dt
import gzip
import io
import json
import math
import os
import shutil
from dataclasses import dataclass, field
from typing import Iterator

import numpy as np
import pandas as pd

from mdt import udi
from synthetic import calibration as cal
from synthetic import stories
from synthetic import telemetry_sim as sim

D = _dt.timedelta
UTC = _dt.timezone.utc
REGION = {c: r for c, _n, r, _g, _w, _ci in cal.COUNTRIES}
GDPR = {c: g for c, _n, _r, g, _w, _ci in cal.COUNTRIES}
CITIES = {c: ci for c, _n, _r, _g, _w, ci in cal.COUNTRIES}
ROH_BY = {r[0]: r for r in cal.ROH}
HALB_BY = {h[0]: h for h in cal.HALB}
SUP_NAME = {s[0]: s[1] for s in cal.SUPPLIERS}
MODE_SEV = {c: s for c, _d, s, _f in cal.FAILURE_MODES}
MODE_DESC = {c: d for c, d, _s, _f in cal.FAILURE_MODES}
EU_LIKE = {c for c, _n, r, _g, _w, _ci in cal.COUNTRIES if r in ("EU", "UK", "CH")}
ANCHOR_CAPAS = {(2025, 12), (2026, 31), (2026, 34), (2026, 36)}


def ts(d: _dt.date, hours: float = 0.0) -> _dt.datetime:
    return _dt.datetime(d.year, d.month, d.day, tzinfo=UTC) + D(hours=hours)


def iso(t: _dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_years(d: _dt.date, years: int) -> _dt.date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def pick(rng: np.random.Generator, weights: dict):
    keys = list(weights)
    p = np.array([weights[k] for k in keys], dtype=float)
    return keys[int(rng.choice(len(keys), p=p / p.sum()))]


@dataclass
class World:
    tables: dict[str, list[tuple[str, pd.DataFrame]]] = field(default_factory=dict)
    raw_json: dict[str, list[tuple[str, list[dict]]]] = field(default_factory=dict)
    units: pd.DataFrame | None = None
    lots: pd.DataFrame | None = None
    edges: pd.DataFrame | None = None
    complaints: pd.DataFrame | None = None
    fleet: list[dict] = field(default_factory=list)
    telemetry_traps: dict = field(default_factory=dict)
    facts: dict = field(default_factory=dict)
    include_telemetry: bool = True

    def telemetry_days(self) -> Iterator[tuple[_dt.date, list[dict]]]:
        """(day, NDJSON records) for every telemetry day, traps included, in event-time order per day."""
        yield from _telemetry_days(self)


# ===================================================================================================== reference
def reference() -> dict[str, pd.DataFrame]:
    return {
        "ref/country": pd.DataFrame([(c, n, r, g) for c, n, r, g, _w, _ci in cal.COUNTRIES],
                                    columns=["country_code", "country_name", "region", "gdpr_scope"]),
        "ref/product": pd.DataFrame([(k, p["family"], p["us_class"], p["eu_class"], p["connected"], p["plant"])
                                     for k, p in cal.PRODUCTS.items()],
                                    columns=["product_code", "family", "us_class", "eu_class", "connected",
                                             "plant_id"]),
        "ref/failure_mode": pd.DataFrame([(c, d, s) for c, d, s, _f in cal.FAILURE_MODES],
                                         columns=["failure_mode_code", "description", "severity"]),
        "ref/alarm_code": pd.DataFrame([(c, d, s, f) for c, d, s, f, _p, _r in cal.ALARM_CODES],
                                       columns=["alarm_code", "description", "severity", "rule_family"]),
    }


def materials() -> tuple[pd.DataFrame, dict[str, str]]:
    rows, gtins = [], {}
    for code, *_rest in cal.ROH:
        r = ROH_BY[code]
        rows.append(dict(MATNR=code, MAKTX=r[1], MTART="ROH", MATKL=r[2], MEINS=r[3], PRDHA="", EAN11="",
                         LIFNR=r[4], ERSDA="2023-03-01"))
    for m, desc, _pfx, _bom in cal.HALB:
        fam = next((c for c in cal.PRODUCTS if m.endswith("-" + c)), "")
        rows.append(dict(MATNR=m, MAKTX=desc, MTART="HALB", MATKL="SUBASSY", MEINS="EA", PRDHA=fam, EAN11="",
                         LIFNR="", ERSDA="2023-05-15"))
    for pi, (code, p) in enumerate(cal.PRODUCTS.items()):
        for vi, v in enumerate(p["variants"]):
            m = f"FG-{code}-{v}"
            g = udi.gtin14(cal.GTIN_PREFIX + f"{pi + 1:02d}{vi + 1:02d}{(pi * 7919 + vi * 104729) % 1_000_000:06d}")
            gtins[m] = g
            rows.append(dict(MATNR=m, MAKTX=f"{p['family']} variant {v}", MTART="FERT", MATKL="FINISHED",
                             MEINS="EA", PRDHA=code, EAN11=g, LIFNR="", ERSDA="2023-09-01"))
    return pd.DataFrame(rows), gtins


# ===================================================================================================== customers
def customers(rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(KNA1 rows incl. change files, versions table with valid_from / valid_to for point-in-time lookups)."""
    codes = [c[0] for c in cal.COUNTRIES]
    w = np.array([c[4] for c in cal.COUNTRIES], float)
    used = set()
    base = []
    for i in range(cal.N_CUSTOMERS):
        cid = f"C{100001 + i}"
        if cid == cal.S7["customer"]:
            base.append(dict(cid=cid, name=cal.S7["name"], type=cal.S7["type"], country=cal.S7["country_from"],
                             city=cal.S7["city_from"]))
            used.add(cal.S7["name"])
            continue
        country = codes[int(rng.choice(len(codes), p=w / w.sum()))]
        ctype = pick(rng, cal.CUSTOMER_TYPES)
        city = CITIES[country][int(rng.integers(len(CITIES[country])))]
        for _ in range(50):
            stem = cal.CUSTOMER_NAME_STEMS[int(rng.integers(len(cal.CUSTOMER_NAME_STEMS)))]
            suf = cal.CUSTOMER_SUFFIX[ctype][int(rng.integers(len(cal.CUSTOMER_SUFFIX[ctype])))]
            name = f"{stem} {suf}" if rng.random() < 0.5 else f"{city} {stem} {suf}"
            if name not in used:
                break
        used.add(name)
        base.append(dict(cid=cid, name=name, type=ctype, country=country, city=city))
    for b in base:
        b["postal"] = f"{int(rng.integers(10000, 99999))}"
        b["street"] = f"{int(rng.integers(1, 240))} {cal.STREET_NAMES[int(rng.integers(len(cal.STREET_NAMES)))]}"
        b["phone"] = f"+{cal.DIAL_CODES[b['country']]} {int(rng.integers(100, 999))} {int(rng.integers(1000, 9999))}"
        slug = "".join(ch for ch in b["name"].lower() if ch.isalnum())[:24]
        b["email"] = f"procurement@{slug}.example"
    t0 = _dt.datetime(2024, 12, 31, tzinfo=UTC)
    kna1, versions = [], []

    def row(b, ct, at, deleted=False):
        return dict(KUNNR=b["cid"], NAME1=b["name"], KTOKD=b["type"], LAND1=b["country"], ORT01=b["city"],
                    PSTLZ=b["postal"], STRAS=b["street"], TELF1=b["phone"], SMTP_ADDR=b["email"],
                    LOEVM="X" if deleted else "", CHANGE_TYPE=ct, CHANGED_AT=iso(at))

    cur = {b["cid"]: dict(b) for b in base}
    for b in base:
        kna1.append(row(b, "I", t0))
    others = [b["cid"] for b in base if b["cid"] != cal.S7["customer"]]
    changed = list(rng.choice(others, cal.S7["multi_version_customers"] - 1, replace=False)) + [cal.S7["customer"]]
    deleted = set(rng.choice([c for c in others if c not in set(changed)], cal.S7["deleted_customers"],
                             replace=False))
    events = []
    for cid in changed:
        if cid == cal.S7["customer"]:
            events.append((ts(cal.S7["moved"], 9), cid, "S7"))
            continue
        for _ in range(int(rng.integers(1, 3))):
            day = cal.WINDOW_START + D(days=int(rng.integers(30, (cal.WINDOW_END - cal.WINDOW_START).days - 7)))
            events.append((ts(day, float(rng.integers(6, 18))), cid, "CHG"))
    for cid in sorted(deleted):
        day = _dt.date(2026, 1, 15) + D(days=int(rng.integers(0, 300)))
        events.append((ts(day, 10), cid, "DEL"))
    events.sort(key=lambda e: (e[0], e[1]))
    hist = {b["cid"]: [(t0, dict(b))] for b in base}
    for at, cid, kind in events:
        b = dict(cur[cid])
        if kind == "S7":
            b.update(country=cal.S7["country_to"], city=cal.S7["city_to"], postal="3011",
                     street="Wijnhaven 61", phone=f"+31 10 {int(rng.integers(1000000, 9999999))}")
        elif kind == "DEL":
            kna1.append(row(b, "D", at, deleted=True))
            hist[cid].append((at, None))
            continue
        else:
            r = rng.random()
            if r < 0.40:                         # rebrand
                stem = cal.CUSTOMER_NAME_STEMS[int(rng.integers(len(cal.CUSTOMER_NAME_STEMS)))]
                b["name"] = f"{stem} {cal.CUSTOMER_SUFFIX[b['type']][int(rng.integers(len(cal.CUSTOMER_SUFFIX[b['type']])))]}"
            elif r < 0.85:                       # moved within the country
                b["city"] = CITIES[b["country"]][int(rng.integers(len(CITIES[b["country"]])))]
                b["postal"] = f"{int(rng.integers(10000, 99999))}"
                b["street"] = f"{int(rng.integers(1, 240))} {cal.STREET_NAMES[int(rng.integers(len(cal.STREET_NAMES)))]}"
            else:                                # reclassified
                b["type"] = "HOSP" if b["type"] != "HOSP" else "IDN"
        cur[cid] = b
        kna1.append(row(b, "U", at))
        hist[cid].append((at, dict(b)))
    vrows = []
    for cid, h in hist.items():
        for i, (start, b) in enumerate(h):
            if b is None:
                continue
            end = h[i + 1][0] if i + 1 < len(h) else None
            vrows.append(dict(cid=cid, valid_from=start, valid_to=end, **{k: b[k] for k in
                                                                          ("name", "type", "country", "city")}))
    return pd.DataFrame(kna1), pd.DataFrame(vrows)


def salesforce_accounts(rng, versions: pd.DataFrame) -> pd.DataFrame:
    cur = versions.sort_values("valid_from").groupby("cid").tail(1).sort_values("cid")
    tmap = {"HOSP": "Hospital", "IDN": "Integrated Delivery Network", "DIST": "Distributor", "CLIN": "Clinic"}
    rows = []
    for i, r in enumerate(cur.itertuples()):
        rows.append(dict(Id=f"001DEMO{i + 1:09d}", Name=r.name, SAP_Customer_Number__c=r.cid, Type=tmap[r.type],
                         BillingCountry=r.country, BillingCity=r.city, Region__c=REGION[r.country], IsDeleted=False,
                         LastModifiedDate=iso(max(r.valid_from, _dt.datetime(2025, 1, 2, tzinfo=UTC)))))
    acc = pd.DataFrame(rows)
    elig = acc[acc.BillingCountry.isin(cal.COUNTRY_ALIAS_TRAPS)].index
    trap = rng.choice(elig, cal.N_COUNTRY_TRAP_ACCOUNTS, replace=False)
    for ix in trap:
        alts = cal.COUNTRY_ALIAS_TRAPS[acc.at[ix, "BillingCountry"]]
        acc.at[ix, "BillingCountry"] = alts[int(rng.integers(len(alts)))]
    return acc


def salesforce_contacts(rng, acc: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    acc_country = dict(zip(acc.Id, acc.SAP_Customer_Number__c))
    country_of = {}
    for r in acc.itertuples():
        c = r.BillingCountry.upper()
        country_of[r.Id] = cal.COUNTRY_ALIASES.get(c, c)
    ids = list(acc.Id)
    counts = rng.multinomial(cal.N_CONTACTS - 1, np.full(len(ids), 1 / len(ids)))
    n = 0
    de_accounts = [a for a in ids if country_of[a] == cal.S6["country"]]
    for aid, k in zip(ids, counts):
        for _ in range(int(k)):
            n += 1
            fn = cal.FIRST_NAMES[int(rng.integers(len(cal.FIRST_NAMES)))]
            ln = cal.LAST_NAMES[int(rng.integers(len(cal.LAST_NAMES)))]
            c = country_of[aid]
            dom = "".join(ch for ch in acc_country[aid].lower() if ch.isalnum())
            rows.append(dict(Id=f"003DEMO{n:09d}", AccountId=aid, FirstName=fn, LastName=ln,
                             Email=f"{fn.lower()}.{ln.lower().replace(' ', '')}@{dom}-health.example",
                             Phone=f"+{cal.DIAL_CODES[c]} {int(rng.integers(100, 999))} {int(rng.integers(1000, 9999))}",
                             Title=cal.CONTACT_TITLES[int(rng.integers(len(cal.CONTACT_TITLES)))], MailingCountry=c,
                             GDPR_Consent__c=bool(rng.random() < (0.85 if GDPR[c] else 0.6)), IsDeleted=False,
                             LastModifiedDate=iso(ts(_dt.date(2025, 1, 2) + D(days=int(rng.integers(0, 90)))))))
    s6 = cal.S6
    rows.append(dict(Id=s6["contact_id"], AccountId=de_accounts[0], FirstName=s6["first_name"],
                     LastName=s6["last_name"], Email=s6["email"], Phone=s6["phone"], Title=s6["title"],
                     MailingCountry=s6["country"], GDPR_Consent__c=True, IsDeleted=False,
                     LastModifiedDate=iso(ts(_dt.date(2025, 2, 3), 10))))
    con = pd.DataFrame(rows)
    upd = con.sample(60, random_state=int(rng.integers(1 << 30))).copy()
    upd["Title"] = [cal.CONTACT_TITLES[int(rng.integers(len(cal.CONTACT_TITLES)))] for _ in range(len(upd))]
    upd["LastModifiedDate"] = [iso(ts(_dt.date(2026, 3, 1) + D(days=int(rng.integers(0, 200))), 11))
                               for _ in range(len(upd))]
    return con, upd


# ===================================================================================================== production
def fert_schedule(rng) -> pd.DataFrame:
    rows = []
    span0, span1 = _dt.date(2025, 1, 6), _dt.date(2026, 11, 24)
    for code, p in cal.PRODUCTS.items():
        n = p["lots"]
        step = (span1 - span0).days / n
        lines, lw = list(p["lines"]), np.array(list(p["lines"].values()))
        for i in range(n):
            start = span0 + D(days=int(i * step + rng.uniform(0, step * 0.35)))
            if code == "PP20":
                line = "IE1-L1" if i % 4 == 3 else "IE1-L2"
            else:
                line = lines[int(rng.choice(len(lines), p=lw / lw.sum()))]
            v = p["variants"][0 if rng.random() < 0.65 else 1]
            rows.append(dict(product_code=code, material_id=f"FG-{code}-{v}", plant_id=p["plant"], line_id=line,
                             start=start, end=start + D(days=p["cycle_days"] + int(rng.integers(0, 2))),
                             units=int(rng.integers(p["lot_size"][0], p["lot_size"][1] + 1)), story=""))
    fert = pd.DataFrame(rows)
    fert = stories.s1_select_lots(fert, rng)
    fert = stories.s4_select_lots(fert, rng)
    fert["lot_id"] = ""
    for code in cal.PRODUCTS:
        for yr in (2025, 2026):
            sel = fert[(fert.product_code == code) & (fert.start.map(lambda d: d.year) == yr)].sort_values("start")
            base = 1
            if code == "IP400":
                base = 101 if yr == 2025 else 141 - _rank_first(sel, "S1")
            if code == "VT3" and yr == 2026:
                base = 18 - _rank_first(sel, "S1")
            for k, ix in enumerate(sel.index):
                fert.at[ix, "lot_id"] = f"FL-{code}-{yr % 100:02d}-{base + k:04d}"
    assert sorted(fert[(fert.story == "S1") & (fert.product_code == "IP400")].lot_id) == cal.S1["ip400_lots"]
    assert list(fert[(fert.story == "S1") & (fert.product_code == "VT3")].lot_id) == [cal.S1["vt3_lot"]]
    fert["material_type"] = "FERT"
    return fert


def _rank_first(sel: pd.DataFrame, story: str) -> int:
    flags = list(sel.story == story)
    return flags.index(True) if True in flags else 0


def halb_lots(rng, fert: pd.DataFrame):
    """Sub-assembly lots (dedicated per finished lot; shared for the S1 packs and the S4 trays) + their edges."""
    halb, edges = [], []
    lead = cal.HALB_LEAD_DAYS

    def new(material, plant, line, start, qty, story=""):
        h = dict(key=f"H{len(halb):05d}", gidx=-1, material_id=material, prefix=HALB_BY[material][2], plant_id=plant,
                 line_id=line, start=start, end=start + D(days=2), qty=float(qty), story=story)
        halb.append(h)
        return h

    groups = {("S1", "SA-BP-3S"): 4, ("S4", "SA-TRAY-TK9"): len(cal.S4["tray_lots"])}
    for f in fert.itertuples():
        for comp, per in cal.FERT_BOM[f.product_code]:
            if comp not in HALB_BY or (f.story, comp) in groups:
                continue
            h = new(comp, f.plant_id, f.line_id, f.start - D(days=int(rng.integers(lead[0], lead[1] + 1))),
                    math.ceil(f.units * per * 1.02))
            edges.append((f.lot_id, h["key"], f.units * per, f.start))
    for (story, comp), n in groups.items():
        fl = fert[fert.story == story].sort_values("start")
        per = dict(cal.FERT_BOM[fl.iloc[0].product_code])[comp]
        demand = [(r.lot_id, r.units * per, r.start) for r in fl.itertuples()]
        total = sum(q for _l, q, _s in demand)
        dates = stories.group_build_dates(story, fl.iloc[0].start, n)
        size = math.ceil(total / n)
        group = []
        for i in range(n):
            d = dates[i] if i < len(dates) else dates[-1]
            g = new(comp, fl.iloc[0].plant_id, fl.iloc[0].line_id, d, size + 2, story=story)
            g["gidx"] = i
            group.append(g)
        gi, left = 0, group[0]["qty"] - 2
        for lot, q, start in demand:
            while q > 1e-9:
                take = min(q, left)
                edges.append((lot, group[gi]["key"], take, start))
                q -= take
                left -= take
                if left <= 1e-9 and gi + 1 < n:
                    gi += 1
                    left = group[gi]["qty"] - 2
    hl = pd.DataFrame(halb)
    # S1: no other pack lot is built while the three Jan packs are built; the 4th S1 pack follows the next two
    bp = hl[hl.material_id == "SA-BP-3S"]
    s1_dates = cal.S1["pack_build_dates"]
    lo, hi = s1_dates[0] - D(days=1), s1_dates[-1] + D(days=1)
    clash = bp[(bp.story != "S1") & (bp.start >= lo) & (bp.start <= hi)].index
    hl.loc[clash, "start"] = hi + D(days=1)
    nxt = hl[(hl.material_id == "SA-BP-3S") & (hl.story != "S1") & (hl.start > s1_dates[-1])].sort_values("start")
    fourth = nxt.iloc[1].start + D(days=1)
    s1_bp = hl[(hl.material_id == "SA-BP-3S") & (hl.story == "S1")].sort_values("gidx").index
    hl.loc[s1_bp[3], "start"] = fourth
    clash = hl[(hl.material_id == "SA-BP-3S") & (hl.story != "S1") & (hl.start == fourth)].index
    hl.loc[clash, "start"] = fourth + D(days=1)
    # S4: keep the tray block contiguous
    mt = hl[hl.material_id == "SA-TRAY-TK9"]
    s4 = mt[mt.story == "S4"]
    lo, hi = s4.start.min() - D(days=1), s4.start.max() + D(days=1)
    clash = mt[(mt.story != "S4") & (mt.start >= lo) & (mt.start <= hi)].index
    hl.loc[clash, "start"] = lo - D(days=1)
    hl["end"] = hl.start + D(days=2)
    # second level: BMS boards for every pack lot
    sub = []
    for h in hl[hl.material_id == "SA-BP-3S"].itertuples():
        for comp, per in HALB_BY["SA-BP-3S"][3]:
            if comp in HALB_BY:
                k = f"H{len(halb) + len(sub):05d}"
                start = h.start - D(days=int(rng.integers(4, 9)))
                sub.append(dict(key=k, material_id=comp, prefix=HALB_BY[comp][2], plant_id=h.plant_id,
                                line_id=h.line_id, start=start, end=start + D(days=2), qty=float(h.qty * per),
                                story="", gidx=-1))
                edges.append((h.key, k, h.qty * per, h.start))
    hl = pd.concat([hl, pd.DataFrame(sub)], ignore_index=True)
    # numbering per prefix and year (anchors: BP-26-0031, MT-26-0210)
    hl["lot_id"] = ""
    hl["yr"] = hl.start.map(lambda d: d.year)
    for (pfx, yr), g in hl.groupby(["prefix", "yr"]):
        g = g.sort_values(["start", "key"])
        base = 1
        if pfx == "BP" and yr == 2026:
            base = 31 - _rank_first(g, "S1")
        if pfx == "MT" and yr == 2026:
            base = 210 - _rank_first(g, "S4")
        base = max(base, 1)
        for k, ix in enumerate(g.index):
            hl.at[ix, "lot_id"] = f"{pfx}-{yr % 100:02d}-{base + k:04d}"
    keymap = dict(zip(hl.key, hl.lot_id))
    got = sorted(hl[(hl.story == "S1")].lot_id)
    assert got == cal.S1["pack_lots"], got
    got = sorted(hl[(hl.story == "S4")].lot_id)
    assert got == cal.S4["tray_lots"], got
    edges = [(keymap.get(a, a), keymap[c], q, d) for a, c, q, d in edges]
    hl = hl.drop(columns=["key", "yr", "gidx"])
    hl["material_type"] = "HALB"
    return hl, edges


def roh_lots(rng, fert: pd.DataFrame, halb: pd.DataFrame):
    """Purchased lots per (material, plant): cadence receipts covering demand, FIFO consumption, forced S1/S4 lots."""
    demands = []   # material, plant, date, qty, assembly lot, forced lot
    s1_bp = set(halb[halb.story == "S1"].lot_id)
    s4_mt = set(halb[halb.story == "S4"].lot_id)
    for h in halb.itertuples():
        for comp, per in HALB_BY[h.material_id][3]:
            if comp in ROH_BY:
                forced = (cal.S1["cell_lot"] if h.lot_id in s1_bp and comp == cal.S1["cell_material"] else
                          cal.S4["bar_lot"] if h.lot_id in s4_mt and comp == cal.S4["bar_material"] else None)
                demands.append((comp, h.plant_id, h.start, h.qty * per, h.lot_id, forced))
    for f in fert.itertuples():
        for comp, per in cal.FERT_BOM[f.product_code]:
            if comp in ROH_BY:
                demands.append((comp, f.plant_id, f.start, f.units * per, f.lot_id, None))
    dm = pd.DataFrame(demands, columns=["material_id", "plant_id", "date", "qty", "assembly", "forced"])
    lots, edges = [], []
    for (mat, plant), g in dm.groupby(["material_id", "plant_id"], sort=True):
        r = ROH_BY[mat]
        cadence, uom = r[7], r[3]
        g = g.sort_values(["date", "assembly"])
        normal = g[g.forced.isna()]
        receipts = []
        if len(normal):
            r0 = normal.date.min() - D(days=cal.ROH_LEAD_DAYS)
            rd = r0
            last = normal.date.max()
            while rd <= last:
                win = normal[(normal.date >= rd + D(days=cal.ROH_LEAD_DAYS)) &
                             (normal.date < rd + D(days=cal.ROH_LEAD_DAYS + cadence))]
                need = float(win.qty.sum())
                if rd == r0:
                    need += float(normal[normal.date < rd + D(days=cal.ROH_LEAD_DAYS)].qty.sum())
                if need > 0:
                    q = need * rng.uniform(*cal.ROH_SAFETY_FACTOR)
                    q = math.ceil(q) if uom == "EA" else round(q + 0.5, 2)
                    receipts.append(dict(material_id=mat, plant_id=plant, received=rd, qty=q, left=q, status="UNRESTRICTED",
                                         result="PASS", forced=None, consumers=[]))
                    if rng.random() < 0.015:
                        receipts.append(dict(material_id=mat, plant_id=plant, received=rd + D(days=2), qty=q, left=0.0,
                                             status="BLOCKED", result="FAIL", forced=None, consumers=[]))
                rd = rd + D(days=cadence)
        for fl in g.forced.dropna().unique():
            q = float(g[g.forced == fl].qty.sum())
            rec_date = cal.S1["received"] if fl == cal.S1["cell_lot"] else cal.S4["received"]
            q = math.ceil(q * 1.02) if uom == "EA" else round(q * 1.02, 2)
            receipts.append(dict(material_id=mat, plant_id=plant, received=rec_date, qty=q, left=q,
                                 status="UNRESTRICTED", result="PASS", forced=fl, consumers=[]))
        receipts.sort(key=lambda x: x["received"])
        for d in g.itertuples():
            need = d.qty
            if d.forced:
                rc = next(x for x in receipts if x["forced"] == d.forced)
                rc["left"] -= need
                edges.append((d.assembly, id(rc), need, d.date))
                continue
            for rc in receipts:
                if need <= 1e-9:
                    break
                if rc["forced"] or rc["status"] != "UNRESTRICTED" or rc["left"] <= 1e-9 or rc["received"] >= d.date:
                    continue
                take = min(need, rc["left"])
                rc["left"] -= take
                need -= take
                edges.append((d.assembly, id(rc), take, d.date))
            if need > 1e-9:          # demand earlier than any receipt window (start of history): emergency receipt
                rc = dict(material_id=mat, plant_id=plant, received=d.date - D(days=3), qty=need, left=0.0,
                          status="UNRESTRICTED", result="PASS", forced=None, consumers=[])
                receipts.append(rc)
                edges.append((d.assembly, id(rc), need, d.date))
        lots.extend(receipts)
    rl = pd.DataFrame(lots)
    rl["rid"] = [id(x) for x in lots]
    rl["prefix"] = rl.material_id.map(lambda m: ROH_BY[m][5])
    rl["lot_id"] = ""
    for pfx, g in rl.groupby("prefix"):
        g = g.sort_values(["received", "plant_id", "material_id"])
        digits = ROH_BY[g.iloc[0].material_id][6]
        anchor = {"CL": cal.S1["cell_lot"], "TI": cal.S4["bar_lot"]}.get(pfx)
        if anchor:
            rank = list(g.forced == anchor).index(True)
            base = int(anchor.split("-")[1]) - rank
        else:
            base = 10 ** (digits - 1) + int(rng.integers(1, 40)) * (10 ** (digits - 3))
        for k, ix in enumerate(g.index):
            rl.at[ix, "lot_id"] = f"{pfx}-{base + k:0{digits}d}"
    rid = dict(zip(rl.rid, rl.lot_id))
    edges = [(a, rid[r], q, d) for a, r, q, d in edges]
    rl["supplier_id"] = rl.material_id.map(lambda m: ROH_BY[m][4])
    rl["mfg"] = [r - D(days=int(rng.integers(10, 60))) for r in rl.received]
    rl["material_type"] = "ROH"
    return rl.drop(columns=["rid", "left", "consumers"]), edges


# ===================================================================================================== build
def build_world(include_telemetry: bool = True) -> World:
    rng = np.random.default_rng(cal.SEED)
    w = World(include_telemetry=include_telemetry)
    for k, df in reference().items():
        w.tables[k] = [(k.split("/")[1] + ".csv", df)]
    mara, gtins = materials()
    w.tables["sap/mara"] = [("mara.csv", mara)]
    w.tables["sap/lfa1"] = [("lfa1.csv", pd.DataFrame(
        [dict(LIFNR=s, NAME1=n, LAND1=c, ORT01=city, KTOKK="VEND", SPERR="") for s, n, c, city in cal.SUPPLIERS]))]
    kna1, versions = customers(rng)
    kna1["_m"] = kna1.CHANGED_AT.str[:7]
    w.tables["sap/kna1"] = [("kna1_initial_20241231.csv", kna1[kna1.CHANGE_TYPE == "I"].drop(columns="_m"))] + [
        (f"kna1_changes_{m.replace('-', '')}.csv", g.drop(columns="_m"))
        for m, g in kna1[kna1.CHANGE_TYPE != "I"].groupby("_m")]
    acc = salesforce_accounts(rng, versions)
    con, con_upd = salesforce_contacts(rng, acc)
    w.tables["salesforce/account"] = [("account.json", acc)]
    w.tables["salesforce/contact"] = [("contact_initial.json", con), ("contact_changes_2026.json", con_upd)]

    fert = fert_schedule(rng)
    halb, h_edges = halb_lots(rng, fert)
    roh, r_edges = roh_lots(rng, fert, halb)
    lots = _all_lots(fert, halb, roh, rng)
    edges = _edges_frame(h_edges + r_edges, lots)
    w.lots, w.edges = lots, edges

    units = _serials(rng, fert, gtins)
    seal = _process_measurements(rng, fert, w)
    units = _final_test(rng, units, fert, seal)
    w.tables["mes/production_order"] = [("production_order.parquet", _production_orders(rng, lots, units))]
    w.tables["mes/genealogy"] = [("genealogy.parquet", _genealogy_rows(edges, lots))]
    units = _deliveries(rng, units, fert, versions, acc, w)
    units = _installs(rng, units, versions, acc, set(fert[fert.story == "S4"].lot_id))
    _complaints_and_fleet(rng, w, units, lots, edges, fert, acc, con)
    _qms_tables(rng, w, lots, edges, fert, roh)
    _mes_serial_table(rng, w)
    w.facts["affected_units_s1"] = int(units.finished_lot_id.isin(set(fert[fert.story == "S1"].lot_id)).sum())
    return w


def _all_lots(fert, halb, roh, rng) -> pd.DataFrame:
    f = fert.assign(qty=fert.units.astype(float), supplier_id="", received=None, status="UNRESTRICTED",
                    result="", forced=None)
    h = halb.assign(product_code=halb.material_id.map(lambda m: next((c for c in cal.PRODUCTS
                                                                      if m.endswith("-" + c)), "")),
                    supplier_id="", status="UNRESTRICTED", result="")
    r = roh.assign(product_code="", line_id="", start=roh.received, end=roh.received)
    cols = ["lot_id", "material_id", "material_type", "product_code", "plant_id", "line_id", "start", "end", "qty",
            "supplier_id", "status", "result", "story"]
    r["story"] = np.where(r.forced.notna(), np.where(r.forced == cal.S1["cell_lot"], "S1", "S4"), "")
    h["story"] = h["story"].fillna("")
    out = pd.concat([f[cols], h[cols], r[cols + ["mfg"]]], ignore_index=True)
    out["mfg"] = out["mfg"].where(out["mfg"].notna(), out["end"])
    return out


def _edges_frame(edges, lots) -> pd.DataFrame:
    e = pd.DataFrame(edges, columns=["assembly_lot_id", "component_lot_id", "qty", "date"])
    e = e.groupby(["assembly_lot_id", "component_lot_id"], as_index=False).agg(qty=("qty", "sum"),
                                                                                date=("date", "min"))
    m = lots.set_index("lot_id")
    e["assembly_material_id"] = e.assembly_lot_id.map(m.material_id)
    e["component_material_id"] = e.component_lot_id.map(m.material_id)
    e["plant_id"] = e.assembly_lot_id.map(m.plant_id)
    return e


# ------------------------------------------------------------------------------------------------- serials
def _shipped_fw(code: str, d: _dt.date) -> str | None:
    sched = cal.FIRMWARE_SHIPPED.get(code)
    if not sched:
        return None
    fw = sched[0][1]
    for since, v in sched:
        if d >= since:
            fw = v
    return fw


def _serials(rng, fert, gtins) -> pd.DataFrame:
    rows = []
    seq = {c: 0 for c in cal.PRODUCTS}
    for f in fert.sort_values("start").itertuples():
        p = cal.PRODUCTS[f.product_code]
        dur = max((f.end - f.start).days, 1) * 86400
        for i in range(f.units):
            seq[f.product_code] += 1
            t = ts(f.start, 6) + D(seconds=int(dur * (i + 0.5) / f.units))
            mfg = t.date()
            exp = add_years(mfg, p["shelf_years"])
            serial = f"{p['serial_prefix']}{f.start.year % 100:02d}{seq[f.product_code]:06d}"
            rows.append((serial, f.lot_id, f.material_id, f.product_code, f.plant_id, f.line_id, t, mfg, exp,
                         gtins[f.material_id], _shipped_fw(f.product_code, mfg)))
    return pd.DataFrame(rows, columns=["serial_number", "finished_lot_id", "material_id", "product_code", "plant_id",
                                       "line_id", "mfg_ts", "mfg_date", "expiry_date", "udi_di",
                                       "shipped_firmware"])


def _final_test(rng, units, fert, seal) -> pd.DataFrame:
    lot_drift = {f.lot_id: stories.s2_drift(f.start) if (f.product_code == cal.S2["product"] and
                                                         f.line_id == cal.S2["line"]) else 0.0
                 for f in fert.itertuples()}
    p = np.array([cal.FINAL_TEST_FAIL_RATE + 0.03 * max(0.0, lot_drift[l] - 1.0) for l in units.finished_lot_id])
    fail = rng.random(len(units)) < p
    units = units.copy()
    units["final_test_result"] = np.where(fail, "FAIL", "PASS")
    units["final_test_score"] = np.where(fail, rng.normal(55, 8, len(units)),
                                         np.clip(rng.normal(92, 3, len(units)), 70, 100)).round(1)
    return units


def _production_orders(rng, lots, units) -> pd.DataFrame:
    built = lots[lots.material_type.isin(["HALB", "FERT"])].sort_values(["start", "lot_id"])
    good = units.groupby("finished_lot_id").final_test_result.apply(lambda s: int((s == "PASS").sum()))
    rows = []
    for i, l in enumerate(built.itertuples()):
        planned = int(round(l.qty))
        if l.material_type == "FERT":
            g = int(good.get(l.lot_id, 0))
        else:
            g = planned - int(rng.binomial(planned, 0.01))
        rows.append(dict(order_id=f"MO-{l.start.year % 100:02d}-{i + 1:05d}", material_id=l.material_id,
                         lot_id=l.lot_id, plant_id=l.plant_id, line_id=l.line_id, start_ts=ts(l.start, 6),
                         end_ts=ts(l.end, 18), qty_planned=planned, qty_good=g, qty_scrap=planned - g,
                         status="COMPLETED" if l.end < cal.AS_OF_DATE else "IN_PROCESS"))
    return pd.DataFrame(rows)


def _genealogy_rows(edges, lots) -> pd.DataFrame:
    e = edges.sort_values(["date", "assembly_lot_id", "component_lot_id"]).reset_index(drop=True)
    return pd.DataFrame(dict(
        consumption_id=[f"GC-{i + 1:07d}" for i in range(len(e))], assembly_lot_id=e.assembly_lot_id,
        assembly_material_id=e.assembly_material_id, component_lot_id=e.component_lot_id,
        component_material_id=e.component_material_id, qty_consumed=e.qty.round(3),
        consumed_ts=[ts(d, 7) for d in e.date], plant_id=e.plant_id))


# ------------------------------------------------------------------------------------------------- SPC data
def _process_measurements(rng, fert, w: World) -> dict:
    rows = []
    n = 0
    for prod, line, step, param, uom, target, sd, lsl, usl, per_day in cal.SPC_SERIES:
        lots = fert[(fert.product_code == prod) & (fert.line_id == line)].sort_values("start")
        days: dict[_dt.date, str] = {}
        for l in lots.itertuples():
            d = l.start
            while d <= min(l.end, cal.WINDOW_END):
                days.setdefault(d, l.lot_id)
                d += D(days=1)
        dlist = sorted(days)
        if not dlist:
            continue
        is_s2 = (prod, line, step, param) == (cal.S2["product"], cal.S2["line"], cal.S2["step"], cal.S2["parameter"])
        if is_s2:
            means = stories.s2_seal_means(dlist, rng)
        else:
            means = target + rng.normal(0, sd / math.sqrt(per_day), len(dlist))
        mat = dict(zip(fert.lot_id, fert.material_id))
        for d, mu in zip(dlist, means):
            z = rng.normal(0, 1, per_day)
            z = (z - z.mean()) / (z.std() if z.std() > 0 else 1.0)
            vals = mu + z * sd
            for k, v in enumerate(vals):
                n += 1
                rows.append((f"MS-{n:07d}", days[d], mat[days[d]], cal.PRODUCTS[prod]["plant"], line, step, param,
                             round(float(v), 4), uom, target, lsl, usl, ts(d, 7 + 2.5 * k)))
    df = pd.DataFrame(rows, columns=["measurement_id", "lot_id", "material_id", "plant_id", "line_id", "step",
                                     "parameter", "value", "uom", "target", "lsl", "usl", "sample_ts"])
    df["_m"] = df.sample_ts.map(lambda t: t.strftime("%Y%m"))
    w.tables["mes/process_measurement"] = [(f"process_measurement_{m}.parquet", g.drop(columns="_m"))
                                           for m, g in df.groupby("_m")]
    return {}


# ------------------------------------------------------------------------------------------------- logistics
def _country_weights(code: str) -> tuple[list[str], np.ndarray]:
    allowed = cal.PRODUCT_MARKETS.get(code)
    cs = [c for c in cal.COUNTRIES if allowed is None or c[0] in allowed]
    return [c[0] for c in cs], np.array([c[4] for c in cs], float)


def _active(versions: pd.DataFrame, d: _dt.date) -> pd.DataFrame:
    t = ts(d, 12)
    return versions[(versions.valid_from <= t) & (versions.valid_to.isna() | (versions.valid_to > t))]


ALLOWED_TYPES = {"IP400": ("HOSP", "IDN", "DIST"), "VT3": ("HOSP", "IDN", "DIST"), "PP20": ("CLIN", "HOSP", "DIST"),
                 "CM7": ("CLIN", "HOSP", "DIST"), "TK9": ("HOSP", "IDN", "DIST"), "SS60": ("HOSP", "IDN", "DIST",
                                                                                           "CLIN")}


def _deliveries(rng, units, fert, versions, acc, w: World) -> pd.DataFrame:
    units = units.copy()
    for col in ("delivery_id", "ship_date", "customer_id", "country_code", "ship_from_dc"):
        units[col] = None
    s4_lots = set(fert[fert.story == "S4"].lot_id)
    s1_lots = set(fert[fert.story == "S1"].lot_id)
    dc_of = {r: dc for dc, regs in cal.DCS.items() for r in regs}
    # pre-index versions by month for speed
    vcache: dict[_dt.date, pd.DataFrame] = {}
    deliveries, serial_rows = [], []
    vbeln = 0
    by_lot = units.groupby("finished_lot_id").indices
    for f in fert.sort_values("start").itertuples():
        idx = by_lot[f.lot_id]
        passed = [i for i in idx if units.at[i, "final_test_result"] == "PASS"]
        if not passed:
            continue
        age = (cal.AS_OF_DATE - f.end).days
        if age > 60:
            n_ship = len(passed) - int(rng.binomial(len(passed), cal.IN_DC_SHARE))
        else:
            n_ship = int(len(passed) * min(max((age - 7) / 53.0, 0.0), 1.0))
        if n_ship <= 0:
            continue
        k = min(int(rng.integers(cal.DELIVERY_ITEMS_PER_LOT[0], cal.DELIVERY_ITEMS_PER_LOT[1] + 1)), n_ship)
        if f.lot_id in s4_lots:
            k = min(max(k, 8), n_ship)
        cuts = np.sort(rng.choice(np.arange(1, n_ship), k - 1, replace=False)) if k > 1 else np.array([], int)
        sizes = np.diff(np.concatenate([[0], cuts, [n_ship]]))
        lags = np.sort(rng.integers(cal.SHIP_LAG_DAYS[0], cal.SHIP_LAG_DAYS[1] + 1, k))
        pos = 0
        codes, cw = _country_weights(f.product_code)
        if f.lot_id in s4_lots:
            codes = list(cal.S4["countries"])
            cw = np.array([30.0, 8.0, 7.0, 7.0])
        for size, lag in zip(sizes, lags):
            ship = f.end + D(days=int(lag))
            chunk = passed[pos:pos + size]
            pos += size
            if ship >= cal.AS_OF_DATE or (f.lot_id in s1_lots and ship >= cal.S1["recall_initiated"]):
                continue
            if ship not in vcache:
                vcache[ship] = _active(versions, ship)
            act = vcache[ship]
            types = ("HOSP",) if f.lot_id in s4_lots else ALLOWED_TYPES[f.product_code]
            for _ in range(20):
                country = codes[int(rng.choice(len(codes), p=cw / cw.sum()))]
                cand = act[(act.country == country) & (act.type.isin(types))]
                if len(cand):
                    break
            if not len(cand):
                continue
            wts = np.where(cand.cid == cal.S7["customer"], 8.0, 1.0)
            cid = cand.cid.iloc[int(rng.choice(len(cand), p=wts / wts.sum()))]
            vbeln += 1
            vb = f"80{vbeln:08d}"
            dc = dc_of[REGION[country]]
            deliveries.append(dict(VBELN=vb, POSNR="000010", KUNNR=cid, VSTEL=dc, WADAT_IST=ship.isoformat(),
                                   MATNR=f.material_id, CHARG=f.lot_id, LFIMG=len(chunk), LAND1=country))
            for i in chunk:
                units.at[i, "delivery_id"] = vb
                units.at[i, "ship_date"] = ship
                units.at[i, "customer_id"] = cid
                units.at[i, "country_code"] = country
                units.at[i, "ship_from_dc"] = dc
                serial_rows.append(dict(VBELN=vb, POSNR="000010", MATNR=f.material_id, CHARG=f.lot_id,
                                        SERNR=units.at[i, "serial_number"]))
    dl = pd.DataFrame(deliveries)
    sr = pd.DataFrame(serial_rows)
    dups = sr.sample(cal.S5["sap_duplicate_serial_rows"], random_state=int(rng.integers(1 << 30)))
    sr = pd.concat([sr, dups], ignore_index=True)
    dmon = dict(zip(dl.VBELN, dl.WADAT_IST.str[:7].str.replace("-", "")))
    dl["_m"] = dl.WADAT_IST.str[:7].str.replace("-", "")
    sr["_m"] = sr.VBELN.map(dmon)
    w.tables["sap/deliveries"] = [(f"deliveries_{m}.csv", g.drop(columns="_m")) for m, g in dl.groupby("_m")]
    w.tables["sap/serials"] = [(f"serials_{m}.csv", g.drop(columns="_m")) for m, g in sr.groupby("_m")]
    return units


def _installs(rng, units, versions, acc, s4_lots: set) -> pd.DataFrame:
    units = units.copy()
    acc_of = dict(zip(acc.SAP_Customer_Number__c, acc.Id))
    cur = versions.sort_values("valid_from").groupby("cid").tail(1)
    hosp_by_country = {c: list(g.cid) for c, g in cur[cur.type.isin(["HOSP", "CLIN"])].groupby("country")}
    hosp_only = {c: list(g.cid) for c, g in cur[cur.type == "HOSP"].groupby("country")}
    vtype = dict(zip(cur.cid, cur.type))
    inst_acc, inst_date, impl_date = [], [], []
    s4_share = cal.S4["implant_share"]
    for r in units.itertuples():
        if r.ship_date is None:
            inst_acc.append(None)
            inst_date.append(None)
            impl_date.append(None)
            continue
        target = r.customer_id
        if vtype.get(target) == "DIST" or vtype.get(target) == "IDN":
            pool = (hosp_only if r.product_code == "TK9" else hosp_by_country).get(r.country_code) or [target]
            target = pool[int(rng.integers(len(pool)))]
        if r.product_code == "TK9":
            share = s4_share if r.finished_lot_id in s4_lots else cal.IMPLANT_SHARE
            d = r.ship_date + D(days=int(rng.integers(cal.IMPLANT_LAG_DAYS[0], cal.IMPLANT_LAG_DAYS[1] + 1)))
            ok = rng.random() < share and d < cal.AS_OF_DATE
            inst_acc.append(acc_of.get(target) if ok else None)
            inst_date.append(None)
            impl_date.append(d if ok else None)
        else:
            d = r.ship_date + D(days=int(rng.integers(cal.INSTALL_LAG_DAYS[0], cal.INSTALL_LAG_DAYS[1] + 1)))
            ok = d < cal.AS_OF_DATE
            inst_acc.append(acc_of.get(target) if ok else None)
            inst_date.append(d if ok else None)
            impl_date.append(None)
    units["install_account_id"] = inst_acc
    units["install_date"] = inst_date
    units["implant_date"] = impl_date
    return units


# ------------------------------------------------------------------------------------------------- complaints
def _complaints_and_fleet(rng, w: World, units, lots, edges, fert, acc, con):
    units = units.reset_index(drop=True)
    s1_lots = set(fert[fert.story == "S1"].lot_id)
    units["s1"] = units.finished_lot_id.isin(s1_lots)
    in_service = units.install_date.notna() | units.implant_date.notna()
    units["service_date"] = units.install_date.where(units.install_date.notna(), units.implant_date)
    failed_at: dict[int, _dt.date] = {}
    comps: list[dict] = []

    def add(i, mode, event, received, source, **kw):
        received = min(received, cal.AS_OF_DATE - D(days=1))
        event = min(event, received)
        c = dict(unit=i, mode=mode, event=event, received=received, source=source)
        c.update(kw)
        comps.append(c)
        if mode in cal.DEVICE_FAILURE_MODES and i is not None and i not in failed_at:
            failed_at[i] = event

    # S1 failures (~9 % of the affected units; installed ones fail)
    s1_inst = units[units.s1 & in_service]
    n_fail = int(round(cal.S1["failure_share"] * int(units.s1.sum())))
    w0, w1 = cal.S1["failure_window"]
    days = [w0 + D(days=k) for k in range((w1 - w0).days + 1)]
    pw = np.array([cal.S1["failure_weekly_weights"].get(d.strftime("%Y-%m"), 0.5) for d in days])
    chosen = []
    pool = list(s1_inst.index)
    rng.shuffle(pool)
    for i in pool:
        if len(chosen) >= n_fail:
            break
        d = days[int(rng.choice(len(days), p=pw / pw.sum()))]
        if units.at[i, "service_date"] <= d - D(days=14):
            chosen.append((i, d))
    for i, d in chosen:
        inv = pick(rng, cal.S1["involvement"])
        add(i, "BATT-SHUTDOWN", d, d + D(days=int(rng.integers(0, 5))), "S1", involvement=inv)

    # historic SS60 recall complaints (staple cartridge lot)
    hist = _historic_recall_lots(edges, fert)
    w.facts["historic_recall"] = hist
    hcand = units[units.finished_lot_id.isin(hist["genealogy_lots"]) & units.install_date.notna()]
    hpool = list(hcand.index)
    rng.shuffle(hpool)
    for i in hpool[:cal.HISTORIC_RECALL_COMPLAINTS]:
        ev = max(units.at[i, "install_date"] + D(days=3), _dt.date(2025, 5, 12) + D(days=int(rng.integers(0, 30))))
        add(i, "STAPLE-MALFORM", ev, ev + D(days=int(rng.integers(0, 4))), "HIST")
    removal = hist["initiated"] + D(days=30)
    for i in units[units.finished_lot_id.isin(hist["genealogy_lots"] | hist["qms_only_lots"]) &
                   units.install_date.notna()].index:
        if units.at[i, "install_date"] < removal and i not in failed_at:
            failed_at[i] = removal
    w.facts["removed_units"] = {i for i in failed_at if failed_at[i] == removal}

    # monitored fleet (exactly cal.FLEET_SIZE per product)
    tstart = cal.TELEMETRY_START
    fleet_idx: dict[str, list[int]] = {}
    for prod, size in cal.FLEET_SIZE.items():
        elig = units[(units.product_code == prod) & units.install_date.notna() &
                     (units.install_date <= cal.TELEMETRY_END - D(days=3))]
        elig = elig[[not (i in failed_at and failed_at[i] < tstart + D(days=2)) for i in elig.index]]
        must = list(elig[elig.s1].index)
        must_set = set(must)
        rest = [i for i in elig.index if i not in must_set]
        k = size - len(must)
        assert k >= 0, (prod, len(must))
        pick_rest = list(rng.choice(rest, k, replace=False))
        fleet_idx[prod] = sorted(must + pick_rest)
    monitored = {i for v in fleet_idx.values() for i in v}

    # firmware schedules (shipped + OTA) of monitored devices
    fw: dict[int, list[tuple[_dt.datetime, str]]] = {}
    for i in monitored:
        fw[i] = [(ts(units.at[i, "mfg_date"]), units.at[i, "shipped_firmware"])]
    for prod, version, start, days_n, share in cal.OTA:
        for i in fleet_idx.get(prod, []):
            cur_fw = fw[i][-1][1]
            if version == "3.8.1":
                if cur_fw != "3.8.0" or rng.random() >= share:
                    continue
            elif rng.random() >= share or _vt(cur_fw) >= _vt(version):
                continue
            at = ts(start + D(days=int(rng.integers(0, days_n))), float(rng.integers(1, 23)))
            at = max(at, ts(max(units.at[i, "install_date"], start), 3))
            fw[i].append((at, version))

    # baseline complaints (all families, all in-service devices)
    weeks = []
    d = stories.week_start(cal.WINDOW_START) + D(days=7)
    while d <= cal.WINDOW_END - D(days=6):
        weeks.append(d)
        d += D(days=7)
    s2_weeks = dict(stories.s2_leak_weeks())
    for prod, modes in cal.BASELINE_COMPLAINTS.items():
        u = units[(units.product_code == prod) & in_service]
        sd = np.array([x.toordinal() for x in u.service_date])
        order = np.argsort(sd)
        sd_sorted = sd[order]
        idx_sorted = u.index.values[order]
        for wk in weeks:
            n_inst = int(np.searchsorted(sd_sorted, wk.toordinal(), side="right"))
            if n_inst == 0:
                continue
            for mode, rate in modes.items():
                lam = rate / 1000.0 * n_inst * 7 / 365.0
                k = int(rng.poisson(lam))
                if prod == cal.S2["product"] and mode == cal.S2["failure_mode"] and wk < cal.S2["signal_window"][0]:
                    k = min(k, max(0, cal.S2["max_weekly_before_signal"] - s2_weeks.get(wk, 0)))
                for _ in range(k):
                    ev = wk + D(days=int(rng.integers(0, 5)))
                    for _t in range(10):
                        i = int(idx_sorted[int(rng.integers(n_inst))])
                        if i in failed_at:
                            continue
                        if mode in cal.DEVICE_FAILURE_MODES and i in monitored and ev < max(
                                tstart, units.at[i, "install_date"]) + D(days=2):
                            continue          # a monitored device fails only after it has reported telemetry
                        break
                    else:
                        continue
                    add(i, mode, ev, ev + D(days=int(rng.integers(0, 3))), "BASELINE")

    # S2 leak complaints from the drift lots, on the weekly schedule (received week)
    drift_lots = set(fert[(fert.product_code == cal.S2["product"]) & (fert.line_id == cal.S2["line"]) &
                          (fert.start >= cal.S2["drift_start"]) & (fert.start < cal.S2["corrected"])].lot_id)
    cand = units[units.finished_lot_id.isin(drift_lots) & units.install_date.notna()]
    for wk, k in stories.s2_leak_weeks():
        pool = [i for i in cand.index if units.at[i, "install_date"] <= wk - D(days=4) and i not in failed_at]
        rng.shuffle(pool)
        for i in pool[:k]:
            rec = wk + D(days=int(rng.integers(0, 4)))
            ev = max(rec - D(days=int(rng.integers(0, 3))), units.at[i, "install_date"] + D(days=2))
            add(i, cal.S2["failure_mode"], ev, rec, "S2")

    # S3 false-alarm complaints from monitored CM7 on 3.8.0
    for i in fleet_idx.get("CM7", []):
        sched = fw[i]
        on = next((t for t, v in sched if v == cal.S3["firmware"]), None)
        if on is None:
            continue
        off = next((t for t, v in sched if v == cal.S3["fix_firmware"]), None)
        d = on.date()
        end = (off.date() if off else cal.AS_OF_DATE) - D(days=1)
        while d <= end:
            if rng.random() < cal.S3["complaint_rate_per_device_week"] / 7.0 and i not in failed_at:
                rec = d + D(days=int(rng.integers(0, 3)))
                add(i, cal.S3["failure_mode"], d, rec, "S3",
                    involvement="NONE" if rng.random() < 0.85 else "NO_INJURY")
            d += D(days=1)

    # fleet parameters + telemetry traps
    fleet = []
    pending = [i for i in fleet_idx["IP400"] if units.at[i, "s1"] and i not in failed_at]
    rng.shuffle(pending)
    pending_fail = {}
    p0, p1 = cal.S1_PENDING_WINDOW
    for i in pending[:cal.S1_PENDING_FAILURES]:
        pending_fail[i] = p0 + D(days=int(rng.integers(0, (p1 - p0).days + 1)))
    gw_of = {}
    for prod in cal.FLEET_SIZE:
        for i in fleet_idx[prod]:
            serial = units.at[i, "serial_number"]
            country = units.at[i, "country_code"]
            gw_of.setdefault(country, [f"GW-{country}-{k + 1:02d}" for k in range(cal.GATEWAYS_PER_COUNTRY)])
            base = {}
            for m, (mu, sd, _noise) in cal.METRICS[prod].items():
                base[m] = float(rng.normal(mu, sd))
            if prod in ("IP400", "PP20"):
                base["flow_rate_ml_h"] = float(round(max(0.5, rng.normal(*cal.METRICS[prod]["flow_rate_ml_h"][:2])),
                                                     1 if prod == "IP400" else 2))
            enroll = ts(max(cal.TELEMETRY_START, units.at[i, "install_date"]))
            end = None
            sag = pre = None
            f_date = failed_at.get(i) or pending_fail.get(i)
            if f_date is not None:
                end = ts(f_date, float(rng.integers(1, 20)))
            if units.at[i, "s1"]:
                if f_date is not None and (i in pending_fail or any(
                        c["unit"] == i and c["source"] == "S1" for c in comps)):
                    onset = end - D(days=int(rng.integers(cal.S1["sag_days"][0], cal.S1["sag_days"][1] + 1)))
                    sag = dict(kind="FAIL", onset_ts=onset.timestamp(), end_ts=end.timestamp(),
                               v_drop=cal.S1["sag_v_drop"], runtime_drop=cal.S1["runtime_drop"])
                elif rng.random() < cal.S1["mild_sag_share"]:
                    onset = ts(cal.TELEMETRY_START) - D(days=int(rng.integers(0, 30)))
                    sag = dict(kind="MILD", onset_ts=onset.timestamp(), end_ts=(ts(cal.AS_OF_DATE) + D(days=150)).timestamp(),
                               v_drop=cal.S1["mild_sag_v_drop"], runtime_drop=0.15)
            if sag is None and f_date is not None and i in failed_at and rng.random() < cal.PRECURSOR_SHARE:
                mode = next((c["mode"] for c in comps if c["unit"] == i and c["mode"] in cal.DEVICE_FAILURE_MODES),
                            None)
                kind = cal.PRECURSOR_BY_MODE.get(mode or "")
                if kind:
                    onset = end - D(days=int(rng.integers(cal.PRECURSOR_DAYS[0], cal.PRECURSOR_DAYS[1] + 1)))
                    pre = dict(kind=kind, onset_ts=onset.timestamp(), end_ts=end.timestamp())
            fleet.append(dict(serial_number=serial, product_code=prod, country_code=country,
                              gateway_id=gw_of[country][int(rng.integers(cal.GATEWAYS_PER_COUNTRY))],
                              phase_min=int(rng.integers(0, 360)), enroll_ts=enroll.timestamp(),
                              end_ts=None if end is None else end.timestamp(), base=base,
                              rssi_base=float(rng.normal(-68, 6)),
                              fw=[[max(t, enroll).timestamp(), v] for t, v in fw[i]], sag=sag, precursor=pre))
    w.fleet = fleet
    units["monitored"] = units.index.isin(monitored)
    units["current_firmware"] = units.shipped_firmware
    for i in monitored:
        units.at[i, "current_firmware"] = [v for t, v in fw[i] if t <= ts(cal.AS_OF_DATE)][-1]
    units["failed_date"] = [failed_at.get(i) for i in units.index]
    w.units = units
    w.facts["failed_at"] = failed_at
    w.facts["fleet_idx"] = fleet_idx
    cdf = pd.DataFrame(comps)
    w.complaints = cdf
    _salesforce_and_qms_complaints(rng, w, units, cdf, acc, con, fert)


def _vt(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def _historic_recall_lots(edges, fert) -> dict:
    ss = fert[fert.product_code == "SS60"].sort_values("start")
    e = edges[edges.component_material_id == cal.HISTORIC_RECALL["material"]]
    best = None
    for comp, g in e.groupby("component_lot_id"):
        cons = ss[ss.lot_id.isin(set(g.assembly_lot_id))]
        if len(cons) >= 2 and cons.start.min() >= _dt.date(2025, 2, 20) and cons.start.max() <= _dt.date(2025, 5, 15):
            best = (comp, list(cons.lot_id))
            break
    if best is None:
        raise RuntimeError("no staple cartridge lot fits the historic recall")
    comp, glots = best
    later = ss[ss.start > ss[ss.lot_id.isin(glots)].start.max()]
    extra = later[~later.lot_id.isin(set(e[e.component_lot_id == comp].assembly_lot_id))].iloc[0].lot_id
    return dict(trigger=comp, genealogy_lots=set(glots), qms_only_lots={extra}, initiated=cal.HISTORIC_RECALL["initiated"])


NARRATIVE = {
    "BATT-SHUTDOWN": "Device shut down unexpectedly while running on battery during {ctx}.",
    "BATT-LIFE": "Battery runtime noticeably shorter than expected during {ctx}.",
    "OCCL-FAIL": "Delivery interrupted; occlusion was not detected promptly during {ctx}.",
    "FLOW-INACC": "Delivered volume differed from the programmed volume during {ctx}.",
    "MOTOR-FAIL": "Pump mechanism stopped with a motor fault during {ctx}.",
    "DISPLAY-FAIL": "Display went blank / unresponsive during {ctx}.",
    "ALARM-FAIL": "Expected alarm did not sound during {ctx}.",
    "BLOWER-FAIL": "Ventilator blower failed and the device switched to backup ventilation during {ctx}.",
    "PRES-SENSOR": "Airway pressure readings out of range during {ctx}.",
    "LEAK-SEAL": "Insulin found around the patch housing; reservoir seal suspected to leak during {ctx}.",
    "ADHESION": "Adhesive patch detached before the end of wear during {ctx}.",
    "CANNULA-KINK": "Cannula kinked at insertion during {ctx}.",
    "BLE-PAIRING": "Device would not pair with the companion app during {ctx}.",
    "FW-FALSE-ALARM": "Monitor raised repeated lead-off alarms although electrodes were attached during {ctx}.",
    "SKIN-IRRIT": "Skin irritation at the electrode site reported during {ctx}.",
    "LOOSENING": "Revision surgery reported for suspected aseptic loosening of the tibial tray.",
    "FRACTURE": "Tibial component fracture reported at revision.",
    "PKG-BREACH": "Sterile barrier pouch found breached before use.",
    "STAPLE-MALFORM": "Malformed staple line observed during {ctx}.",
    "MISFIRE": "Stapler did not complete the firing stroke during {ctx}.",
    "JAM": "Cartridge jammed during {ctx}.",
}
CONTEXTS = ["routine use", "a night shift", "patient transport", "home use", "a procedure", "set-up"]


def _narrative(rng, mode: str) -> str:
    text = NARRATIVE[mode].format(ctx=CONTEXTS[int(rng.integers(len(CONTEXTS)))])
    r = rng.random()
    fn = cal.FIRST_NAMES[int(rng.integers(len(cal.FIRST_NAMES)))]
    ln = cal.LAST_NAMES[int(rng.integers(len(cal.LAST_NAMES)))]
    if r < 0.10:
        text += f" Reported by {fn} {ln}, phone +1 612 555 {int(rng.integers(1000, 9999))}."
    elif r < 0.18:
        text += f" Contact {fn.lower()}.{ln.lower().replace(' ', '')}@hospital.example for the returned device."
    elif r < 0.24:
        text += f" Patient MRN {int(rng.integers(10_000_000, 99_999_999))} was monitored, no further impact."
    return text


def _salesforce_and_qms_complaints(rng, w: World, units, cdf: pd.DataFrame, acc, con, fert):
    cdf = cdf.sort_values(["received", "event", "source"]).reset_index(drop=True)
    acc_country = {}
    for r in acc.itertuples():
        c = r.BillingCountry.upper()
        acc_country[r.Id] = cal.COUNTRY_ALIASES.get(c, c)
    acc_of_cust = dict(zip(acc.SAP_Customer_Number__c, acc.Id))
    contacts_by_acc = con.groupby("AccountId").Id.apply(list).to_dict()
    capa_s = {"S1": cal.S1["capa"], "S2": cal.S2["capa"], "S3": cal.S3["capa"], "HIST": cal.HISTORIC_RECALL["capa"]}
    # S5: 40 lot-only, 8 unlinked, 10 event > received among baseline complaints
    base_ix = cdf[cdf.source == "BASELINE"].index
    lot_fam = cdf.loc[base_ix].unit.map(lambda i: units.at[i, "product_code"] in cal.LOT_ONLY_FAMILIES)
    lot_only = set(rng.choice(base_ix[lot_fam.values], cal.S5["complaints_lot_only"], replace=False))
    rest = [i for i in base_ix if i not in lot_only]
    unlinked = set(rng.choice(rest, cal.UNLINKED_COMPLAINTS, replace=False))
    rest = [i for i in rest if i not in unlinked]
    flipped = set(rng.choice(rest, cal.S5["complaints_event_after_received"], replace=False))
    qms, cases = [], []
    seq = {}
    s1_reportable = 0
    for k, c in cdf.iterrows():
        i = int(c.unit)
        u = units.loc[i]
        prod = u.product_code
        yr = c.received.year
        seq[yr] = seq.get(yr, 0) + 1
        cid = f"CMP-{yr}-{seq[yr]:05d}"
        case_id = f"500DEMO{k + 1:09d}"
        inv = c.get("involvement") if isinstance(c.get("involvement"), str) else pick(rng, cal.PATIENT_INVOLVEMENT)
        if prod in ("TK9",) and inv == "NONE":
            inv = "INJURY" if c["mode"] in ("LOOSENING", "FRACTURE") else inv
        sev = MODE_SEV[c["mode"]]
        if inv in ("INJURY", "SERIOUS_INJURY", "DEATH"):
            rep = True
        elif c.source == "S1":
            rep = inv == "NO_INJURY" and rng.random() < 0.4
        elif c.source == "S3":
            rep = rng.random() < 0.05
        else:
            rep = sev == "HIGH" and rng.random() < cal.MDR_MALFUNCTION_REPORTABLE
        if c.source == "S1" and rep:
            s1_reportable += 1
        country = u.country_code
        rtype = ("MIR" if country in EU_LIKE else "MDR") if rep else "NONE"
        due = c.received + D(days=cal.REPORT_DUE_DAYS[rtype]) if rep else None
        sub = None
        if rep:
            late = rng.random() < cal.REPORT_LATE_SHARE
            cand = due + D(days=int(rng.integers(1, 12))) if late else max(
                c.received + D(days=1), due - D(days=int(rng.integers(0, 10))))
            sub = cand if cand < cal.AS_OF_DATE else None
        age = (cal.AS_OF_DATE - c.received).days
        status = "CLOSED" if age > 75 and rng.random() < 0.85 else ("INVESTIGATING" if age > 10 else "OPEN")
        capa = capa_s.get(c.source)
        if c.source == "S1" and (prod != "IP400" or c.received < _dt.date(2026, 8, 15)):
            capa = cal.S1["capa"] if prod == "IP400" else None
        if c.source == "BASELINE" and rng.random() < 0.06:
            pool = [k2 for k2 in range(1, 28) if (yr, k2) not in ANCHOR_CAPAS]
            capa = f"CAPA-{yr}-{pool[int(rng.integers(len(pool)))]:03d}"
        root = None
        if status == "CLOSED":
            root = {"S1": "COMPONENT", "S2": "PROCESS", "S3": "SOFTWARE", "HIST": "COMPONENT"}.get(
                c.source, cal.ROOT_CAUSES[int(rng.integers(len(cal.ROOT_CAUSES)))])
        serial = u.serial_number
        lot = u.finished_lot_id if rng.random() < 0.7 else None
        event = c.event
        if k in lot_only:
            serial, lot = None, u.finished_lot_id
        if k in unlinked:
            serial, lot = None, None
        if k in flipped:
            event = c.received + D(days=int(rng.integers(1, 6)))
        account = u.install_account_id if isinstance(u.install_account_id, str) else acc_of_cust.get(u.customer_id)
        contacts = contacts_by_acc.get(account, [])
        contact = contacts[int(rng.integers(len(contacts)))] if contacts and rng.random() < 0.8 else None
        if c.source == "S1" and contact is None and contacts:
            contact = contacts[0]
        desc = _narrative(rng, c["mode"])
        qms.append(dict(complaint_id=cid, sf_case_id=case_id, received_date=c.received.isoformat(),
                        event_date=event.isoformat(), product_code=prod, serial_number=serial, lot_id=lot,
                        country_code=country, failure_mode_code=c["mode"], description=desc,
                        patient_involvement=inv, reportable=bool(rep), report_type=rtype,
                        report_due_date=due.isoformat() if due else None,
                        report_submitted_date=sub.isoformat() if sub else None, investigation_status=status,
                        capa_id=capa, root_cause_category=root))
        created = ts(c.received, float(rng.integers(7, 18)))
        cases.append(dict(Id=case_id, CaseNumber=f"{k + 1:08d}", AccountId=account, ContactId=contact,
                          AssetId=None, Device_Serial__c=serial, Lot_Number__c=lot, Type="Complaint",
                          Subject=f"{MODE_DESC[c['mode']]} - {cal.PRODUCTS[prod]['family']}", Description=desc,
                          Origin=pick(rng, cal.CASE_ORIGINS), Priority="High" if sev == "HIGH" else "Medium",
                          Status="Closed" if status == "CLOSED" else "Escalated", Patient_Involved__c=inv != "NONE",
                          CreatedDate=iso(created),
                          ClosedDate=iso(created + D(days=int(rng.integers(20, 70)))) if status == "CLOSED" else None))
    assert s1_reportable >= 10, s1_reportable
    # other Salesforce cases
    n0 = len(cases)
    acc_ids = list(acc.Id)
    span = (cal.WINDOW_END - cal.WINDOW_START).days
    for j in range(cal.N_OTHER_CASES):
        a = acc_ids[int(rng.integers(len(acc_ids)))]
        contacts = contacts_by_acc.get(a, [])
        t = ts(cal.WINDOW_START + D(days=int(rng.integers(0, span))), float(rng.integers(7, 18)))
        typ = pick(rng, cal.CASE_TYPES)
        closed = t + D(days=int(rng.integers(1, 30)))
        cases.append(dict(Id=f"500DEMO{n0 + j + 1:09d}", CaseNumber=f"{n0 + j + 1:08d}", AccountId=a,
                          ContactId=contacts[0] if contacts else None, AssetId=None, Device_Serial__c=None,
                          Lot_Number__c=None, Type=typ, Subject=f"{typ} request", Description=f"{typ} request logged.",
                          Origin=pick(rng, cal.CASE_ORIGINS), Priority="Low", Status="Closed" if closed.date() <
                          cal.AS_OF_DATE else "Open", Patient_Involved__c=False, CreatedDate=iso(t),
                          ClosedDate=iso(closed) if closed.date() < cal.AS_OF_DATE else None))
    w.facts["qms_complaints"] = pd.DataFrame(qms)
    w.facts["cases"] = cases


def _mes_serial_table(rng, w: World):
    u = w.units
    sa = pd.DataFrame(dict(
        serial_number=u.serial_number, lot_id=u.finished_lot_id, material_id=u.material_id, udi_di=u.udi_di,
        udi_pi=[udi.production_identifier(m, e, l, s) for m, e, l, s in
                zip(u.mfg_date, u.expiry_date, u.finished_lot_id, u.serial_number)],
        mfg_ts=u.mfg_ts, line_id=u.line_id, final_test_result=u.final_test_result,
        final_test_score=u.final_test_score, firmware_version=u.shipped_firmware))
    bad = rng.choice(len(sa), cal.S5["mes_invalid_gtin"], replace=False)
    for i in bad:
        g = sa.at[i, "udi_di"]
        sa.at[i, "udi_di"] = g[:13] + str((int(g[13]) + 1 + int(rng.integers(0, 8))) % 10)
    w.facts["invalid_gtin_serials"] = set(sa.serial_number.iloc[bad])
    sa["_m"] = sa.mfg_ts.map(lambda t: t.strftime("%Y%m"))
    w.tables["mes/serial_assignment"] = [(f"serial_assignment_{m}.parquet", g.drop(columns="_m"))
                                         for m, g in sa.groupby("_m")]


# ------------------------------------------------------------------------------------------------- QMS + SF tables
def _qms_tables(rng, w: World, lots, edges, fert, roh):
    u = w.units
    qms = w.facts["qms_complaints"]
    cases = w.facts["cases"]
    failed = w.facts["failed_at"]
    removed = w.facts["removed_units"]
    # Salesforce assets + implants
    assets, implants = [], []
    asset_of = {}
    for i, r in u[u.install_date.notna()].iterrows():
        aid = f"02iDEMO{len(assets) + 1:09d}"
        asset_of[r.serial_number] = aid
        status = "Returned" if i in failed or i in removed else "Installed"
        lm = failed.get(i) or r.install_date
        assets.append(dict(Id=aid, AccountId=r.install_account_id, SerialNumber=r.serial_number,
                           Product_Code__c=r.product_code, InstallDate=r.install_date.isoformat(), Status=status,
                           Firmware_Version__c=r.current_firmware, LastModifiedDate=iso(ts(lm, 12))))
    acc_ids = sorted({a["AccountId"] for a in assets if a["AccountId"]})
    for j in range(cal.S5["sf_orphan_assets"]):
        prod = ["IP400", "PP20", "CM7", "VT3", "SS60"][j % 5]
        serial = f"{cal.PRODUCTS[prod]['serial_prefix']}24{990001 + j:06d}"
        assets.append(dict(Id=f"02iDEMO{len(assets) + 1:09d}", AccountId=acc_ids[int(rng.integers(len(acc_ids)))],
                           SerialNumber=serial, Product_Code__c=prod, InstallDate="2025-03-03", Status="Installed",
                           Firmware_Version__c=None, LastModifiedDate="2025-03-03T12:00:00Z"))
    for c in cases:
        if c["Device_Serial__c"] and c["Device_Serial__c"] in asset_of:
            c["AssetId"] = asset_of[c["Device_Serial__c"]]
    for i, r in u[u.implant_date.notna()].iterrows():
        fn = cal.FIRST_NAMES[int(rng.integers(len(cal.FIRST_NAMES)))]
        ln = cal.LAST_NAMES[int(rng.integers(len(cal.LAST_NAMES)))]
        sfn = cal.FIRST_NAMES[int(rng.integers(len(cal.FIRST_NAMES)))]
        sln = cal.LAST_NAMES[int(rng.integers(len(cal.LAST_NAMES)))]
        implants.append(dict(Id=f"a0IDEMO{len(implants) + 1:09d}", Hospital_Account__c=r.install_account_id,
                             Device_Serial__c=r.serial_number, Lot_Number__c=r.finished_lot_id,
                             Implant_Date__c=r.implant_date.isoformat(), Procedure__c=pick(rng, cal.PROCEDURES),
                             Surgeon_Name__c=f"Dr. {sfn} {sln}",
                             Patient_MRN__c=cal.MRN_FORMAT.format(int(rng.integers(10_000_000, 99_999_999))),
                             Patient_Initials__c=f"{fn[0]}.{ln[0]}.", Patient_Birth_Year__c=int(rng.integers(1938, 1978)),
                             Patient_Sex__c="F" if rng.random() < 0.58 else "M",
                             LastModifiedDate=iso(ts(r.implant_date, 15))))
    w.tables["salesforce/asset"] = [("asset.json", pd.DataFrame(assets))]
    w.tables["salesforce/implant"] = [("implant.json", pd.DataFrame(implants))]
    cdf = pd.DataFrame(cases)
    cdf["_m"] = cdf.CreatedDate.str[:7].str.replace("-", "")
    w.tables["salesforce/case"] = [(f"case_{m}.json", g.drop(columns="_m")) for m, g in cdf.groupby("_m")]
    qms = qms.copy()
    qms["_m"] = qms.received_date.str[:7].str.replace("-", "")
    w.tables["qms/complaint"] = [(f"complaint_{m}.json", g.drop(columns="_m")) for m, g in qms.groupby("_m")]
    # CAPAs
    capas = _capas(rng, fert)
    w.tables["qms/capa"] = [("capa.csv", capas)]
    # NCRs
    w.tables["qms/ncr"] = [("ncr.csv", _ncrs(rng, lots, fert, capas))]
    # CoA
    coa = []
    n = 0
    dev_seq = 0
    concession_pool = list(rng.choice(roh[(roh.forced.isna()) & (roh.status == "UNRESTRICTED")].index, 3,
                                      replace=False))
    for ix, r in roh.sort_values("received").iterrows():
        m = ROH_BY[r.material_id]
        char, target, sd, lsl, usl = m[8]
        n += 1
        dev = None
        if r.lot_id == cal.S1["cell_lot"]:
            val, res = cal.S1["coa_value"], "PASS"
        elif r.lot_id == cal.S4["bar_lot"]:
            val, res, dev = cal.S4["coa_value"], "CONCESSION", cal.S4["deviation"]
        elif r.result == "FAIL":
            val, res = usl + abs(rng.normal(3 * sd, sd)), "FAIL"
        elif ix in concession_pool:
            dev_seq += 1
            val, res, dev = usl + abs(rng.normal(0.5 * sd, 0.2 * sd)), "CONCESSION", f"DEV-{r.received.year}-{dev_seq:03d}"
        else:
            val = float(np.clip(rng.normal(target, sd), lsl + 0.25 * sd, usl - 0.25 * sd))
            res = "PASS"
        sup = r.supplier_id
        lic = (cal.S1["supplier_lot"] if r.lot_id == cal.S1["cell_lot"] else cal.S4["supplier_lot"]
               if r.lot_id == cal.S4["bar_lot"] else f"{sup[4:6]}-{r.received:%y%m}-{n % 10000:04d}")
        roh.at[ix, "licha"] = lic
        coa.append(dict(coa_id=f"COA-{n:06d}", supplier_id=sup, material_id=r.material_id, supplier_lot=lic,
                        lot_id=r.lot_id, characteristic=char, value=round(float(val), 4), lsl=lsl, usl=usl,
                        result=res, deviation_id=dev, received_date=r.received.isoformat()))
    w.tables["qms/supplier_coa"] = [("supplier_coa.csv", pd.DataFrame(coa))]
    # MCH1 (all lots)
    mch1 = []
    lic = dict(zip(roh.lot_id, roh.get("licha", pd.Series(dtype=str))))
    s1_fl = set(fert[fert.story == "S1"].lot_id)
    for r in lots.sort_values(["start", "lot_id"]).itertuples():
        if r.material_type == "ROH":
            shelf = 10 if r.material_id == cal.S4["bar_material"] else 3
            status = r.status
            if r.lot_id == cal.S1["cell_lot"]:
                status = "BLOCKED"
            mch1.append(dict(MATNR=r.material_id, CHARG=r.lot_id, WERKS=r.plant_id, LIFNR=r.supplier_id,
                             LICHA=lic.get(r.lot_id, ""), HSDAT=r.mfg.isoformat(),
                             VFDAT=add_years(r.mfg, shelf).isoformat(), BATCH_STATUS=status))
        else:
            shelf = cal.PRODUCTS[r.product_code]["shelf_years"] if r.material_type == "FERT" else 2
            status = "QUALITY_HOLD" if r.lot_id in s1_fl else "UNRESTRICTED"
            mch1.append(dict(MATNR=r.material_id, CHARG=r.lot_id, WERKS=r.plant_id, LIFNR="", LICHA="",
                             HSDAT=r.end.isoformat(), VFDAT=add_years(r.end, shelf).isoformat(), BATCH_STATUS=status))
    w.tables["sap/mch1"] = [("mch1.csv", pd.DataFrame(mch1))]
    # recalls
    w.tables["qms/recall"] = [("recall.json", _recalls(w, fert))]


def _capas(rng, fert) -> pd.DataFrame:
    anchors = {(2025, 12): ("HIST", cal.HISTORIC_RECALL["capa_opened"]), (2026, 31): ("S1", cal.S1["capa_opened"]),
               (2026, 34): ("S2", cal.S2["capa_opened"]), (2026, 36): ("S3", cal.S3["capa_opened"])}
    rows = []
    for yr, n in cal.CAPAS_PER_YEAR.items():
        fixed = {k: v for (y, k), v in anchors.items() if y == yr}
        ks = sorted(fixed)
        dates = {}
        prev_k, prev_d = 0, _dt.date(yr, 1, 5)
        for k in ks + [n + 1]:
            d_end = fixed[k][1] if k in fixed else (_dt.date(yr, 12, 20) if yr == 2025 else _dt.date(2026, 12, 4))
            span = max((d_end - prev_d).days, 1)
            between = list(range(prev_k + 1, k))
            offs = sorted(rng.integers(1, span, len(between))) if between else []
            for j, o in zip(between, offs):
                dates[j] = prev_d + D(days=int(o))
            if k in fixed:
                dates[k] = fixed[k][1]
            prev_k, prev_d = k, d_end
        for k in range(1, n + 1):
            cid = f"CAPA-{yr}-{k:03d}"
            opened = dates[k]
            story = fixed.get(k, ("", None))[0]
            if story == "S1":
                row = dict(title="IP-400 unexpected shutdowns on battery (suspected cell lot CL-24117)",
                           source="COMPLAINT", product_code="IP400", status="IMPLEMENTATION", risk_level="HIGH",
                           root_cause="Suspected: elevated cell internal resistance in supplier lot CL-24117 causes "
                                      "under-load voltage sag")
            elif story == "S2":
                row = dict(title="PP-20 seal leaks - SEAL step temperature drift on IE1-L2", source="NCR",
                           product_code="PP20", status="INVESTIGATION", risk_level="HIGH",
                           root_cause="Suspected: seal heater controller drift on IE1-L2")
            elif story == "S3":
                row = dict(title="CM-7 false lead-off alarms after firmware 3.8.0", source="COMPLAINT",
                           product_code="CM7", status="IMPLEMENTATION", risk_level="MEDIUM",
                           root_cause="Suspected: lead-off detection threshold regression in firmware 3.8.0")
            elif story == "HIST":
                row = dict(title="SS-60 staple formed-height drift - supplier cartridge lot", source="COMPLAINT",
                           product_code="SS60", status="CLOSED", risk_level="HIGH",
                           root_cause="Supplier cartridge forming die wear")
            else:
                prod = list(cal.PRODUCTS)[int(rng.integers(len(cal.PRODUCTS)))]
                src = pick(rng, cal.CAPA_SOURCES)
                age = (cal.AS_OF_DATE - opened).days
                status = "CLOSED" if age > 150 and rng.random() < 0.8 else ["INVESTIGATION", "IMPLEMENTATION",
                                                                            "EFFECTIVENESS_CHECK"][int(rng.integers(3))]
                row = dict(title=f"{cal.PRODUCTS[prod]['family']} - {src.lower()} driven improvement",
                           source=src, product_code=prod, status=status,
                           risk_level=["LOW", "MEDIUM", "HIGH"][int(rng.choice(3, p=[0.45, 0.4, 0.15]))],
                           root_cause=cal.ROOT_CAUSES[int(rng.integers(len(cal.ROOT_CAUSES)))].title())
            closed = None
            if row["status"] == "CLOSED":
                closed = (cal.HISTORIC_RECALL["capa_closed"] if story == "HIST" else
                          min(opened + D(days=int(rng.integers(45, 200))), cal.WINDOW_END))
            rows.append(dict(capa_id=cid, title=row["title"], source=row["source"], product_code=row["product_code"],
                             opened_date=opened.isoformat(), due_date=(opened + D(days=120)).isoformat(),
                             closed_date=closed.isoformat() if closed else None, status=row["status"],
                             risk_level=row["risk_level"], root_cause=row["root_cause"]))
    return pd.DataFrame(rows)


def _ncrs(rng, lots, fert, capas) -> pd.DataFrame:
    rows = []
    open_capas = capas[capas.source.isin(["NCR", "SUPPLIER"])]
    capa_by_year = {y: list(g.capa_id) for y, g in open_capas.groupby(open_capas.opened_date.str[:4].astype(int))}
    drift_lots = fert[(fert.product_code == cal.S2["product"]) & (fert.line_id == cal.S2["line"]) &
                      (fert.start >= cal.S2["drift_start"]) & (fert.start < cal.S2["corrected"])]
    for l in lots.itertuples():
        if l.material_type == "ROH":
            if l.status == "BLOCKED" or rng.random() < cal.INCOMING_NCR_RATE:
                codes = cal.NCR_DEFECTS["ROH"]
                rows.append(dict(lot_id=l.lot_id, material_id=l.material_id, plant_id=l.plant_id, line_id=None,
                                 detected_step="INCOMING", defect_code=codes[int(rng.integers(len(codes)))],
                                 qty_affected=round(float(l.qty * rng.uniform(0.01, 0.1)), 2),
                                 disposition="RETURN_TO_SUPPLIER" if l.status == "BLOCKED" else pick(
                                     rng, cal.NCR_DISPOSITIONS), opened=l.start + D(days=1)))
            continue
        k = int(rng.poisson(cal.NCR_RATE_PER_LOT))
        codes = cal.NCR_DEFECTS[l.product_code if l.material_type == "FERT" else "HALB"]
        if l.material_type == "FERT" and l.product_code == "PP20":
            codes = [c for c in codes if c != cal.S2["ncr_defect"]]
        for _ in range(k):
            rows.append(dict(lot_id=l.lot_id, material_id=l.material_id, plant_id=l.plant_id, line_id=l.line_id,
                             detected_step="FINAL_TEST" if l.material_type == "FERT" else "AOI",
                             defect_code=codes[int(rng.integers(len(codes)))],
                             qty_affected=float(max(1, int(l.qty * rng.uniform(0.005, 0.04)))),
                             disposition=pick(rng, cal.NCR_DISPOSITIONS),
                             opened=l.start + D(days=int(rng.integers(0, 4)))))
    for l in drift_lots.itertuples():
        drift = stories.s2_drift(l.start)
        if drift < 0.8:
            continue
        for _ in range(int(rng.integers(2, 4))):
            rows.append(dict(lot_id=l.lot_id, material_id=l.material_id, plant_id=l.plant_id, line_id=l.line_id,
                             detected_step="LEAK_TEST", defect_code=cal.S2["ncr_defect"],
                             qty_affected=float(max(2, int(l.units * rng.uniform(0.03, 0.12)))),
                             disposition="SCRAP", opened=l.start + D(days=int(rng.integers(2, 7)))))
    df = pd.DataFrame(rows).sort_values(["opened", "lot_id"]).reset_index(drop=True)
    seq = {}
    ids, closed, capa = [], [], []
    for r in df.itertuples():
        y = r.opened.year
        seq[y] = seq.get(y, 0) + 1
        ids.append(f"NCR-{y}-{seq[y]:05d}")
        c = r.opened + D(days=int(rng.integers(5, 40)))
        closed.append(c.isoformat() if c < cal.AS_OF_DATE else None)
        if r.defect_code == cal.S2["ncr_defect"] and r.lot_id in set(drift_lots.lot_id):
            capa.append(cal.S2["capa"])
        elif rng.random() < 0.08 and capa_by_year.get(y):
            pool = capa_by_year[y]
            capa.append(pool[int(rng.integers(len(pool)))])
        else:
            capa.append(None)
    return pd.DataFrame(dict(ncr_id=ids, lot_id=df.lot_id, material_id=df.material_id, plant_id=df.plant_id,
                             line_id=df.line_id, detected_step=df.detected_step, defect_code=df.defect_code,
                             qty_affected=df.qty_affected, disposition=df.disposition,
                             opened_date=[d.isoformat() for d in df.opened], closed_date=closed, capa_id=capa))


def _recalls(w: World, fert) -> list[dict]:
    u = w.units
    hist = w.facts["historic_recall"]
    s1_ip = sorted(fert[(fert.story == "S1") & (fert.product_code == "IP400")].lot_id)

    def countries(lots):
        return sorted(set(u[u.finished_lot_id.isin(set(lots)) & u.country_code.notna()].country_code))

    cm7_fw = set(u[(u.product_code == "CM7") & u.monitored].country_code)
    return [
        dict(recall_id=cal.HISTORIC_RECALL["recall"], title=cal.HISTORIC_RECALL["title"], product_codes=["SS60"],
             classification="CLASS_II", action_type="REMOVAL", initiated_date=hist["initiated"].isoformat(),
             status="CLOSED", health_hazard="Malformed staple lines may cause anastomotic leak or bleeding.",
             scope_lots=sorted(hist["genealogy_lots"] | hist["qms_only_lots"]), scope_firmware=[],
             trigger_component_lots=[hist["trigger"]],
             countries=countries(hist["genealogy_lots"] | hist["qms_only_lots"]), capa_id=cal.HISTORIC_RECALL["capa"],
             description="Removal of SS-60 lots built with the affected staple cartridge lot."),
        dict(recall_id=cal.S1["recall"], title=cal.S1["recall_title"], product_codes=["IP400"],
             classification="CLASS_II", action_type="CORRECTION", initiated_date=cal.S1["recall_initiated"].isoformat(),
             status="ONGOING", health_hazard="Unexpected shutdown on battery may interrupt infusion therapy.",
             scope_lots=s1_ip, scope_firmware=[], trigger_component_lots=[cal.S1["cell_lot"]],
             countries=countries(s1_ip), capa_id=cal.S1["capa"],
             description="Field correction: replace the battery pack of IP-400 pumps built with cells from "
                         "supplier lot CL-24117."),
        dict(recall_id=cal.S3["fsn"], title=cal.S3["fsn_title"], product_codes=["CM7"], classification="CLASS_II",
             action_type="FSN_SOFTWARE", initiated_date=cal.S3["fsn_date"].isoformat(), status="ONGOING",
             health_hazard="Repeated false alarms may cause alarm fatigue and delayed response.",
             scope_lots=[], scope_firmware=[cal.S3["firmware"]], trigger_component_lots=[],
             countries=sorted(cm7_fw), capa_id=cal.S3["capa"],
             description="Field safety notice: update CM-7 monitors on firmware 3.8.0 to 3.8.1 over the air."),
    ]


# ===================================================================================================== telemetry
def _telemetry_days(w: World):
    fleet = w.fleet
    rng = np.random.default_rng([cal.SEED, 7])
    days = [cal.TELEMETRY_START + D(days=k) for k in range((cal.TELEMETRY_END - cal.TELEMETRY_START).days + 1)]
    n_days = len(days)
    # trap plan: which day gets how many of each trap
    plan = {"unreg": rng.multinomial(cal.S5["telemetry_unregistered"], np.full(n_days, 1 / n_days)),
            "future": rng.multinomial(cal.S5["telemetry_future"], np.full(n_days, 1 / n_days)),
            "battery": rng.multinomial(cal.S5["telemetry_battery_range"], np.full(n_days, 1 / n_days))}
    unreg_serials = [f"PP225{990001 + k:06d}" for k in range(3)] + [f"CM725{990001 + k:06d}" for k in range(2)]
    counts = {"events": 0, "duplicates": 0, "unregistered": 0, "future": 0, "battery": 0}
    chunk = 10
    for c0 in range(0, n_days, chunk):
        cdays = days[c0:c0 + chunk]
        ev = sim.simulate_window(fleet, ts(cdays[0]), ts(cdays[-1]) + D(days=1), [cal.SEED, 1000 + c0])
        by_day: dict[str, list[dict]] = {}
        for e in ev:
            by_day.setdefault(e["eventTime"][:10], []).append(e)
        for k, day in enumerate(cdays):
            di = c0 + k
            recs = by_day.get(day.isoformat(), [])
            counts["events"] += len(recs)
            out = []
            ndup = int(rng.binomial(len(recs), cal.TELEMETRY_DUPLICATE_RATE))
            dup_ix = set(rng.choice(len(recs), ndup, replace=False)) if ndup else set()
            for j, e in enumerate(recs):
                out.append(e)
                if j in dup_ix:
                    out.append(json.loads(json.dumps(e)))
            counts["duplicates"] += ndup
            for t in range(int(plan["unreg"][di])):
                s = unreg_serials[t % len(unreg_serials)]
                at = ts(day, 0.25 + rng.uniform(0, 23))
                out.append(dict(messageId=f"{s}-{int(at.timestamp())}-u{t}", deviceSerial=s,
                                productCode="PP20" if s.startswith("PP") else "CM7", eventTime=iso(at), firmware="2.5.0" if s.startswith("PP")
                    else "3.7.2", metrics={"battery_v": 3.85, "battery_soc_pct": 77.0, "temp_c": 33.0},
                    alarms=[], connectivity={"rssi_dbm": -70, "gateway_id": "GW-IE-01"}, geo={"country": "IE"}))
                counts["unregistered"] += 1
            for t in range(int(plan["future"][di])):
                if not recs:
                    break
                e = json.loads(json.dumps(recs[int(rng.integers(len(recs)))]))
                e["messageId"] = f"{e['messageId']}-f{t}"
                e["eventTime"] = cal.S5["future_event_time"]
                out.append(e)
                counts["future"] += 1
            for t in range(int(plan["battery"][di])):
                if not recs:
                    break
                e = json.loads(json.dumps(recs[int(rng.integers(len(recs)))]))
                e["messageId"] = f"{e['messageId']}-g{t}"
                e["metrics"]["battery_v"] = cal.S5_BATTERY_GLITCH_VALUES[t % 2]
                t_ev = _dt.datetime.strptime(e["eventTime"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) + D(seconds=60)
                e["eventTime"] = iso(t_ev)
                out.append(e)
                counts["battery"] += 1
            yield day, out
    w.telemetry_traps = counts


# ===================================================================================================== writer
def _clear(path: str) -> None:
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
        return
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if os.path.isdir(p):
            shutil.rmtree(p)
        else:
            os.remove(p)


def _write_df(df: pd.DataFrame, path: str) -> None:
    if path.endswith(".csv"):
        df.to_csv(path, index=False, date_format="%Y-%m-%d")
    elif path.endswith(".json"):
        with open(path, "w", encoding="utf-8") as fh:
            for rec in df.to_dict(orient="records"):
                fh.write(json.dumps({k: _js(v) for k, v in rec.items()}, separators=(",", ":")) + "\n")
    elif path.endswith(".parquet"):
        buf = io.BytesIO()
        df.to_parquet(buf, index=False, coerce_timestamps="us", allow_truncated_timestamps=True)
        with open(path, "wb") as fh:
            fh.write(buf.getvalue())
    else:
        raise ValueError(path)


def _js(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return None if math.isnan(v) else float(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (_dt.datetime, pd.Timestamp)):
        return iso(v)
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_js(x) for x in v]
    return v


def write_landing(w: World, root: str, log=print) -> dict:
    """Write every §4 file under ``root`` (cleared first). Returns {folder: files} + telemetry counts."""
    _clear(root)
    summary = {}
    for folder, files in sorted(w.tables.items()):
        d = os.path.join(root, folder)
        os.makedirs(d, exist_ok=True)
        for name, df in files:
            if isinstance(df, list):
                df = pd.DataFrame(df)
            _write_df(df, os.path.join(d, name))
        summary[folder] = sum(len(df) for _n, df in files)
        log(f"landing {folder}: {len(files)} file(s), {summary[folder]} rows")
    if w.include_telemetry:
        d = os.path.join(root, "iot", "telemetry")
        os.makedirs(d, exist_ok=True)
        n = 0
        for day, recs in w.telemetry_days():
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=5, mtime=0) as gz:
                gz.write("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in recs).encode("utf-8"))
            with open(os.path.join(d, f"telemetry_{day:%Y%m%d}.ndjson.gz"), "wb") as fh:
                fh.write(buf.getvalue())
            n += len(recs)
        summary["iot/telemetry"] = n
        log(f"landing iot/telemetry: {n} records; traps {w.telemetry_traps}")
    return summary
