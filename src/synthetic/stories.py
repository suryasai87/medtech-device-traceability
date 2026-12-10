"""Planted signals S1-S7 (CONTRACT §3): the deterministic overrides the generic generator applies.

Each function documents which part of the world it bends. ``generate.py`` calls them at fixed points so the
generic world stays realistic around the planted stories:

  S1  ``s1_select_lots``       9 IP400 + 1 VT3 finished lots fed by 4 battery-pack lots built from cell lot CL-24117
      ``s1_failures``          ~9 % of the installed affected units fail (unexpected shutdown) with a battery sag
  S2  ``s2_seal_means``        PP20 IE1-L2 SEAL seal_temp_c daily means: clean before the drift, +0.15 C/day after
      ``s2_leak_complaints``   LEAK-SEAL complaints from the drift lots on a fixed weekly schedule
  S3  ``s3_ota`` / ``s3_complaints``  CM7 3.8.0 rollout to 70 % of the monitored CM7 and its false-alarm complaints
  S4  ``s4_select_lots``       6 TK9 lots fed by 4 machined-tray lots from Ti bar lot TI-5531
  S5  ``s5_*``                 exact-count data-quality traps
  S6 / S7                      the GDPR erasure subject and the SCD2 customer move (customers / contacts)
"""
from __future__ import annotations

import datetime as _dt

import numpy as np
import pandas as pd

from synthetic import calibration as cal

D = _dt.timedelta


def week_start(d: _dt.date) -> _dt.date:
    return d - D(days=d.weekday())


# ------------------------------------------------------------------------------------------------------------- S1 / S4
def s1_select_lots(fert: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Mark the S1 lots (``story='S1'``) and size them so ~1,800 units are affected."""
    fert = fert.copy()
    ip = fert[(fert.product_code == "IP400")].sort_values("start")
    first = ip[ip.start >= cal.S1["ip400_first_start"]].index[:9]
    fert.loc[first, "story"] = "S1"
    lo, hi = cal.S1["ip400_lot_size"]
    fert.loc[first, "units"] = rng.integers(lo, hi + 1, len(first))
    vt = fert[(fert.product_code == "VT3")].sort_values("start")
    v = vt[vt.start >= cal.S1["vt3_start"]].index[:1]
    fert.loc[v, "story"] = "S1"
    return fert


def s4_select_lots(fert: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    fert = fert.copy()
    tk = fert[(fert.product_code == "TK9")].sort_values("start")
    sel = tk[tk.start >= cal.S4["tk9_first_start"]].index[: cal.S4["tk9_lots"]]
    fert.loc[sel, "story"] = "S4"
    lo, hi = cal.S4["tk9_lot_size"]
    fert.loc[sel, "units"] = rng.integers(lo, hi + 1, len(sel))
    return fert


def group_build_dates(story: str, first_start: _dt.date, n: int) -> list[_dt.date]:
    """Build dates of the shared sub-assembly lots of a planted group (S1 packs: first 3 fixed; S4 trays)."""
    if story == "S1":
        return list(cal.S1["pack_build_dates"])
    return [first_start - D(days=16 - 2 * i) for i in range(n)]


# ------------------------------------------------------------------------------------------------------------- S2
def we_violations(means: np.ndarray, cl: float, sigma: float) -> np.ndarray:
    """Western Electric rules 1-3 on a sequence of subgroup means (pure numpy twin of ``mdt.spc``)."""
    n = len(means)
    out = np.zeros(n, dtype=bool)
    if sigma <= 0:
        return out
    dev = means - cl
    out |= np.abs(dev) > 3 * sigma
    side = np.sign(dev)
    r2 = cal.SPC_RULE2_RUN
    for i in range(r2 - 1, n):
        w = side[i - r2 + 1:i + 1]
        if np.all(w > 0) or np.all(w < 0):
            out[i] = True
    r3 = cal.SPC_RULE3_RUN
    diff = np.sign(np.diff(means))
    for i in range(r3 - 1, n):
        w = diff[i - r3 + 1:i]
        if len(w) == r3 - 1 and (np.all(w > 0) or np.all(w < 0)):
            out[i] = True
    return out


def s2_seal_means(days: list[_dt.date], rng: np.random.Generator) -> np.ndarray:
    """Daily subgroup means of the S2 series: no WE violation before the drift window, then +0.15 C/day."""
    s2 = cal.S2
    sigma_m = s2["sample_sd"] / np.sqrt(s2["samples_per_day"])
    noise = rng.normal(0.0, sigma_m, len(days))
    drift = np.array([_drift(d) for d in days])
    clean_until = s2["spc_violation_window"][0]
    pre = np.array([d < clean_until for d in days])
    base_n = sum(1 for d in days if (d - days[0]).days < cal.SPC_BASELINE_DAYS)
    r2, r3 = cal.SPC_RULE2_RUN, cal.SPC_RULE3_RUN
    noise = np.clip(noise, -2.4 * sigma_m, 2.4 * sigma_m)
    for _ in range(2000):
        means = s2["target"] + noise + drift
        cl = float(np.mean(means[:base_n]))
        sd = float(np.std(means[:base_n], ddof=1))
        viol = np.nonzero(we_violations(means, cl, sd) & pre)[0]
        if viol.size == 0:
            return means
        i = int(viol[0])
        dev = means - cl
        if abs(dev[i]) > 3 * sd:                                   # rule 1: pull the point in
            noise[i] *= 0.5
            continue
        side = np.sign(dev[max(0, i - r2 + 1):i + 1])
        if i >= r2 - 1 and (np.all(side > 0) or np.all(side < 0)):  # rule 2: move a pre-drift point across the CL
            cand = [j for j in range(i - r2 + 1, i + 1) if drift[j] == 0]
            j = cand[len(cand) // 2]
            noise[j] = -np.sign(dev[j]) * (abs(noise[j]) + 0.3 * sigma_m) + (cl - s2["target"])
            continue
        noise[i - 1], noise[i - 2] = noise[i - 2], noise[i - 1]      # rule 3: break the monotone run
        if i >= r3 and drift[i - 1] == 0 and drift[i - 2] == 0 and noise[i - 1] == noise[i - 2]:
            noise[i - 1] += 0.2 * sigma_m
    raise RuntimeError("S2 seal series could not be made violation-free before the drift window")


def _drift(d: _dt.date) -> float:
    s2 = cal.S2
    if d < s2["drift_start"] or d >= s2["corrected"]:
        return 0.0
    end = min(d, s2["drift_plateau"])
    return s2["drift_per_day"] * (end - s2["drift_start"]).days


def s2_drift(d: _dt.date) -> float:
    return _drift(d)


def s2_leak_weeks() -> list[tuple[_dt.date, int]]:
    return [(_dt.date.fromisoformat(k), v) for k, v in sorted(cal.S2["leak_weekly"].items())]


# ------------------------------------------------------------------------------------------------------------- truth
def truth_manifest() -> pd.DataFrame:
    return pd.DataFrame(cal.TRUTH_MANIFEST, columns=["signal_id", "title", "expectation", "entity_ids"])
