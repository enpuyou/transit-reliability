import pytest

from transit_reliability.ml.scoring import (
    BUCKETS,
    WMATA_WINDOWS,
    bootstrap_by_day,
    bucket_index,
    bucket_sql,
    interval_coverage,
    mae,
    mape,
    paired_gain_by_day,
    quantile,
    rmse,
    window_sql,
    within_window,
)


def test_window_edges_follow_the_wmata_table() -> None:
    # 0-3 min away: 1 minute early to 1 minute late
    assert within_window(2.0, -60) is True and within_window(2.0, 60) is True
    assert within_window(2.0, -61) is False and within_window(2.0, 61) is False
    # 3-6: 1.5 early, 2 late; 6-12: 2.5 early, 3.5 late; 12-30: 4 early, 6 late
    assert within_window(4.0, -90) is True and within_window(4.0, 121) is False
    assert within_window(8.0, -150) is True and within_window(8.0, 211) is False
    assert within_window(20.0, -240) is True and within_window(20.0, 361) is False


def test_early_is_never_judged_more_leniently_than_late_and_is_stricter_beyond_3_minutes() -> None:
    # the 0-3 minute window is symmetric (1 minute either way); every later window favours late
    # arrivals
    for i, (_, _, early, late) in enumerate(WMATA_WINDOWS):
        assert -early <= late
        if i > 0:
            assert -early < late


def test_boundaries_between_windows_and_unscorable_predictions() -> None:
    assert bucket_index(3.0) == 1 and bucket_index(2.999) == 0 and bucket_index(12.0) == 3
    assert bucket_index(30.0) is None and bucket_index(-0.1) is None
    assert within_window(45.0, 0) is None  # more than 30 minutes ahead is not scored


def test_sql_expressions_agree_with_the_python_rule() -> None:
    sql = window_sql("m", "e")
    for lo, hi, early, late in WMATA_WINDOWS:
        assert f"m >= {lo} AND m < {hi}" in sql and f"e BETWEEN {early} AND {late}" in sql
    assert all(name in bucket_sql("m") for name in BUCKETS)


def test_error_measures() -> None:
    errs = [-60.0, 0.0, 120.0]
    assert mae(errs) == pytest.approx(60.0)
    assert rmse(errs) == pytest.approx(((3600 + 0 + 14400) / 3) ** 0.5)
    assert mape([60.0, -30.0], [600.0, 300.0]) == pytest.approx(10.0)
    assert quantile([1, 2, 3, 4, 5], 0.5) == 3 and quantile([1, 2, 3, 4, 5], 0.9) == 4
    assert interval_coverage([0, 0, 0], [10, 10, 10], [5, 11, -1]) == pytest.approx(1 / 3)


def test_day_bootstrap_interval_contains_the_estimate_and_is_wider_with_fewer_days() -> None:
    many = {f"d{i}": (60.0 + (i % 3), 100.0) for i in range(12)}
    few = {k: many[k] for k in list(many)[:3]}
    est, lo, hi = bootstrap_by_day(many)
    assert lo <= est <= hi
    est2, lo2, hi2 = bootstrap_by_day(few)
    assert (hi2 - lo2) >= (hi - lo)


def test_paired_gain_says_when_a_difference_is_clear() -> None:
    a = {f"d{i}": (70.0, 100.0) for i in range(8)}
    b = {f"d{i}": (50.0, 100.0) for i in range(8)}
    diff, lo, hi = paired_gain_by_day(a, b)
    assert diff == pytest.approx(0.2) and lo > 0  # clearly better
    same = paired_gain_by_day(a, dict(a))
    assert same[0] == 0 and same[1] <= 0 <= same[2]  # no clear difference


def test_scoreboard_sql_scores_every_predictor_on_the_same_rows() -> None:
    from transit_reliability.ml.scoreboard import PREDICTORS, scoreboard_sql

    sql = scoreboard_sql("workspace.transit_ml.arrival_examples")
    assert "FROM workspace.transit_ml.arrival_examples" in sql and "UNION ALL" in sql
    for name in PREDICTORS:
        assert f"'{name}' AS predictor" in sql
    # one shared filter: the agency prediction must exist, be fresh and not canceled
    assert sql.count("WHERE hist_delay_mean_s IS NOT NULL AND hist_n >= 5 AND kcm_has_bus") == 1
    assert "service_date <= date_sub(" in sql  # incomplete days are not scored
    plus = scoreboard_sql("t", {"model": "model_pred"})
    assert "'model' AS predictor" in plus


def test_agency_prediction_age_can_never_reveal_the_future() -> None:
    import datetime as dt

    from transit_reliability.audit.catalog import ml_examples
    from transit_reliability.ml.arrival_examples import arrival_examples_sql

    assert "greatest(0, t.as_of - k.last_seen) AS kcm_age_s" in arrival_examples_sql(
        "transit", dt.date(2026, 10, 20)
    )
    names = {c.name for c in ml_examples("transit", "2026-10-20")}
    assert "ml_examples_leak_agency_age_from_future" in names


def test_model_never_sees_the_agency_prediction_or_the_answer() -> None:
    from transit_reliability.ml.train import NEVER_FEATURES, feature_columns

    cols = feature_columns()
    assert not [c for c in cols if c.startswith("kcm_")]
    assert not set(cols) & NEVER_FEATURES
    assert (
        "hist_trip_delay_mean_s" in cols and "hist_trip_n" in cols
    )  # the exact trip, with its count


def test_split_is_chronological_and_keeps_the_newest_days_for_test() -> None:
    import datetime as dt

    import pytest

    from transit_reliability.ml.train import split_days

    days = [dt.date(2026, 10, 14) + dt.timedelta(days=i) for i in range(12)]
    train, valid, test = split_days(list(reversed(days)))
    assert max(train) < min(valid) and max(valid) < min(test)
    assert test == days[-4:] and valid == days[-6:-4] and len(train) == 6
    with pytest.raises(ValueError):
        split_days(days[:6])


