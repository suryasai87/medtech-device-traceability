"""Job task ``train_failure_model`` — device failure model → MLflow 3 + Unity Catalog (CONTRACT §3, §7).

Data: ``<prefix>gold.gold_device_features_weekly`` (one row per monitored device and week; features =
``mdt.features.FEATURE_COLUMNS``, label ``failed_next_30d``). Rows at or after a device's own failure are dropped
(a failed device is no longer at risk). Time split (no shuffling across time): train ``week_end < 2026-10-01`` ≤ test.

Model: sklearn ``HistGradientBoostingClassifier`` (native missing-value handling; fixed seed). Risk bands are fixed
at training time and stored with the model version (tags ``risk_high_threshold`` / ``risk_medium_threshold``).
They are chosen on OUT-OF-FOLD predictions of the training split (:data:`CV_FOLDS`-fold ``GroupKFold`` by device —
in-sample scores of a boosted model are over-confident): HIGH = score ≥ the threshold that captures
:data:`HIGH_RECALL_TARGET` of the training positives (raised while its precision is below
:data:`HIGH_MIN_PRECISION`), MEDIUM = score ≥ :data:`MEDIUM_FRACTION` × HIGH. The final model is then fit on the
whole training split.

MLflow: experiment ``--experiment-path`` (the bundle's experiment), params / metrics / signature, registered as
``<catalog>.<prefix>gold.device_failure_model`` (``mlflow.set_registry_uri("databricks-uc")``), alias ``champion``.
Tables (MERGE by key, history of versions kept): ``ml_model_metrics`` (train + test: roc_auc, pr_auc, brier,
log_loss, prevalence, precision / recall at HIGH, …) and ``ml_feature_importance`` (permutation importance on the
test split = mean ROC-AUC decrease).
"""
from __future__ import annotations

import datetime as dt
import sys
import time
from pathlib import Path
from typing import Any

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

SPLIT_DATE = dt.date(2026, 10, 1)
FEATURES_TABLE = "gold_device_features_weekly"
KEY_COLUMNS = ["serial_number", "week_end", "product_code", "finished_lot_id", "country_code", "failed_next_30d",
               "failure_date"]
HIGH_RECALL_TARGET = 0.70
HIGH_MIN_PRECISION = 0.20
MEDIUM_FRACTION = 0.35
PARAMS = dict(learning_rate=0.06, max_iter=400, max_leaf_nodes=31, min_samples_leaf=40, l2_regularization=1.0,
              early_stopping=True, validation_fraction=0.15, n_iter_no_change=30)
PERMUTATION_REPEATS = 5
CV_FOLDS = 5


# ── pure helpers (unit-tested) ───────────────────────────────────────────────────────────────────────────────
def at_risk_rows(df: Any) -> Any:
    """Drop rows at / after the device's failure (the device is no longer at risk)."""
    import pandas as pd

    fd = pd.to_datetime(df["failure_date"])
    we = pd.to_datetime(df["week_end"])
    return df[fd.isna() | (we < fd)].copy()


def time_split(df: Any, split: dt.date = SPLIT_DATE) -> tuple[Any, Any]:
    import pandas as pd

    we = pd.to_datetime(df["week_end"]).dt.date
    return df[we < split].copy(), df[we >= split].copy()


def band_thresholds(y: Any, p: Any, recall_target: float = HIGH_RECALL_TARGET,
                    min_precision: float = HIGH_MIN_PRECISION, medium_fraction: float = MEDIUM_FRACTION) -> tuple[float, float]:
    """(high, medium) score thresholds: the largest threshold whose recall ≥ ``recall_target`` — raised while its
    precision is below ``min_precision`` — and medium = ``medium_fraction`` × high."""
    import numpy as np

    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=float)
    pos = int(y.sum())
    if pos == 0:
        raise ValueError("no positive labels in the training split")
    order = np.argsort(-p, kind="mergesort")
    ys, ps = y[order], p[order]
    tp = np.cumsum(ys)
    recall = tp / pos
    precision = tp / np.arange(1, len(ys) + 1)
    k = int(np.argmax(recall >= recall_target))
    while k > 0 and precision[k] < min_precision:
        k -= 1
    high = float(ps[k])
    return high, float(high * medium_fraction)


def risk_band(score: float, high: float, medium: float) -> str:
    return "HIGH" if score >= high else ("MEDIUM" if score >= medium else "LOW")


def out_of_fold(train: Any, features: list[str], seed: int, folds: int = CV_FOLDS) -> Any:
    """Out-of-fold scores of the training split (GroupKFold by device, so a device never scores itself)."""
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.model_selection import GroupKFold

    oof = np.zeros(len(train))
    for fit_idx, score_idx in GroupKFold(n_splits=folds).split(train, groups=train["serial_number"]):
        m = HistGradientBoostingClassifier(random_state=seed, **PARAMS)
        m.fit(train.iloc[fit_idx][features], train.iloc[fit_idx]["failed_next_30d"])
        oof[score_idx] = m.predict_proba(train.iloc[score_idx][features])[:, 1]
    return oof


