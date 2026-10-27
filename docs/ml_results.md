# Machine learning results log

Dated, with sample sizes. Every number says which rows it was measured on. Nothing here is final; the data
covers a few weeks of one city. Method and plan: `docs/ml_design.md`. Scoring: `ml/scoring.py` (WMATA's windows:
a bus predicted 0 to 3 minutes away must arrive within 1 minute early to 1 minute late; 3 to 6: 1.5 early to 2
late; 6 to 12: 2.5 early to 3.5 late; 12 to 30: 4 early to 6 late).

## 2026-10-22 R0: baseline scoreboard, six weekdays (2026-10-14 to 10-21, without the weekend)

Production table `ml.baseline_scores_daily`, rows where all four predictors answer (fresh assigned agency
prediction, history of at least 5 past observations, complete days). Weekend days are not scored yet: the history
predictor needs an earlier weekend (the first one is Oct 17-18, so Oct 24-25 is the first scorable weekend).
Intervals resample the six days (95 percent). Window score = share of arrivals inside WMATA's window for the
predictor's own minutes-away bucket; error in seconds; bias = actual minus predicted (positive = came later).

| Predictor | Window score, all buckets | Typical absolute error | Bias | Rows |
|---|---|---|---|---|
| Timetable | 64.5% [63.2, 65.9] | 185 s | +125 s | 5.29 M |
| Historical average (past days only) | 68.7% [67.8, 69.5] | 152 s | -3 s | 5.58 M |
| Agency (KCM) | 83.8% [83.6, 83.9] | 106 s | -2 s | 5.85 M |
| **Stays as late as now (published information only)** | **84.7% [84.4, 84.9]** | **104 s** | +16 s | 5.85 M |

By window, persistence minus agency (window score points, with a 95 percent day-resampled interval):

| Minutes away | Persistence | Agency | Difference |
|---|---|---|---|
| 0-3 | 70.5% | 71.1% | -0.5 [-0.9, -0.05] |
| 3-6 | 77.1% | 75.7% | +1.4 [+1.1, +1.6] |
| 6-12 | 86.3% | 84.9% | +1.4 [+1.3, +1.6] |
| 12-30 | 90.7% | 89.5% | +1.2 [+1.1, +1.3] |

Reading: the agency and "stays as late as now" are within about one point of each other, but the intervals say the
difference is real and small: persistence ahead by about 1.2 to 1.4 points at 3 minutes and beyond, the agency
ahead by about half a point in the last 3 minutes. Both are about 19 points ahead of the timetable. The agency is
nearly unbiased; persistence runs 16 seconds toward "predicted earlier than the bus came". **This is the bar any
model must clear.** An earlier one-day figure (Oct 20: persistence 84.7, agency 83.7) matches. Six days of one city;
resampling days does not capture week-to-week changes; weekends are missing.

## 2026-10-27 R3 step 1: XGBoost `xgb_a` (no agency prediction), first run

Run `train_ml_arrival_model` (prod table `transit_ml.arrival_examples`, one-off job 592552279063038, 318 s of
compute). Trained on 2.0 M rows sampled from Oct 14-20; tuned on Oct 21-22 (stopped at 432 trees); **scored once
on Oct 23, 24, 25 and 26 (Fri, Sat, Sun, Mon)**, 4.0 M rows. Features: time and schedule, the bus's own recent
lateness, route, history of past days, last hour's weather. No `kcm_*` column (decision 0029; the model never uses the agency prediction). Same scoreboard SQL
as the baselines; intervals resample the four test days (95 percent); error in seconds.

| Predictor | Window score | Average absolute error | Rows scored |
|---|---|---|---|
| **XGBoost xgb_a** | **90.7% [90.1, 91.2]** | **81.8 s** | 3.48 M |
| Stays as late as now | 86.1% [85.2, 87.4] | 97.2 s | 3.41 M |
| Agency (KCM) | 85.3% [84.1, 87.0] | 98.0 s | 3.41 M |
| Historical average | 70.0% [69.1, 71.3] | 142.7 s | 3.27 M |
| Timetable | 66.6% [65.2, 67.5] | 170.1 s | 3.10 M |

xgb_a minus the agency: +5.4 points [+3.8, +6.5]; minus "stays as late as now": +4.6 [+3.4, +5.4].
What the model leaned on (share of gain): lateness at the last known stop 56%, lateness one stop before 23%,
history 6%, scheduled time to go 5%.

**Cautions.** (1) Four days, one of them (Oct 23) with the agency feed outage in the morning; the weekend is in the
test but a full weekend of training history is only Oct 17-18. (2) Rows scored differ a little by predictor
because each is placed in the window group of its OWN predicted minutes-away (WMATA's rule); 3.10 to 3.48 M, so
this is not strictly "identical rows", and the paired gain intervals inherit that. (3) These four days are not
the six weekdays of the earlier table, so compare predictors only within a table. (4) One model, one run: no
repeat runs with different random seeds yet. (5) Not yet tested: ablations, route-by-route and
hour-by-hour slices.

## 2026-10-27 R3 step 2: `xgb_v2`, with hour and exact-trip history

Same split, rows, settings and scoring as `xgb_a`. Added to the inputs: lateness at this stop in the same clock
hour on past days and on this exact scheduled trip, each with its count of past observations (training table
rebuilt first; zero rows with history from the same day or later; on average 4.0 past observations for the exact
trip, 14.5 for the hour, 63.3 for the 6-hour block; 18% of rows have no exact-trip history). Run 2026-10-27,
stopped at 351 trees.

| Predictor | Window score | Average absolute error |
|---|---|---|
| `xgb_v2` | 90.7% [90.2, 91.2] | 81.0 s |
| `xgb_a` (before) | 90.7% [90.1, 91.2] | 81.8 s |
| Stays as late as now | 86.1% | 97.2 s |
| Agency | 85.3% | 98.0 s |

`xgb_v2` minus the agency: +5.46 points [+3.87, +6.48]; minus "stays as late as now": +4.67 [+3.54, +5.39].

Reading: the finer history made **no visible difference** to the window score and shaved 0.8 s (1%) off the
average error. The exact-trip and same-hour columns took 2.5% and 2.1% of the model's gain; the lateness of the
bus right now (57%) and one stop earlier (23%) still carry the prediction. The earlier experiment (history alone,
no live lateness) did show the exact trip as the best history; here the live lateness already holds most of that
information. With only 4 past observations per trip this may improve as weekdays accumulate (unverified).
