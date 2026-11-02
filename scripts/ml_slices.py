# ruff: noqa: E501
"""Score a trained model, the agency and "stays as late as now" by slices of the test rows.

Usage: uv run python scripts/ml_slices.py <model_name>     (needs the Databricks CLI, profile enpu)

Slices: day type, how far into its trip the bus is, hour of day, route. Uses the same common rows and rules as
the main scoreboard (`ml/scoreboard.slice_sql`). Route ids are GTFS ids; look the names up in silver.gtfs_routes.
"""

import json
import subprocess
import sys
import time

from transit_reliability.ml.scoreboard import slice_sql

MODEL = sys.argv[1]  # a model_name in transit_ml.model_predictions, e.g. fresh_full
W = json.loads(
    subprocess.run(
        ["databricks", "warehouses", "list", "-o", "json", "--profile", "enpu"],
        capture_output=True,
        text=True,
    ).stdout
)[0]["id"]
SLICES = {
    "day type": "day_type",
    "how far into its trip the bus is": "CASE WHEN last_seq <= 3 THEN 'a stop 1-3 (just started)' WHEN last_seq <= 10 THEN 'b stop 4-10' WHEN last_seq <= 25 THEN 'c stop 11-25' ELSE 'd stop 26+' END",
    "hour of day (Pacific)": "CASE WHEN hour_pt < 6 THEN 'a 0-5 night' WHEN hour_pt < 10 THEN 'b 6-9 morning' WHEN hour_pt < 15 THEN 'c 10-14 midday' WHEN hour_pt < 19 THEN 'd 15-18 evening peak' ELSE 'e 19-23 evening' END",
    "route": "route_id",
}
src = (
    f"(SELECT e.*, p.pred_lateness_s FROM workspace.transit_ml.arrival_examples e JOIN workspace.transit_ml.model_predictions p "
    f"ON e.service_date = p.service_date AND e.trip_id = p.trip_id AND e.stop_sequence = p.stop_sequence "
    f"AND CAST(e.as_of AS DOUBLE) = p.as_of_s WHERE p.model_name = '{MODEL}') x"
)


def f(v):
    return "   n/a" if v is None else f"{v:6.1f}"


def run(sql):
    body = json.dumps({"warehouse_id": W, "wait_timeout": "50s", "statement": sql})
    j = json.loads(
        subprocess.run(
            [
                "databricks",
                "api",
                "post",
                "/api/2.0/sql/statements",
                "--profile",
                "enpu",
                "--json",
                body,
            ],
            capture_output=True,
            text=True,
        ).stdout
    )
    while j["status"]["state"] in ("PENDING", "RUNNING"):
        time.sleep(5)
        j = json.loads(
            subprocess.run(
                [
                    "databricks",
                    "api",
                    "get",
                    f"/api/2.0/sql/statements/{j['statement_id']}",
                    "--profile",
                    "enpu",
                ],
                capture_output=True,
                text=True,
            ).stdout
        )
    assert j["status"]["state"] == "SUCCEEDED", j["status"]
    total = j["manifest"]["total_row_count"]
    rows = j["result"].get("data_array", [])
    assert len(rows) == total, (len(rows), total)  # single page is enough for these small results
    return rows


print("MODEL", MODEL)
for title, expr in SLICES.items():
    rows = run(slice_sql(src, expr, {MODEL: "sched + pred_lateness_s"}, "pred_lateness_s"))
    by = {}
    for k, pred, n, mae, ns, ws in rows:
        by.setdefault(k, {})[pred] = (int(n), float(mae), None if ws is None else float(ws) * 100)
    print(f"\n== {title}")
    print(
        f"{'slice':28s} {'rows':>9s} | {'agency MAE':>10s} {'late-as-now':>11s} {'model':>6s} | {'agency win%':>11s} {'late-as-now':>11s} {'model':>6s}"
    )
    items = (
        sorted(by.items(), key=lambda kv: -kv[1][MODEL][0])
        if title == "route"
        else sorted(by.items())
    )
    if title == "route":
        items = items[:14]
    for k, d in items:
        a, p, m = d["agency"], d["persistence"], d[MODEL]
        print(
            f"{str(k):28s} {m[0]:9d} | {a[1]:10.0f} {p[1]:11.0f} {m[1]:6.0f} | {f(a[2]):>11s} {f(p[2]):>11s} {f(m[2])}"
        )
