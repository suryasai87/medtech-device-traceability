"""Job task ``score_failure_risk`` — champion failure model → risk history, latest risk, lead time (CONTRACT §7).

1. Loads ``<catalog>.<prefix>gold.device_failure_model@champion`` (sklearn flavor) and its band thresholds (model
   version tags written by ``train_failure_model``).
2. Scores every at-risk week of ``gold_device_features_weekly`` → ``device_failure_risk_history`` (overwritten: the
   history of the current champion).
3. Latest week per device → ``device_failure_risk`` with ``top_drivers`` (heuristic, see :func:`top_drivers`),
   ``has_failed`` and ``first_high_risk_week``.
4. Every device that failed → ``ml_lead_time``: first HIGH week before the failure, ``lead_days`` = failure date −
   that week, ``s1_affected`` = finished lot downstream of the S1 cell lot in ``gold_lot_closure``.

``top_drivers`` heuristic (no SHAP dependency): for each feature, a robust z-score of the device's value against the
training-split median / IQR of the same product, signed by the feature's risk direction (sign of its Spearman
correlation with the label on the training split), weighted by the champion's permutation importance; the three
largest positive contributions become ``[{"feature", "value", "direction": "high" | "low"}]`` (direction = the
value is above / below the product median). It explains, it does not decompose the model output.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

TOP_N = 3


# ── pure helpers (unit-tested) ───────────────────────────────────────────────────────────────────────────────
def reference_stats(train: Any, features: list[str]) -> dict[str, Any]:
    """Per product: median and robust scale (IQR / 1.349, falling back to std, then 1) of every feature on the
    training split; per feature: risk direction = sign of the Spearman correlation with the label (0 when none)."""
    import pandas as pd

    stats: dict[str, Any] = {"by_product": {}, "direction": {}}
    for product, g in train.groupby("product_code"):
        med = g[features].median(numeric_only=True)
        iqr = g[features].quantile(0.75) - g[features].quantile(0.25)
        std = g[features].std(numeric_only=True)
        scale = {}
        for f in features:
            s = iqr.get(f)
            if s is None or not math.isfinite(s) or s <= 0:
                s = std.get(f) * 1.349 if std.get(f) is not None and math.isfinite(std.get(f)) else 0.0
            scale[f] = float(s) / 1.349 if s and s > 0 else 1.0
        stats["by_product"][str(product)] = {"median": {f: (None if pd.isna(med.get(f)) else float(med.get(f)))
                                                        for f in features}, "scale": scale}
    import warnings

    y = train["failed_next_30d"].astype(float)
    for f in features:
        x = train[f]
        ok = x.notna()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)       # constant slices: no correlation, direction 0
            corr = x[ok].rank().corr(y[ok].rank()) if ok.sum() > 10 and x[ok].nunique() > 1 else float("nan")
        stats["direction"][f] = 0 if corr is None or not math.isfinite(corr) or abs(corr) < 1e-3 else (
            1 if corr > 0 else -1)
    return stats


def top_drivers(row: dict[str, Any], features: list[str], importance: dict[str, float], stats: dict[str, Any],
                n: int = TOP_N) -> list[dict[str, Any]]:
    """The ``n`` features pushing this device's risk up the most (see module docstring)."""
    ref = stats["by_product"].get(str(row.get("product_code")))
    if ref is None:
        return []
    scored = []
    for f in features:
        v = row.get(f)
        med = ref["median"].get(f)
        if v is None or med is None or (isinstance(v, float) and math.isnan(v)):
            continue
        z = (float(v) - med) / ref["scale"].get(f, 1.0)
        d = stats["direction"].get(f, 0)
        contrib = max(importance.get(f, 0.0), 0.0) * d * z
        if contrib > 0:
            scored.append((contrib, f, float(v), "high" if z > 0 else "low"))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [{"feature": f, "value": round(v, 4), "direction": direc} for _c, f, v, direc in scored[:n]]