def test_scoreboard_can_carry_model_columns_without_changing_baselines() -> None:
    from transit_reliability.ml.scoreboard import scoreboard_sql

    assert "kcm_pred, pred_lateness_s\n" in scoreboard_sql(
        "t", {"m": "sched + pred_lateness_s"}, "pred_lateness_s"
    )
    assert scoreboard_sql("t") == scoreboard_sql("t", None, "")


def test_transit_benchmark_windows_follow_the_published_table() -> None:
    from transit_reliability.ml.scoring import TRANSIT_WINDOWS, bucket_names

    assert bucket_names(TRANSIT_WINDOWS) == ("0-3", "3-6", "6-10", "10-15")
    # 0-3 min: 30 s early to 1.5 min late; 10-15 min: 1.5 min early to 4.5 min late
    assert within_window(2.0, -30, TRANSIT_WINDOWS) is True
    assert within_window(2.0, -31, TRANSIT_WINDOWS) is False
    assert within_window(2.0, 90, TRANSIT_WINDOWS) is True
    assert within_window(12.0, 270, TRANSIT_WINDOWS) is True
    assert within_window(12.0, 271, TRANSIT_WINDOWS) is False
    assert within_window(20.0, 0, TRANSIT_WINDOWS) is None  # nothing past 15 minutes
    # stricter than WMATA at the same distance
    assert within_window(4.0, -80) is True and within_window(4.0, -80, TRANSIT_WINDOWS) is False


def test_scoreboard_can_sort_by_real_minutes_and_distance_table_keeps_all_rows() -> None:
    from transit_reliability.ml.scoreboard import distance_sql, scoreboard_sql
    from transit_reliability.ml.scoring import TRANSIT_WINDOWS

    actual = scoreboard_sql("t", None, "", TRANSIT_WINDOWS, "actual")
    assert "(actual - t) / 60.0" in actual and "'6-10'" in actual
    assert "(pred - t) / 60.0" in scoreboard_sql("t")
    dist = distance_sql("t")
    assert "window" not in dist.lower() and "'30-60'" in dist
    assert dist.count("WHERE hist_delay_mean_s IS NOT NULL AND hist_n >= 5 AND kcm_has_bus") == 1


def test_slice_scoring_uses_the_same_common_rows_and_carries_the_slice_through() -> None:
    from transit_reliability.ml.scoreboard import scoreboard_sql, slice_sql

    sql = slice_sql("t", "route_id", {"m": "sched + p"}, "p")
    assert (
        "route_id AS slice_key" in sql and "SELECT service_date, slice_key, 'm' AS predictor" in sql
    )
    # one base filter, the same one the main scoreboard applies
    main = scoreboard_sql("t", {"m": "sched + p"}, "p")
    filt = "WHERE hist_delay_mean_s IS NOT NULL AND hist_n >= 5 AND kcm_has_bus"
    assert sql.count(filt) == 1 and main.count(filt) == 1
    assert "slice_key" not in main  # the main scoreboard is unchanged


def test_model_kind_must_be_one_we_know() -> None:
    from transit_reliability.ml.models import MODEL_KINDS, fit_predict

    assert MODEL_KINDS == ("xgboost", "lightgbm", "mlp")
    with pytest.raises(ValueError, match="unknown model kind"):
        fit_predict("forest", None, None, None, None, None, 0)


def test_training_entry_point_passes_every_option_through(monkeypatch: pytest.MonkeyPatch) -> None:
    from transit_reliability.entrypoints import jobs
    from transit_reliability.ml import train

    seen: dict[str, object] = {}

    def fake_run(
        spark: object,
        prefix: str,
        name: str,
        rows: int,
        exclude: tuple[str, ...],
        seed: int,
        last_day: str | None,
        kind: str,
    ) -> None:
        seen.update(
            prefix=prefix, name=name, exclude=exclude, seed=seed, last_day=last_day, kind=kind
        )

    monkeypatch.setattr(train, "run", fake_run)
    monkeypatch.setattr(jobs, "_spark_session", lambda: None)
    monkeypatch.setattr(
        "sys.argv",
        ["x", "--schema-prefix", "p", "--name", "n", "--exclude", "route", "--seed", "3",
         "--last-day", "2026-10-30", "--model", "mlp"],
    )  # fmt: skip
    jobs.train_ml_arrival_model()
    assert seen == {
        "prefix": "p", "name": "n", "exclude": ("route",), "seed": 3,
        "last_day": "2026-10-30", "kind": "mlp",
    }  # fmt: skip


def test_feature_groups_can_be_left_out_for_ablations() -> None:
    from transit_reliability.ml.train import FEATURE_GROUPS, feature_columns

    full = feature_columns()
    without = feature_columns(("previous bus at the target stop",))
    assert set(full) - set(without) == set(FEATURE_GROUPS["previous bus at the target stop"])
    with pytest.raises(ValueError):
        feature_columns(("no such group",))


def test_previous_bus_comes_only_from_reports_published_before_the_moment() -> None:
    import datetime as dt

    from transit_reliability.audit.catalog import ml_examples
    from transit_reliability.ml.arrival_examples import arrival_examples_sql

    sql = arrival_examples_sql("transit", dt.date(2026, 10, 20))
    assert (
        "p.visible_at <= t.as_of AND p.actual <= t.as_of" in sql and "p.trip_id <> t.trip_id" in sql
    )
    conditions = " ".join(str(c.sql) for c in ml_examples("transit", "2026-10-20"))
    assert "prev_bus_visible_at > as_of" in conditions and "prev_bus_age_s < 0" in conditions