def classification_metrics(y: Any, p: Any, high: float) -> dict[str, float]:
    import numpy as np
    from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score

    y = np.asarray(y).astype(int)
    p = np.clip(np.asarray(p, dtype=float), 1e-7, 1 - 1e-7)
    flagged = p >= high
    tp = int((flagged & (y == 1)).sum())
    out = {"rows": float(len(y)), "positives": float(y.sum()), "prevalence": float(y.mean()) if len(y) else 0.0,
           "brier": float(brier_score_loss(y, p)), "log_loss": float(log_loss(y, p, labels=[0, 1])),
           "high_rate": float(flagged.mean()) if len(y) else 0.0,
           "precision_at_high": float(tp / flagged.sum()) if flagged.sum() else 0.0,
           "recall_at_high": float(tp / y.sum()) if y.sum() else 0.0}
    if 0 < y.sum() < len(y):
        out["roc_auc"] = float(roc_auc_score(y, p))
        out["pr_auc"] = float(average_precision_score(y, p))
    return out


# ── runtime ──────────────────────────────────────────────────────────────────────────────────────────────────
def resolve_experiment(path: str) -> str:
    """Experiment id of the bundle's experiment (``/Workspace/Users/...`` or ``/Users/...`` form)."""
    import mlflow

    if not path:
        raise RuntimeError("--experiment-path is required (the bundle's MLflow experiment)")
    for name in (path, path[len("/Workspace"):] if path.startswith("/Workspace/") else None):
        if name:
            exp = mlflow.get_experiment_by_name(name)
            if exp is not None:
                return exp.experiment_id
    return mlflow.create_experiment(path)


