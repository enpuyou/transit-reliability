# ruff: noqa: E501  (long explanatory lines and printed tables)
"""Arrival-time model: gradient-boosted trees (XGBoost) on the training table.

WHAT IS PREDICTED (the dependent variable): `lateness_s`, how many seconds late (+) or early (-) the bus is
when it reaches the target stop. The predicted arrival is `sched_ts + predicted lateness`, the same shape as
the "stays as late as it is now" baseline (`sched + delay_now_s`), so the model is scored by the same rules.

WHAT IT SEES (the independent variables, "features"): see FEATURE_GROUPS. The headline model, "Model A"
(decision 0029), never sees any `kcm_*` column (the agency's own prediction). "Model B" adds that group.

SPLIT. Chronological only: earliest days train, the next days tune (stop adding trees when the error on
them stops falling), the newest days are the test, touched once. Scoring goes through
`ml/scoreboard.scoreboard_sql` so the model and every baseline are scored on exactly the same rows.
"""

import datetime as dt
from typing import Any

from transit_reliability.ml.scoreboard import COMPLETE_DAY, scoreboard_sql
from transit_reliability.ml.scoring import bootstrap_by_day, paired_gain_by_day

TARGET = "lateness_s"
FEATURE_GROUPS: dict[str, tuple[str, ...]] = {
    "time and schedule": ("sched_to_go_s", "hour_pt", "dow", "day_type", "band", "timepoint"),
    "where the bus is now": (
        "delay_now_s",
        "delay_prev_s",
        "delay_step_s",
        "stops_to_go",
        "state_age_s",
        "state_visible_lag_s",
        "sched_gap_s",
    ),
    "route": ("route_id",),
    "history (past days only)": ("hist_delay_mean_s", "hist_n"),
    "weather": ("weather_prev_hour",),
}
AGENCY_GROUP = ("kcm_delay_s", "kcm_age_s", "kcm_has_bus", "kcm_canceled")
CATEGORICAL = ("route_id", "day_type", "band", "weather_prev_hour")
# columns that hold the answer or audit the table; a model must never see them
NEVER_FEATURES = frozenset(
    {
        "lateness_s",
        "actual_ts",
        "eta_s",
        "width_s",
        "state_visible_at",
        "kcm_first_seen",
        "hist_last_day",
        "kcm_pred_ts",
    }
)
KEYS = ("service_date", "trip_id", "stop_sequence")
VALID_DAYS = 2
TEST_DAYS = 4
MODEL_NAME = {False: "xgb_a", True: "xgb_b"}


def feature_columns(with_agency: bool) -> list[str]:
    cols = [c for group in FEATURE_GROUPS.values() for c in group]
    return cols + list(AGENCY_GROUP) if with_agency else cols


def split_days(
    days: list[dt.date], valid_days: int = VALID_DAYS, test_days: int = TEST_DAYS
) -> tuple[list[dt.date], list[dt.date], list[dt.date]]:
    """Oldest days train, then the tuning days, then the newest days as the test."""

    days = sorted(days)
    if len(days) <= valid_days + test_days:
        raise ValueError(f"{len(days)} days is too few for {valid_days}+{test_days} held out")
    n_train = len(days) - valid_days - test_days
    return days[:n_train], days[n_train : n_train + valid_days], days[n_train + valid_days :]


def to_matrix(
    frame: Any, with_agency: bool, categories: dict[str, list[str]] | None = None
) -> tuple[Any, dict[str, list[str]]]:
    """Features as a numeric table; text columns become categories fixed by the training days."""

    import pandas as pd

    x = frame[feature_columns(with_agency)].copy()
    cats = categories or {
        c: sorted(x[c].dropna().astype(str).unique()) for c in CATEGORICAL if c in x
    }
    for c in x.columns:
        if c in CATEGORICAL:
            text = x[c].astype("string")
            x[c] = pd.Categorical(text.astype(object).where(text.notna(), None), categories=cats[c])
        else:
            x[c] = pd.to_numeric(x[c], errors="coerce").astype("float32")
    return x, cats


def _load(spark: Any, table: str, days: list[dt.date], limit: int | None, seed: int) -> Any:
    from pyspark.sql import functions as F

    cols = [TARGET, *KEYS, "sched_ts", *feature_columns(True)]
    df = spark.table(table).where(F.col("service_date").isin([d.isoformat() for d in days]))
    df = df.select(*dict.fromkeys(cols), F.col("as_of").cast("double").alias("as_of_s"))
    if limit is not None:
        total = df.count()
        if total > limit:
            df = df.sample(fraction=limit / total, seed=seed)
    return df.toPandas()


