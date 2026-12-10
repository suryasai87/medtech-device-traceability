"""IoT telemetry simulator for the monitored fleet (CONTRACT §3, §4 ``iot/telemetry/``, §7 simulate_tick).

Public API (``src/jobs/simulate_tick.py`` imports it to append live 6-hour ticks):

    simulate_window(fleet, start_ts, end_ts, rng_state) -> list[dict]
        Every reading of every device in ``fleet`` whose event time falls in ``[start_ts, end_ts)`` — one reading
        per device per 6-hour slot (slot start + the device's fixed ``phase_min``). Each dict is exactly one NDJSON
        line of the landing contract: ``messageId, deviceSerial, productCode, eventTime (ISO Z), firmware,
        metrics{...}, alarms[{code, severity}], connectivity{rssi_dbm, gateway_id}, geo{country}``.
        ``start_ts`` / ``end_ts``: ``datetime`` (naive = UTC) or epoch seconds. ``rng_state``: an int seed, a
        ``numpy.random.Generator`` or a bit-generator state dict; it drives only the per-reading noise and alarm
        draws. The deterministic part of every trajectory (baselines, S1 battery sag, failure precursors, firmware
        schedule incl. the S3 3.8.0 rollout, cell imbalance from IP400 4.3.0) is a pure function of the event time,
        so consecutive windows join without a seam whatever the window size: a 6-hour tick after as_of continues
        exactly where the 120-day history stopped. A device emits nothing before ``enroll_ts`` or from ``end_ts``
        (failure / return) on.

    load_fleet(path) -> list[dict]       read the fleet the generator wrote (gzip JSON list; ``FLEET_FILE``)
    dump_fleet(fleet, path) -> None      write it (generate_sources does, under the checkpoints volume)
    FLEET_FILE = "sim/fleet.json.gz"     relative to /Volumes/<catalog>/<prefix>bronze/checkpoints/
    SLOT_SECONDS = 21600                 6 h

Fleet record (JSON-serialisable dict): ``serial_number, product_code, country_code, gateway_id, phase_min,
enroll_ts, end_ts (null = still in service), base {metric: level}, rssi_base, fw [[from_ts, version], ...],
sag {kind FAIL|MILD, onset_ts, end_ts, v_drop, runtime_drop} | null, precursor {kind OCCLUSION|MOTOR|THERMAL|
BATTERY|PRESSURE_DROP, onset_ts, end_ts} | null``. Timestamps are epoch seconds (UTC).
"""
from __future__ import annotations

import datetime as _dt
import gzip
import json
import math
from typing import Any, Iterable

import numpy as np

from synthetic import calibration as cal

SLOT_SECONDS = cal.TELEMETRY_INTERVAL_H * 3600
FLEET_FILE = "sim/fleet.json.gz"
_ALARMS = {code: (sev, fam, set(prods), rate) for code, _d, sev, fam, prods, rate in cal.ALARM_CODES}
_METRIC_ORDER = ("battery_v", "battery_soc_pct", "temp_c", "motor_current_ma", "pressure_kpa", "flow_rate_ml_h",
                 "lead_impedance_kohm", "runtime_on_battery_min")
_ROUND = {"battery_v": 3, "battery_soc_pct": 1, "temp_c": 2, "motor_current_ma": 1, "pressure_kpa": 2,
          "flow_rate_ml_h": 2, "lead_impedance_kohm": 2, "runtime_on_battery_min": 1, "cell_imbalance_mv": 1}


def epoch(ts: Any) -> float:
    """``datetime`` (naive = UTC) / ``date`` / epoch number -> epoch seconds."""
    if isinstance(ts, (int, float, np.integer, np.floating)):
        return float(ts)
    if isinstance(ts, _dt.datetime):
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=_dt.timezone.utc)
        return ts.timestamp()
    if isinstance(ts, _dt.date):
        return _dt.datetime(ts.year, ts.month, ts.day, tzinfo=_dt.timezone.utc).timestamp()
    raise TypeError(f"unsupported timestamp {ts!r}")