def first_high_weeks(history: Any) -> dict[str, Any]:
    """serial → first week_end scored HIGH (the whole history)."""
    hi = history[history["risk_band"] == "HIGH"]
    return hi.groupby("serial_number")["week_end"].min().to_dict()


def lead_rows(failed: Any, history: Any, s1_lots: set[str]) -> list[tuple[Any, ...]]:
    """ml_lead_time rows: one per failed device (first HIGH week strictly before the failure)."""
    import pandas as pd

    out = []
    hist = history[history["risk_band"] == "HIGH"][["serial_number", "week_end"]]
    first: dict[str, Any] = {}
    fdates = {r.serial_number: r.failure_date for r in failed.itertuples()}
    for r in hist.itertuples():
        fd = fdates.get(r.serial_number)
        if fd is not None and pd.Timestamp(r.week_end) < pd.Timestamp(fd):
            cur = first.get(r.serial_number)
            if cur is None or pd.Timestamp(r.week_end) < pd.Timestamp(cur):
                first[r.serial_number] = r.week_end
    for r in failed.sort_values("serial_number").itertuples():
        fhw = first.get(r.serial_number)
        lead = int((pd.Timestamp(r.failure_date) - pd.Timestamp(fhw)).days) if fhw is not None else None
        out.append((r.serial_number, r.product_code, r.finished_lot_id,
                    pd.Timestamp(fhw).date() if fhw is not None else None, pd.Timestamp(r.failure_date).date(),
                    lead, bool(r.finished_lot_id in s1_lots)))
    return out


