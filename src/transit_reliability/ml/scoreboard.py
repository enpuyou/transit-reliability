# ruff: noqa: E501  (SQL is kept on readable lines)
"""The baseline scoreboard: every predictor scored on exactly the same rows, the agency's way.

A "predictor" turns one training-table row into a predicted arrival time. The baselines here need no
training: the timetable, "stays as late as it is now" (Dublin's "delay" model), the historical average for
that stop and time of day (past days only), and the agency's own prediction. Models plug into the same
function later by adding their predictions as one more predictor.

Common rows: only rows where every predictor has an answer are scored, so nobody wins by skipping the hard
cases. That means the agency had a bus assigned and fresh (at most KCM_MAX_AGE_S seconds old), the trip was
not canceled, history has at least MIN_HISTORY_N past observations (a day type needs an earlier day of the same
type, so the first weekend is out), and the service date is complete (yesterday or earlier).

For each predictor the error is `actual - predicted` (negative = the bus came early) and the "minutes away"
is the predictor's OWN predicted time minus the moment (as in WMATA's definition). The daily sums let
`scoring.bootstrap_by_day` give intervals that resample whole days.
"""

from transit_reliability.ml.scoring import WMATA_WINDOWS, Windows, bucket_sql, window_sql

KCM_MAX_AGE_S = 120
MIN_HISTORY_N = (
    5  # a historical average of fewer past observations is too thin to count as a predictor
)
# a service date is complete once its after-midnight trips have ended: yesterday and earlier
COMPLETE_DAY = (
    "date_sub(to_date(from_utc_timestamp(current_timestamp(), 'America/Los_Angeles')), 1)"
)
PREDICTORS = {
    "timetable": "sched",
    "persistence": "sched + delay_now_s",
    "history": "sched + hist_delay_mean_s",
    "agency": "kcm_pred",
}


DISTANCE_BANDS = (
    (0, 3),
    (3, 6),
    (6, 10),
    (10, 15),
    (15, 30),
    (30, 60),
)  # minutes until the real arrival


def _common_rows(
    examples_table: str,
    extra_predictors: dict[str, str] | None,
    extra_columns: str,
    slice_expr: str | None = None,
) -> str:
    """`WITH base ..., preds ...`: one row per predictor and example, only the rows every predictor can answer."""

    preds = {**PREDICTORS, **(extra_predictors or {})}
    extra = f", {extra_columns}" if extra_columns else ""
    if slice_expr:
        extra += f", {slice_expr} AS slice_key"
    keep = "slice_key, " if slice_expr else ""
    union = "\nUNION ALL\n".join(
        f"SELECT service_date, {keep}'{name}' AS predictor, t, actual, stops_to_go, {expr} AS pred FROM base"
        for name, expr in preds.items()
    )
    return f"""
    WITH base AS (
      SELECT service_date, CAST(as_of AS DOUBLE) AS t, CAST(actual_ts AS DOUBLE) AS actual, CAST(sched_ts AS DOUBLE) AS sched,
             delay_now_s, hist_delay_mean_s, stops_to_go, CAST(kcm_pred_ts AS DOUBLE) AS kcm_pred{extra}
      FROM {examples_table}
      WHERE hist_delay_mean_s IS NOT NULL AND hist_n >= {MIN_HISTORY_N} AND kcm_has_bus AND NOT kcm_canceled
        AND kcm_pred_ts IS NOT NULL AND kcm_age_s <= {KCM_MAX_AGE_S} AND service_date <= {COMPLETE_DAY}),
    preds AS ({union})"""