def iso(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts, tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rng(rng_state: Any) -> np.random.Generator:
    if isinstance(rng_state, np.random.Generator):
        return rng_state
    if isinstance(rng_state, dict):
        bg = np.random.PCG64()
        bg.state = rng_state
        return np.random.Generator(bg)
    return np.random.default_rng(rng_state)


def firmware_at(dev: dict, t: float) -> str | None:
    fw = None
    for since, version in dev.get("fw") or []:
        if since <= t:
            fw = version
        else:
            break
    return fw


def _sag_progress(sag: dict | None, t: np.ndarray) -> np.ndarray:
    if not sag:
        return np.zeros_like(t)
    span = max(sag["end_ts"] - sag["onset_ts"], 1.0)
    return np.clip((t - sag["onset_ts"]) / span, 0.0, 1.0)


def _precursor_progress(pre: dict | None, t: np.ndarray) -> np.ndarray:
    if not pre:
        return np.zeros_like(t)
    span = max(pre["end_ts"] - pre["onset_ts"], 1.0)
    return np.clip((t - pre["onset_ts"]) / span, 0.0, 1.0)


def _device_events(dev: dict, start: float, end: float) -> np.ndarray:
    """Event times of one device in [start, end)."""
    lo = max(start, float(dev["enroll_ts"]))
    hi = end if dev.get("end_ts") is None else min(end, float(dev["end_ts"]))
    if hi <= lo:
        return np.empty(0)
    phase = float(dev["phase_min"]) * 60.0
    k0 = math.floor((lo - phase) / SLOT_SECONDS)
    k1 = math.ceil((hi - phase) / SLOT_SECONDS) + 1
    t = np.arange(k0, k1, dtype=np.float64) * SLOT_SECONDS + phase
    return t[(t >= lo) & (t < hi)]


def simulate_device(dev: dict, t: np.ndarray, rng: np.random.Generator) -> list[dict]:
    """Readings of one device at event times ``t`` (see module docstring)."""
    if t.size == 0:
        return []
    prod = dev["product_code"]
    prof = cal.METRICS[prod]
    base = dev["base"]
    n = t.size
    day_frac = (t % 86400.0) / 86400.0
    diurnal = np.sin(2 * np.pi * (day_frac - 0.25))
    vals: dict[str, np.ndarray] = {}
    for m in _METRIC_ORDER:
        if m not in prof:
            continue
        noise_sd = prof[m][2]
        level = float(base[m])
        if m == "battery_soc_pct":
            v = level + 9.0 * diurnal + rng.normal(0, noise_sd, n)
            vals[m] = np.clip(v, 5.0, 100.0)
            continue
        if m == "flow_rate_ml_h":
            vals[m] = np.full(n, level)
            continue
        v = level + rng.normal(0, noise_sd, n)
        if m == "temp_c":
            v = v + 0.6 * diurnal
        vals[m] = v
    if "battery_v" in vals:
        soc = vals["battery_soc_pct"]
        k = 0.25 if prod in ("IP400", "VT3") else 0.08
        vals["battery_v"] = vals["battery_v"] + k * (soc - 80.0) / 20.0
    # S1 battery sag (cell lot CL-24117): under-load voltage and runtime fall, imbalance grows
    sag = dev.get("sag")
    p_sag = _sag_progress(sag, t)
    if sag:
        vals["battery_v"] = vals["battery_v"] - sag["v_drop"] * np.power(p_sag, 1.5)
        if "runtime_on_battery_min" in vals:
            vals["runtime_on_battery_min"] = vals["runtime_on_battery_min"] * (1.0 - sag["runtime_drop"] * p_sag)
    pre = dev.get("precursor")
    p_pre = _precursor_progress(pre, t)
    if pre:
        kind = pre["kind"]
        if kind == "MOTOR" and "motor_current_ma" in vals:
            vals["motor_current_ma"] = vals["motor_current_ma"] * (1.0 + 0.35 * p_pre)
        elif kind == "THERMAL":
            vals["temp_c"] = vals["temp_c"] + 10.0 * np.power(p_pre, 1.3)
        elif kind == "BATTERY" and "battery_v" in vals:
            drop = 1.2 if prod in ("IP400", "VT3") else 0.35
            vals["battery_v"] = vals["battery_v"] - drop * np.power(p_pre, 1.5)
            if "runtime_on_battery_min" in vals:
                vals["runtime_on_battery_min"] = vals["runtime_on_battery_min"] * (1.0 - 0.5 * p_pre)
        elif kind == "PRESSURE_DROP" and "pressure_kpa" in vals:
            vals["pressure_kpa"] = vals["pressure_kpa"] * (1.0 - 0.45 * p_pre)
        elif kind == "OCCLUSION" and "pressure_kpa" in vals:
            vals["pressure_kpa"] = vals["pressure_kpa"] * (1.0 + 0.8 * p_pre)
    if "runtime_on_battery_min" in vals:
        vals["runtime_on_battery_min"] = np.clip(vals["runtime_on_battery_min"] * (vals["battery_soc_pct"] / 85.0),
                                                 5.0, None)
    fws = [firmware_at(dev, float(x)) for x in t]
    imb_on = np.array([prod == cal.CELL_IMBALANCE_FIRMWARE[0] and fw is not None
                       and _ver(fw) >= _ver(cal.CELL_IMBALANCE_FIRMWARE[1]) for fw in fws])
    imb = None
    if imb_on.any():
        b = cal.METRICS[prod]["cell_imbalance_mv"]
        imb = float(base.get("cell_imbalance_mv", b[0])) + rng.normal(0, b[2], n)
        if sag:
            imb = imb + (70.0 if sag["kind"] == "FAIL" else 9.0) * np.power(p_sag, 1.2)
        imb = np.clip(imb, 0.0, None)
    # alarms
    alarms: list[list[tuple[str, str]]] = [[] for _ in range(n)]
    u = rng.random((len(_ALARMS), n))
    for i, (code, (sev, fam, prods, rate)) in enumerate(_ALARMS.items()):
        if prod not in prods:
            continue
        r = np.full(n, rate)
        if code == "E-BAT-201" and "battery_v" in vals:
            if sag:
                r = r + (0.55 if sag["kind"] == "FAIL" else 0.012) * np.power(p_sag, 2.0)
            r = np.where(vals["battery_v"] < cal.S1["battery_threshold_v"], np.maximum(r, 0.5), r)
            if pre and pre["kind"] == "BATTERY":
                r = r + 0.4 * np.power(p_pre, 2.0)
        if code == "E-BAT-205" and pre and pre["kind"] == "BATTERY":
            r = r + 0.4 * np.power(p_pre, 2.0)
        if code == "E-LEAD-OFF":
            mult = np.array([cal.LEAD_OFF_FIRMWARE_MULTIPLIER.get(fw or "", 1.0) for fw in fws])
            r = r * mult
        if code in ("E-OCC-110",) and pre and pre["kind"] in ("OCCLUSION",):
            r = r + 0.15 * p_pre
        if code == "E-PRES-150" and pre and pre["kind"] in ("MOTOR", "OCCLUSION"):
            r = r + 0.12 * p_pre
        if code == "E-TEMP-301":
            r = np.where(vals["temp_c"] > cal.HEALTH["temp_alert_c"], np.maximum(r, 0.6), r)
        hit = u[i] < r
        for j in np.nonzero(hit)[0]:
            alarms[j].append((code, sev))
    rssi = float(dev["rssi_base"]) + rng.normal(0, 4.0, n)
    out = []
    serial = dev["serial_number"]
    gw = dev["gateway_id"]
    country = dev["country_code"]
    for j in range(n):
        ts = float(t[j])
        metrics = {m: round(float(vals[m][j]), _ROUND[m]) for m in _METRIC_ORDER if m in vals}
        if imb is not None and imb_on[j]:
            metrics["cell_imbalance_mv"] = round(float(imb[j]), 1)
        out.append({
            "messageId": f"{serial}-{int(ts)}",
            "deviceSerial": serial,
            "productCode": prod,
            "eventTime": iso(ts),
            "firmware": fws[j],
            "metrics": metrics,
            "alarms": [{"code": c, "severity": s} for c, s in alarms[j]],
            "connectivity": {"rssi_dbm": int(round(rssi[j])), "gateway_id": gw},
            "geo": {"country": country},
        })
    return out


def simulate_window(fleet: Iterable[dict], start_ts: Any, end_ts: Any, rng_state: Any) -> list[dict]:
    """Readings of every fleet device in ``[start_ts, end_ts)`` ordered by event time (see module docstring)."""
    start, end = epoch(start_ts), epoch(end_ts)
    rng = _rng(rng_state)
    events: list[dict] = []
    for dev in fleet:
        t = _device_events(dev, start, end)
        if t.size:
            events.extend(simulate_device(dev, t, rng))
    events.sort(key=lambda e: (e["eventTime"], e["deviceSerial"]))
    return events


def _ver(v: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in v.split("."))
    except (AttributeError, ValueError):
        return (0,)


def dump_fleet(fleet: list[dict], path: str) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(fleet, fh, separators=(",", ":"))


def load_fleet(path: str) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)