# ── runtime ──────────────────────────────────────────────────────────────────────────────────────────────────
def main(argv: list[str]) -> None:
    import adv_common as C
    import mlflow
    import numpy as np
    import pandas as pd
    from mlflow import MlflowClient

    from mdt.features import FEATURE_COLUMNS
    from synthetic import calibration as K
    import train_failure_model as T

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("score_failure_risk")
    spark = C.spark_session()
    contract = C.load_contract(a.root)
    features = list(FEATURE_COLUMNS)
    mlflow.set_registry_uri("databricks-uc")
    client = MlflowClient(registry_uri="databricks-uc")
    mv = client.get_model_version_by_alias(a.model_name, "champion")
    version = str(mv.version)
    tags = dict(mv.tags or {})
    try:
        high, medium = float(tags["risk_high_threshold"]), float(tags["risk_medium_threshold"])
    except KeyError as e:
        raise C.TaskError(f"{a.model_name} v{version} lacks risk band tags ({e}) — retrain") from e
    model = mlflow.sklearn.load_model(f"models:/{a.model_name}@champion")
    log(f"champion {a.model_name} v{version}: HIGH ≥ {high:.4f}, MEDIUM ≥ {medium:.4f}")

    cols = T.KEY_COLUMNS + [c for c in features if c not in T.KEY_COLUMNS]
    pdf = spark.table(a.fq("gold", T.FEATURES_TABLE)).select(*[C.q(c) for c in cols]).toPandas()
    for c in features:
        pdf[c] = pd.to_numeric(pdf[c], errors="coerce").astype("float64")
    pdf["failed_next_30d"] = pd.to_numeric(pdf["failed_next_30d"]).fillna(0).astype(int)
    data = T.at_risk_rows(pdf).sort_values(["serial_number", "week_end"], kind="mergesort").reset_index(drop=True)
    data["risk_score"] = model.predict_proba(data[features])[:, 1]
    data["risk_band"] = [T.risk_band(s, high, medium) for s in data["risk_score"]]
    scored_at = dt.datetime.now(dt.timezone.utc)

    ds_h = C.dataset(contract, "failure_risk_history")
    fq_h = C.ensure_table(spark, a, contract, "failure_risk_history")
    hist = data[["serial_number", "week_end", "risk_score", "risk_band"]].copy()
    hist["model_version"] = version
    n_h = C.overwrite_rows(spark, fq_h, ds_h, [(r.serial_number, pd.Timestamp(r.week_end).date(), float(r.risk_score),
                                                r.risk_band, r.model_version) for r in hist.itertuples()])

    # importance of the champion + reference stats from its training split
    imp_rows = spark.sql(f"SELECT feature, importance FROM {a.fq('gold', 'ml_feature_importance')} "
                         f"WHERE model_version = {C.lit(version)}").collect()
    importance = {r["feature"]: float(r["importance"]) for r in imp_rows}
    if not importance:
        raise C.TaskError(f"ml_feature_importance has no rows for v{version} — run train_failure_model first")
    train, _test = T.time_split(data)
    stats = reference_stats(train, features)

    first_high = first_high_weeks(data)
    latest = data.sort_values(["serial_number", "week_end"]).groupby("serial_number", as_index=False).tail(1)
    failed_serials = set(pdf.loc[pdf["failure_date"].notna(), "serial_number"])
    rows = []
    for r in latest.to_dict(orient="records"):
        fhw = first_high.get(r["serial_number"])
        rows.append((r["serial_number"], r["product_code"], r["finished_lot_id"], r["country_code"],
                     float(r["risk_score"]), r["risk_band"],
                     json.dumps(top_drivers(r, features, importance, stats), separators=(",", ":")),
                     pd.Timestamp(r["week_end"]).date(), a.model_name, version, scored_at,
                     r["serial_number"] in failed_serials, pd.Timestamp(fhw).date() if fhw is not None else None))
    ds_r = C.dataset(contract, "failure_risk")
    fq_r = C.ensure_table(spark, a, contract, "failure_risk")
    n_r = C.overwrite_rows(spark, fq_r, ds_r, rows)

    # lead time for every failed device + S1 affected finished lots from the genealogy closure
    s1_lots = {r["downstream_lot_id"] for r in spark.sql(
        f"SELECT DISTINCT downstream_lot_id FROM {a.fq('gold', 'gold_lot_closure')} "
        f"WHERE upstream_lot_id = {C.lit(K.S1['cell_lot'])} AND downstream_material_type = 'FERT'").collect()}
    failed = (pdf[pdf["failure_date"].notna()].sort_values("week_end")
              .groupby("serial_number", as_index=False).tail(1)[["serial_number", "product_code", "finished_lot_id",
                                                                 "failure_date"]])
    lt = lead_rows(failed, data, s1_lots)
    ds_l = C.dataset(contract, "lead_time")
    fq_l = C.ensure_table(spark, a, contract, "lead_time")
    n_l = C.overwrite_rows(spark, fq_l, ds_l, lt)

    s1 = [r for r in lt if r[6]]
    s1_lead = [r[5] for r in s1 if r[5] is not None]
    pct7 = 100.0 * sum(1 for d in s1_lead if d >= 7) / len(s1) if s1 else 0.0
    med_flagged = float(np.median(s1_lead)) if s1_lead else 0.0
    all_lead = [r[5] for r in lt if r[5] is not None]
    bands = pd.Series([r[5] for r in rows]).value_counts().to_dict()
    log(f"history {n_h:,} rows · latest {n_r:,} devices {bands} · lead_time {n_l} failed devices "
        f"({len(s1)} S1-affected) in {(dt.datetime.now(dt.timezone.utc) - scored_at).total_seconds():.0f} s")
    log(f"S1 failed units HIGH ≥ 7 days before failure: {pct7:.1f} % (target ≥ 60 %); median lead of flagged S1 "
        f"units {med_flagged:.0f} days (target ≥ 14); all failed devices: {len(all_lead)}/{len(lt)} flagged, "
        f"median lead {float(np.median(all_lead)) if all_lead else 0:.0f} days")
    run_id = getattr(mv, "run_id", None)
    if run_id:
        for k, v in {"s1_pct_high_7d_before_failure": pct7, "s1_median_lead_days": med_flagged,
                     "s1_failed_units": float(len(s1)), "failed_devices_flagged": float(len(all_lead))}.items():
            client.log_metric(run_id, k, v, timestamp=int(time.time() * 1000))


if __name__ == "__main__":
    main(sys.argv[1:])