def scoreboard_sql(
    examples_table: str,
    extra_predictors: dict[str, str] | None = None,
    extra_columns: str = "",
    windows: Windows = WMATA_WINDOWS,
    bucket_on: str = "predicted",
) -> str:
    """Daily sums per predictor and window, from a training table (or a table plus model predictions).

    A model's predictions arrive as extra columns of the table (`extra_columns`, for example
    `pred_lateness_s`) and its predictor is an expression over them (`sched + pred_lateness_s`).
    `windows` is the scoring rule (WMATA's by default, or Transit's); `bucket_on` says whether a prediction
    is sorted by the minutes away it PREDICTED (WMATA) or by the minutes left until the bus REALLY arrived
    (Transit's benchmark).
    """

    minutes = "(pred - t) / 60.0" if bucket_on == "predicted" else "(actual - t) / 60.0"
    return f"""{_common_rows(examples_table, extra_predictors, extra_columns)},
    scored AS (
      SELECT service_date, predictor, actual - pred AS err_s, actual - t AS to_go_s,
             {bucket_sql(minutes, windows)} AS bucket, {window_sql(minutes, "actual - pred", windows)} AS in_window
      FROM preds)
    SELECT service_date, predictor, bucket, count(*) AS n, sum(in_window) AS n_in_window,
           sum(abs(err_s)) AS sum_abs_err, sum(err_s * err_s) AS sum_sq_err, sum(err_s) AS sum_err,
           sum(abs(err_s) / to_go_s) AS sum_abs_pct_err
    FROM scored WHERE bucket IS NOT NULL AND to_go_s > 0 GROUP BY service_date, predictor, bucket"""


def slice_sql(
    examples_table: str,
    slice_expr: str,
    extra_predictors: dict[str, str] | None = None,
    extra_columns: str = "",
) -> str:
    """Score by a slice of the rows (weekday or weekend, how far into its trip the bus is, route, hour).

    `slice_expr` is a SQL expression over the training table's columns that names each row's slice. The rows
    are the same common rows as the main scoreboard, so a slice is a subset of exactly what was scored. Reports,
    per slice and predictor: the rows, the average miss over all of them (seconds), and the WMATA window score
    over the rows the window rule can sort (predicted 0 to 30 minutes away).
    """

    minutes = "(pred - t) / 60.0"
    return f"""{_common_rows(examples_table, extra_predictors, extra_columns, slice_expr)},
    scored AS (
      SELECT slice_key, predictor, actual - pred AS err_s, actual - t AS to_go_s,
             {bucket_sql(minutes)} AS bucket, {window_sql(minutes, "actual - pred")} AS in_window
      FROM preds WHERE actual - t > 0)
    SELECT slice_key, predictor, count(*) AS n, avg(abs(err_s)) AS mae_s,
           count(bucket) AS n_scorable, avg(CASE WHEN bucket IS NOT NULL THEN in_window END) AS window_share
    FROM scored GROUP BY slice_key, predictor ORDER BY slice_key, predictor"""


def distance_sql(
    examples_table: str,
    extra_predictors: dict[str, str] | None = None,
    extra_columns: str = "",
) -> str:
    """Error by how far ahead the target stop is, on the same common rows (no window rule, so nothing is dropped).

    Bands are minutes until the bus REALLY arrived. Also reports the typical number of stops ahead.
    """

    case = " ".join(
        f"WHEN to_go_s >= {lo * 60} AND to_go_s < {hi * 60} THEN '{lo}-{hi}'"
        for lo, hi in DISTANCE_BANDS
    )
    return f"""{_common_rows(examples_table, extra_predictors, extra_columns)},
    scored AS (
      SELECT predictor, abs(actual - pred) AS abs_err, actual - t AS to_go_s, stops_to_go FROM preds)
    SELECT predictor, CASE {case} END AS band, count(*) AS n, avg(abs_err) AS mae_s,
           percentile_approx(abs_err, 0.9) AS p90_s, avg(stops_to_go) AS avg_stops_ahead
    FROM scored WHERE to_go_s > 0 GROUP BY 1, 2 HAVING band IS NOT NULL ORDER BY 2, 1"""


def build_baseline_scores(spark: object, prefix: str) -> None:
    """Rewrite `<prefix>_ml.baseline_scores_daily` from the training table (small: a few thousand rows)."""

    target = f"workspace.{prefix}_ml.baseline_scores_daily"
    source = f"workspace.{prefix}_ml.arrival_examples"
    spark.sql(f"CREATE OR REPLACE TABLE {target} AS {scoreboard_sql(source)}")  # type: ignore[attr-defined]
    n = spark.table(target).count()  # type: ignore[attr-defined]
    print(f"{target}: {n} rows")
