"""Offline tests: failure-model split, risk bands, metrics, the top-driver heuristic and lead-time rows."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "src", ROOT / "src" / "jobs"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import score_failure_risk as S  # noqa: E402
import simulate_tick as ST  # noqa: E402
import train_failure_model as T  # noqa: E402


def frame():
    rows = []
    for s in range(40):
        fail = dt.date(2026, 10, 20) if s % 10 == 0 else None
        for w in range(12):
            we = dt.date(2026, 8, 16) + dt.timedelta(days=7 * w)
            sag = fail is not None and (fail - we).days <= 30
            rows.append({"serial_number": f"SN{s:03d}", "week_end": we, "product_code": "IP400" if s % 2 else "PP20",
                         "finished_lot_id": "FL-A" if s % 10 == 0 else "FL-B", "country_code": "DE",
                         "failed_next_30d": int(fail is not None and 0 < (fail - we).days <= 30),
                         "failure_date": fail,
                         "battery_v_min_7d": (10.4 if sag else 11.9) if s % 2 else (3.5 if sag else 3.85),
                         "alarm_count_7d": 3.0 if sag else 0.0})
    return pd.DataFrame(rows)


def test_at_risk_rows_and_time_split():
    df = frame()
    kept = T.at_risk_rows(df)
    failed = kept[kept.serial_number == "SN000"]
    assert (pd.to_datetime(failed.week_end) < pd.Timestamp("2026-10-20")).all()
    assert len(kept[kept.serial_number == "SN001"]) == 12
    train, test = T.time_split(kept)
    assert (pd.to_datetime(train.week_end) < pd.Timestamp(T.SPLIT_DATE)).all()
    assert (pd.to_datetime(test.week_end) >= pd.Timestamp(T.SPLIT_DATE)).all()
    assert len(train) + len(test) == len(kept)


def test_band_thresholds():
    y = np.array([0] * 90 + [1] * 10)
    p = np.concatenate([np.linspace(0.0, 0.3, 90), np.linspace(0.5, 0.9, 10)])
    high, medium = T.band_thresholds(y, p, recall_target=0.7, min_precision=0.2, medium_fraction=0.35)
    assert (p[y == 1] >= high).mean() >= 0.7
    assert medium == pytest.approx(high * 0.35)
    assert T.risk_band(high, high, medium) == "HIGH"
    assert T.risk_band(medium, high, medium) == "MEDIUM"
    assert T.risk_band(medium / 2, high, medium) == "LOW"
    with pytest.raises(ValueError):
        T.band_thresholds(np.zeros(5), np.zeros(5))


def test_classification_metrics():
    y = np.array([0, 0, 1, 1])
    m = T.classification_metrics(y, np.array([0.1, 0.2, 0.8, 0.9]), high=0.5)
    assert m["roc_auc"] == 1.0 and m["precision_at_high"] == 1.0 and m["recall_at_high"] == 1.0
    assert m["rows"] == 4 and m["positives"] == 2


def test_hgb_learns_the_toy_signal():
    from sklearn.ensemble import HistGradientBoostingClassifier

    df = T.at_risk_rows(frame())
    feats = ["battery_v_min_7d", "alarm_count_7d"]
    m = HistGradientBoostingClassifier(random_state=1, max_iter=50).fit(df[feats], df["failed_next_30d"])
    p = m.predict_proba(df[feats])[:, 1]
    assert T.classification_metrics(df["failed_next_30d"], p, 0.5)["roc_auc"] > 0.9


def test_out_of_fold_scores_every_row_without_self_scoring():
    df = T.at_risk_rows(frame()).reset_index(drop=True)
    oof = T.out_of_fold(df, ["battery_v_min_7d", "alarm_count_7d"], seed=1, folds=4)
    assert oof.shape == (len(df),) and ((oof >= 0) & (oof <= 1)).all()
    assert T.classification_metrics(df["failed_next_30d"], oof, 0.5)["roc_auc"] > 0.6   # 4 failing devices only


def test_top_drivers_heuristic():
    df = T.at_risk_rows(frame())
    feats = ["battery_v_min_7d", "alarm_count_7d"]
    stats = S.reference_stats(df, feats)
    assert stats["direction"] == {"battery_v_min_7d": -1, "alarm_count_7d": 1}
    row = {"product_code": "IP400", "battery_v_min_7d": 10.4, "alarm_count_7d": 3.0}
    drivers = S.top_drivers(row, feats, {"battery_v_min_7d": 0.2, "alarm_count_7d": 0.1}, stats)
    assert [d["feature"] for d in drivers] == ["battery_v_min_7d", "alarm_count_7d"]
    assert drivers[0]["direction"] == "low" and drivers[1]["direction"] == "high"
    json.dumps(drivers)
    healthy = {"product_code": "IP400", "battery_v_min_7d": 11.9, "alarm_count_7d": 0.0}
    assert S.top_drivers(healthy, feats, {"battery_v_min_7d": 0.2, "alarm_count_7d": 0.1}, stats) == []
    assert S.top_drivers({"product_code": "TK9"}, feats, {}, stats) == []


def test_lead_rows():
    hist = pd.DataFrame([
        {"serial_number": "A", "week_end": dt.date(2026, 9, 20), "risk_band": "MEDIUM"},
        {"serial_number": "A", "week_end": dt.date(2026, 9, 27), "risk_band": "HIGH"},
        {"serial_number": "A", "week_end": dt.date(2026, 10, 4), "risk_band": "HIGH"},
        {"serial_number": "B", "week_end": dt.date(2026, 9, 27), "risk_band": "LOW"},
        {"serial_number": "C", "week_end": dt.date(2026, 11, 1), "risk_band": "HIGH"},   # after its failure
    ])
    failed = pd.DataFrame([
        {"serial_number": "A", "product_code": "IP400", "finished_lot_id": "FL-IP400-26-0141",
         "failure_date": dt.date(2026, 10, 15)},
        {"serial_number": "B", "product_code": "IP400", "finished_lot_id": "FL-X", "failure_date": dt.date(2026, 10, 1)},
        {"serial_number": "C", "product_code": "CM7", "finished_lot_id": "FL-Y", "failure_date": dt.date(2026, 10, 30)},
    ])
    rows = S.lead_rows(failed, hist, {"FL-IP400-26-0141"})
    assert rows[0] == ("A", "IP400", "FL-IP400-26-0141", dt.date(2026, 9, 27), dt.date(2026, 10, 15), 18, True)
    assert rows[1][3] is None and rows[1][5] is None and rows[1][6] is False
    assert rows[2][3] is None
    assert S.first_high_weeks(hist) == {"A": dt.date(2026, 9, 27), "C": dt.date(2026, 11, 1)}


def test_simulator_tick_window_and_state():
    as_of = dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc)
    s, e = ST.next_window(None, as_of, 21600)
    assert (s, e) == (as_of, as_of + dt.timedelta(hours=6))
    s2, e2 = ST.next_window(e, as_of, 21600)
    assert s2 == e and e2 == e + dt.timedelta(hours=6)
    assert ST.file_name(s) == "telemetry_tick_20261208T0000Z.json.gz"
    assert ST.window_due(e, e) and not ST.window_due(e, e - dt.timedelta(seconds=1))
    st = ST.initial_rng_state(20261209)
    assert json.loads(ST.encode_state(st))["bit_generator"] == "PCG64"
    assert ST.initial_rng_state(20261209) == st


def test_simulator_continues_trajectories(tmp_path):
    sim = pytest.importorskip("synthetic.telemetry_sim")
    from synthetic import calibration as K

    t_end = dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc).timestamp()
    dev = {"serial_number": "SN-IP400-S1", "product_code": "IP400", "country_code": "DE", "gateway_id": "GW-DE-1",
           "phase_min": 17, "enroll_ts": t_end - 120 * 86400, "end_ts": None,
           "base": {m: v[0] for m, v in K.METRICS["IP400"].items()}, "rssi_base": -60.0,
           "fw": [[t_end - 200 * 86400, "4.2.1"]],
           "sag": {"kind": "FAIL", "onset_ts": t_end - 20 * 86400, "end_ts": t_end + 20 * 86400, "v_drop": 1.55,
                   "runtime_drop": 0.72}, "precursor": None}
    s, e = ST.next_window(None, K.AS_OF, sim.SLOT_SECONDS)
    events = sim.simulate_window([dev], s, e, np.random.Generator(np.random.PCG64(1)))
    assert len(events) == 1 and events[0]["eventTime"].startswith("2026-12-08T00:17")
    path = tmp_path / "iot" / "telemetry" / ST.file_name(s)
    assert ST.write_ndjson_gz(events, str(path), str(tmp_path / "iot" / "_tmp")) == 1
    import gzip

    with gzip.open(path, "rt") as fh:
        assert json.loads(fh.readline())["deviceSerial"] == "SN-IP400-S1"
    assert not list((tmp_path / "iot" / "_tmp").iterdir())