def main(argv: list[str]) -> None:
    import adv_common as C
    import mlflow
    import numpy as np
    import pandas as pd
    from mlflow import MlflowClient
    from mlflow.models import infer_signature
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.inspection import permutation_importance

    from mdt.features import FEATURE_COLUMNS
    from synthetic import calibration as K

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("train_failure_model")
    spark = C.spark_session()
    contract = C.load_contract(a.root)
    features = list(FEATURE_COLUMNS)
    fq = a.fq("gold", FEATURES_TABLE)
    cols = KEY_COLUMNS + [c for c in features if c not in KEY_COLUMNS]
    pdf = spark.table(fq).select(*[C.q(c) for c in cols]).toPandas()
    for c in features:
        pdf[c] = pd.to_numeric(pdf[c], errors="coerce").astype("float64")
    pdf["failed_next_30d"] = pd.to_numeric(pdf["failed_next_30d"]).fillna(0).astype(int)
    data = at_risk_rows(pdf).sort_values(["week_end", "serial_number"], kind="mergesort")
    train, test = time_split(data)
    log(f"{len(pdf):,} feature rows → {len(data):,} at-risk rows; train {len(train):,} "
        f"({int(train.failed_next_30d.sum())} positives) · test {len(test):,} ({int(test.failed_next_30d.sum())})")
    if train.failed_next_30d.sum() == 0 or test.failed_next_30d.sum() == 0:
        raise C.TaskError("a split has no positive labels — check gold_device_features_weekly")

    t0 = time.time()
    train = train.reset_index(drop=True)
    oof = out_of_fold(train, features, K.SEED)
    high, medium = band_thresholds(train["failed_next_30d"], oof)
    model = HistGradientBoostingClassifier(random_state=K.SEED, **PARAMS)
    model.fit(train[features], train["failed_next_30d"])
    p_train = model.predict_proba(train[features])[:, 1]
    p_test = model.predict_proba(test[features])[:, 1]
    m_train = classification_metrics(train["failed_next_30d"], p_train, high)
    m_test = classification_metrics(test["failed_next_30d"], p_test, high)
    m_cv = classification_metrics(train["failed_next_30d"], oof, high)
    m_train.update({f"cv_{k}": v for k, v in m_cv.items() if k in ("roc_auc", "pr_auc", "precision_at_high",
                                                                     "recall_at_high")})
    horizon_end = pd.Timestamp(K.AS_OF_DATE) - pd.Timedelta(days=K.LABEL_HORIZON_DAYS)
    complete = pd.to_datetime(test["week_end"]) <= horizon_end
    if complete.any() and 0 < test.loc[complete, "failed_next_30d"].sum() < complete.sum():
        from sklearn.metrics import roc_auc_score

        m_test["roc_auc_complete_horizon"] = float(roc_auc_score(test.loc[complete, "failed_next_30d"],
                                                                 p_test[complete.to_numpy()]))
    m_train.update(threshold_high=high, threshold_medium=medium, iterations=float(model.n_iter_))
    log(f"{CV_FOLDS}-fold OOF + fit in {time.time() - t0:.1f} s ({model.n_iter_} iterations); test ROC-AUC "
        f"{m_test.get('roc_auc', 0):.4f} PR-AUC {m_test.get('pr_auc', 0):.4f}; HIGH ≥ {high:.4f} (OOF recall "
        f"{m_cv['recall_at_high']:.2f}, precision {m_cv['precision_at_high']:.2f}; test recall "
        f"{m_test['recall_at_high']:.2f}, precision {m_test['precision_at_high']:.2f}); MEDIUM ≥ {medium:.4f}")

    imp = permutation_importance(model, test[features], test["failed_next_30d"], scoring="roc_auc",
                                 n_repeats=PERMUTATION_REPEATS, random_state=K.SEED, n_jobs=1)
    importance = sorted(zip(features, imp.importances_mean), key=lambda kv: -kv[1])

    mlflow.set_registry_uri("databricks-uc")
    exp_id = resolve_experiment(a.experiment_path)
    trained_at = dt.datetime.now(dt.timezone.utc)
    with mlflow.start_run(experiment_id=exp_id, run_name=f"device-failure-{trained_at:%Y%m%d-%H%M%S}") as run:
        mlflow.log_params({**{k: str(v) for k, v in PARAMS.items()}, "model": "HistGradientBoostingClassifier",
                           "seed": K.SEED, "split_date": SPLIT_DATE.isoformat(), "features": len(features),
                           "label": "failed_next_30d", "label_horizon_days": K.LABEL_HORIZON_DAYS,
                           "band_threshold_source": f"{CV_FOLDS}-fold GroupKFold out-of-fold (train split)",
                           "risk_high_threshold": f"{high:.6f}", "risk_medium_threshold": f"{medium:.6f}"})
        mlflow.log_metrics({f"train_{k}": v for k, v in m_train.items()} | {f"test_{k}": v for k, v in m_test.items()})
        mlflow.log_dict({"features": features, "importance": [{"feature": f, "importance": float(v)}
                                                             for f, v in importance]}, "feature_importance.json")
        mlflow.set_tags({"mdt_source_table": f"{a.catalog}.{a.schema('gold')}.{FEATURES_TABLE}",
                         "mdt_data": "synthetic"})
        example = test[features].head(5)
        signature = infer_signature(example, model.predict_proba(example))
        info = mlflow.sklearn.log_model(model, name="model", registered_model_name=a.model_name,
                                        signature=signature, input_example=example,
                                        pyfunc_predict_fn="predict_proba")
    version = str(info.registered_model_version)
    client = MlflowClient(registry_uri="databricks-uc")
    client.update_registered_model(a.model_name, description=(
        "Synthetic device failure model (HistGradientBoostingClassifier): probability that a monitored connected "
        "device fails within 30 days, from weekly telemetry, alarm, manufacturing and supplier-quality features. "
        "Risk bands HIGH / MEDIUM / LOW from the version tags. Synthetic data; a signal for proactive service, "
        "not a diagnosis."))
    for k, v in {"risk_high_threshold": f"{high:.6f}", "risk_medium_threshold": f"{medium:.6f}",
                 "split_date": SPLIT_DATE.isoformat(), "test_roc_auc": f"{m_test.get('roc_auc', 0):.6f}",
                 "features": ",".join(features)}.items():
        client.set_model_version_tag(a.model_name, version, k, v)
    client.set_registered_model_alias(a.model_name, "champion", version)
    log(f"MLflow run {run.info.run_id}; registered {a.model_name} v{version} @champion")

    ds_m, ds_i = C.dataset(contract, "model_metrics"), C.dataset(contract, "feature_importance")
    fq_m, fq_i = C.ensure_table(spark, a, contract, "model_metrics"), C.ensure_table(spark, a, contract,
                                                                                         "feature_importance")
    metric_rows = [(version, split, k, float(v), trained_at) for split, m in (("train", m_train), ("test", m_test))
                   for k, v in sorted(m.items()) if v is not None and np.isfinite(v)]
    imp_rows = [(version, f, float(v), i) for i, (f, v) in enumerate(importance, start=1)]
    for fq_t, ds, rows, keys in ((fq_m, ds_m, metric_rows, ("model_version", "split", "metric")),
                                 (fq_i, ds_i, imp_rows, ("model_version", "feature"))):
        schema = ", ".join(f"{C.q(c['name'])} {C.spark_type(c['type'])}" for c in ds["columns"])
        spark.createDataFrame(metric_rows if ds is ds_m else imp_rows, schema=schema).createOrReplaceTempView(
            "mdt_ml_rows")
        on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
        spark.sql(f"MERGE INTO {fq_t} AS t USING mdt_ml_rows AS s ON {on} "
                  f"WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
        log(f"{fq_t}: {len(rows)} rows for v{version}")
    print(C.table_report([(s, k, f"{v:.4f}") for (_ver, s, k, v, _t) in metric_rows if k in
                          ("roc_auc", "pr_auc", "cv_roc_auc", "roc_auc_complete_horizon", "brier",
                           "precision_at_high", "recall_at_high", "prevalence", "rows", "positives",
                           "threshold_high")], ("split", "metric", "value")),
          flush=True)
    print(C.table_report([(i, f, f"{v:.5f}") for i, (f, v) in enumerate(importance[:10], start=1)],
                         ("rank", "feature", "importance")), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