def run(spark: Any, prefix: str, with_agency: bool = False, train_rows: int = 2_000_000) -> None:
    import xgboost as xgb

    name = MODEL_NAME[with_agency]
    examples = f"workspace.{prefix}_ml.arrival_examples"
    complete = [
        r["service_date"]
        for r in spark.sql(
            f"SELECT DISTINCT service_date FROM {examples} WHERE service_date <= {COMPLETE_DAY}"
        ).collect()
    ]
    # the first day is a partial day and has no history, so it is not used
    train_d, valid_d, test_d = split_days(sorted(complete)[1:])
    print(f"{name}: train {train_d[0]}..{train_d[-1]}, tune {valid_d}, test {test_d}")

    train = _load(spark, examples, train_d, train_rows, 0)
    valid = _load(spark, examples, valid_d, 500_000, 1)
    test = _load(spark, examples, test_d, None, 2)
    print(f"rows: train {len(train)}, tune {len(valid)}, test {len(test)}")

    x_train, cats = to_matrix(train, with_agency)
    x_valid, _ = to_matrix(valid, with_agency, cats)
    x_test, _ = to_matrix(test, with_agency, cats)
    model = xgb.XGBRegressor(
        objective="reg:absoluteerror",  # median-style: a few very late buses do not dominate
        n_estimators=1500,
        learning_rate=0.05,
        max_depth=8,
        min_child_weight=50,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        enable_categorical=True,
        early_stopping_rounds=30,
        n_jobs=-1,
        random_state=0,
    )
    model.fit(x_train, train[TARGET], eval_set=[(x_valid, valid[TARGET])], verbose=50)
    print(f"stopped at {model.best_iteration + 1} trees")

    test["pred_lateness_s"] = model.predict(x_test)
    test["model_name"] = name
    out = test[[*KEYS, "as_of_s", "model_name", "pred_lateness_s"]]
    preds = f"workspace.{prefix}_ml.model_predictions"
    if spark.catalog.tableExists(preds):
        spark.sql(f"DELETE FROM {preds} WHERE model_name = '{name}'")
    spark.createDataFrame(out).write.format("delta").mode("append").option(
        "mergeSchema", "true"
    ).saveAsTable(preds)

    spark.sql(
        f"""CREATE OR REPLACE TEMP VIEW scored_examples AS
        SELECT e.*, p.pred_lateness_s FROM {examples} e JOIN {preds} p
          ON e.service_date = p.service_date AND e.trip_id = p.trip_id
         AND e.stop_sequence = p.stop_sequence AND CAST(e.as_of AS DOUBLE) = p.as_of_s
        WHERE p.model_name = '{name}'"""
    )
    sql = scoreboard_sql("scored_examples", {name: "sched + pred_lateness_s"}, "pred_lateness_s")
    daily = spark.sql(sql).toPandas()
    report = _summarize(daily, name)

    importance = sorted(
        zip(feature_columns(with_agency), model.feature_importances_, strict=True),
        key=lambda p: -p[1],
    )
    print("feature importance (share of the model's gain):")
    for col, imp in importance[:12]:
        print(f"  {col:24s} {imp:.3f}")
    _log_mlflow(model, x_test, report, name, train_d, valid_d, test_d, importance)
    print("RESULT_JSON " + str(report))


def _summarize(daily: Any, name: str) -> dict[str, Any]:
    """Window share, mean error and a day-resampled interval per predictor, from the daily sums."""

    import pandas as pd

    for c in ("n", "n_in_window", "sum_abs_err"):
        daily[c] = pd.to_numeric(daily[c], errors="coerce").astype("float64")
    report: dict[str, Any] = {}
    per_day: dict[str, dict[str, tuple[float, float]]] = {}
    for predictor, g in daily.groupby("predictor"):
        totals = g.groupby("service_date")[["n_in_window", "n"]].sum()
        per_day[predictor] = {
            str(d): (float(a), float(b))
            for d, a, b in zip(totals.index, totals["n_in_window"], totals["n"], strict=True)
        }
        share, lo, hi = bootstrap_by_day(per_day[predictor])
        n = float(g["n"].sum())
        report[predictor] = {
            "n": int(n),
            "in_window": round(100 * share, 1),
            "ci": (round(100 * lo, 1), round(100 * hi, 1)),
            "mae_s": round(float(g["sum_abs_err"].sum()) / n, 1),
        }
    print(
        f"{'predictor':12s} {'rows':>9s} {'in window %':>12s} {'95% interval':>16s} {'MAE s':>7s}"
    )
    for p, r in sorted(report.items(), key=lambda kv: -kv[1]["in_window"]):
        print(f"{p:12s} {r['n']:9d} {r['in_window']:12.1f} {str(r['ci']):>16s} {r['mae_s']:7.1f}")
    for other in ("persistence", "agency", "timetable"):
        gain, glo, ghi = paired_gain_by_day(per_day[name], per_day[other])
        report[f"{name}_minus_{other}"] = (
            round(100 * gain, 2),
            round(100 * glo, 2),
            round(100 * ghi, 2),
        )
        print(
            f"{name} minus {other}: {100 * gain:+.2f} points (interval {100 * glo:+.2f} to {100 * ghi:+.2f})"
        )
    return report


def _log_mlflow(
    model: Any,
    x_test: Any,
    report: dict[str, Any],
    name: str,
    train_d: list[dt.date],
    valid_d: list[dt.date],
    test_d: list[dt.date],
    importance: list[tuple[str, float]],
) -> None:
    try:
        import mlflow

        mlflow.set_tracking_uri("databricks")
        mlflow.set_experiment("/Users/youenpu@gmail.com/transit_arrival_time")
        with mlflow.start_run(run_name=name):
            mlflow.log_params(
                {
                    "train_days": f"{train_d[0]}..{train_d[-1]}",
                    "tune_days": ",".join(map(str, valid_d)),
                    "test_days": ",".join(map(str, test_d)),
                    "trees": model.best_iteration + 1,
                    "features": len(importance),
                }
            )
            mlflow.log_metrics(
                {
                    f"{p}_in_window_pct": r["in_window"]
                    for p, r in report.items()
                    if isinstance(r, dict)
                }
            )
            mlflow.log_dict({c: float(v) for c, v in importance}, "feature_importance.json")
    except Exception as e:  # noqa: BLE001 - the scores are already printed and saved
        print(f"MLflow logging skipped: {type(e).__name__}: {e}")
