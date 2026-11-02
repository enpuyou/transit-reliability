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

## 2026-10-27 R3 step 3: ablation on the 60-minute table, plus the Transit app score and error by distance

Training table rebuilt with targets up to 60 minutes ahead (14.9 M rows, 14 days; zero leak-check hits) and two new
input groups. Four models, same split (train Oct 14-20, tune Oct 21-22, test Oct 23-26), same 2.0 M sampled
training rows and settings; the only difference is which input groups each model sees. All scored by the same
scoreboard rows. `xgb_v2b` is the control (inputs of `xgb_v2` on the new table).

| Model (inputs) | WMATA window score | Average miss | Transit app score (average of 4 groups) |
|---|---|---|---|
| `xgb_v2b` (no new groups) | 90.6% [90.0, 91.0] | 81.4 s | 72.9 |
| `xgb_no_drift` (adds previous bus) | 90.8% [90.2, 91.3] | 80.7 s | 73.4 |
| `xgb_no_prev` (adds typical change) | 93.7% [93.3, 94.0] | 73.6 s | 77.6 |
| **`xgb_v3` (adds both)** | **93.6% [93.2, 94.0]** | **73.6 s** | **77.3** |
| Stays as late as now | 86.0% [85.1, 87.4] | 98.8 s | 69.2 |
| Agency (KCM) | 85.2% [84.1, 87.0] | 98.2 s | 64.2 |
| Historical average | 70.0% | 142.9 s | 43.7 |
| Timetable | 66.5% | 170.9 s | 48.5 |

`xgb_v3` minus agency: +8.40 points [+6.58, +9.56]; minus "stays as late as now": +7.66 [+6.27, +8.55].

**What each new group did.**
- **Typical change since the bus's current stop** (past days' lateness at the target stop minus past days'
  lateness at the bus's current stop; the data version of OneBusAway's slack rule): +3.0 points. This is the whole
  gain. Leaving it out drops the score to the control's level.
- **Previous bus at the target stop** (its lateness there, how long ago, its schedule gap): **no measurable gain**
  (+0.2 points with the other group missing, -0.1 with it present; inside the noise). TriMet's report likewise
  found no significant gain from this family of inputs.

**Error by how far away the bus really was** (average miss in seconds, same rows for every predictor; the 90th
percentile is in the job output):

| Minutes until arrival | Typical stops ahead | Rows | Agency | Stays as late as now | `xgb_v3` |
|---|---|---|---|---|---|
| 0-3 | 2.9 | 555 k | 63 | 48 | **33** |
| 3-6 | 5.8 | 510 k | 87 | 71 | **50** |
| 6-10 | 9.0 | 596 k | 103 | 89 | **64** |
| 10-15 | 13.0 | 633 k | 116 | 106 | **79** |
| 15-30 | 20.7 | 1.18 M | 136 | 135 | **103** |
| 30-60 | 34.6 | 483 k | 176 | 195 | **139** |

Reading: error grows with distance for everyone (the model 33 s at under 3 minutes to 139 s at 30-60). The model
leads at every distance; its share of the agency's error shrinks from about half near (33 vs 63) to about
four-fifths far (139 vs 176). Past 30 minutes "stays as late as now" is WORSE than the agency (195 vs 176 s),
which is the "drifts on longer legs" the trade literature describes. Neither public benchmark scores beyond 15
(Transit) or 30 (WMATA) minutes, so the last two rows have no public yardstick.

**Cautions.** Four test days (one with the agency feed outage), one random seed per model, intervals from
resampling four days. The "typical change" gain is large enough to hold up under that, but the exact size is not
precise. Transit's score uses its own rule of sorting by real minutes to arrival; the figure is our
re-implementation from its README, not run through Transit's code (unverified). Weather, route and the other
groups have not been ablated yet.

## 2026-10-31 R3 step 4: finishing the ablation, and one invalid round

Test window 2026-10-22 to 10-25 (the last four days built with all the inputs), tune 10-20 and 10-21, train
10-15 to 10-19, 2.0 M sampled training rows. Window score = share of predictions inside the WMATA window; the
agency scores 85.2 and "stays as late as now" 85.8 on the same rows. Transit score: agency 64.6, persistence 69.4.

| Run | Window score % | 95% interval | Average miss (s) | Transit score |
|---|---|---|---|---|
| Full model, seed 0 | 93.5 | 93.2 to 93.8 | 74.6 | 78.5 |
| Full model, seed 1 | 93.5 | 93.2 to 93.8 | 74.8 | 78.1 |
| Full model, seed 2 | 93.5 | 93.2 to 93.8 | 74.8 | 78.1 |
| Without route | 93.4 | 93.0 to 93.8 | 75.2 | 78.2 |
| Without weather | 93.4 | 93.1 to 93.8 | 74.9 | 77.9 |
| Without time and schedule | 93.3 | 92.9 to 93.7 | 75.4 | 78.4 |
| Without history (past days only) | 93.6 | 93.3 to 93.9 | 74.5 | 78.2 |
| Without "where the bus is now" | 73.1 | 72.5 to 74.0 | 127.8 | 53.7 |

Reading. Three seeds give the same 93.5, so the result is not a lucky draw (the seed changes the 2.0 M training
rows chosen and XGBoost's own randomness; the test rows are the same each time). Taking out route, weather, time
of day or history moves the score by 0.1 to 0.2 points, inside the intervals: none of them is needed once the
bus's current lateness and the typical change since its current stop are in. Taking out "where the bus is now"
drops the model below the agency (73.1 vs 85.2): everything else is a correction to that. Together with the
2026-10-27 ablation (typical change +3.0 points, previous bus nothing) the model is, in effect, "how late is it now,
plus how much buses on this trip usually gain or lose from here". Not tested: removing two groups at once (the
others may cover for each other), weekends alone, buses that just started their trip.

**Invalid round, same day.** A first set of seven runs used test days 10-27 to 10-30 and scored 87.8 for the full
model. Those days had every history, typical-change and previous-bus input empty (checked: 100% null from
2026-10-26): the daily job in prod still runs the old code (the prod deploy was refused by the permission check),
and it rebuilt those days without the new columns. A run reporting SUCCESS hid this. Those numbers are not results.
Consequence: `arrival_examples` cannot reproduce the 2026-10-27 test window (10-26 was rebuilt by old code); the
stored `model_predictions` for that run are intact.

## 2026-11-01 R3 step 5: new test days, after the prod deploy and table rebuild

After the prod deploy, `arrival_examples` was rebuilt from 2026-10-26 with the new code (every input populated:
under 1% empty history inputs, 0 inputs from after their moment). Trained on 2026-10-14 to 10-24, tuned on 10-25 and
10-26, tested on 10-27 to 10-30, days no earlier model has seen. Agency 84.6%, "stays as late as now" 85.1%.

| Run | Window score % | 95% interval | Average miss (s) | Transit score |
|---|---|---|---|---|
| Full model | 94.0 | 93.7 to 94.2 | 73.8 | 80.1 |
| Without "typical change" | 91.2 | 90.9 to 91.4 | 80.6 | 73.2 |

The typical-change input is worth 2.8 points here (3.0 on the earlier days), so that finding holds on new days.
The full model leads the agency by 9.4 points and "stays as late as now" by 8.9 (Transit score 80.1 vs 64.5 and
69.2). One seed each; the earlier three-seed check showed no spread. Rebuild: 175 s for the examples and 24 s for
the baseline scores (5 days).

## 2026-11-01 R3 step 6: results by slice

`scripts/ml_slices.py <model_name>` scores the model, the agency and "stays as late as now" on the same rows,
cut four ways. Window score = share of predictions inside the WMATA window (only predictions that land 0 to 30
minutes away can be sorted, so far-off arrivals count in the average miss, not the window score). Two models:
`full_c_seed0` (test 10-22 to 10-25: Thursday to Sunday) and `fresh_full` (test 10-27 to 10-30, weekdays).

| Slice | Agency, then model: window score % (`full_c_seed0`) | Same, `fresh_full` |
|---|---|---|
| Saturday | 87.0, 93.5 | n/a (no weekend) |
| Sunday | 87.1, 94.0 | n/a |
| Weekday | 84.0, 93.4 | 84.6, 94.0 |
| Bus at its stop 1 to 3 (just started) | 88.2, 94.4 | 87.5, 94.6 |
| Stop 4 to 10 | 87.3, 94.4 | 86.7, 94.7 |
| Stop 11 to 25 | 84.9, 93.6 | 84.3, 94.0 |
| Stop 26 or later | 80.1, 91.4 | 79.8, 92.2 |
| Night, 0 to 5 am | 87.6, 95.0 | 88.6, 96.2 |
| Morning, 6 to 9 | 87.0, 94.8 | 85.8, 94.4 |
| Midday, 10 to 14 | 84.6, 93.4 | 84.3, 94.0 |
| Evening peak, 3 to 6 pm | 83.0, 91.9 | 81.5, 92.1 |
| Evening, 7 to 11 pm | 86.8, 94.3 | 86.7, 95.3 |

Average miss in seconds, `fresh_full`: just started (stop 1 to 3) agency 131, "as late as now" 176, model 95;
stop 26 or later agency 102, 96, model 67.

Reading. The model beats the agency in every slice. Its lead is smaller on weekends (+6.5 and +6.9 points, against
+9.4 on weekdays) because the agency is better then, and smaller for a bus that just started (+6.2 and +7.1). It is
largest where the agency is weakest: late in the trip (+11.3, +12.4), the evening peak (+8.9, +10.6). On the 14
busiest routes the model scores 91.2 to 96.3 (`full_c_seed0`) and 91.5 to 96.3 (`fresh_full`); the E Line
(`102615`) is the hardest for everyone (agency 77.3 and 78.1, model 91.2 and 91.5), so the model's lead there is
the largest (+13.9, +13.4); route 62 (`100252`) has the smallest lead (+3.9, +5.5). Not done: error bars per
slice, routes outside the 14 busiest, holidays, and slices where the model is least certain.

## 2026-11-01 R3 step 7: other model families, same inputs, same test days (10-27 to 10-30)

Window score as before. Agency 84.6, "stays as late as now" 85.1; Transit score: agency 64.5, "as late as now" 69.2.

| Model | Window score % | 95% interval | Average miss (s) | Transit score | Median error (s) |
|---|---|---|---|---|---|
| XGBoost (`fresh_full`, 184 trees) | 94.0 | 93.7 to 94.2 | 73.8 | 80.1 | 3.4 |
| LightGBM (`alt_lightgbm`, 162 trees) | 93.9 | 93.6 to 94.1 | 74.0 | 81.6 | 6.6 |
| Small neural network (`alt_mlp`, kept epoch 1) | 91.5 | 91.3 to 91.8 | 84.0 | 88.4 | 33.8 |

(Median error = actual arrival minus predicted, on predictions under 15 minutes ahead; positive = the bus came
later than predicted. Measured on `sched_to_go_s` under 900 s.)

Reading. LightGBM ties XGBoost: the same idea with another implementation adds nothing. The network is worse by
the main measure (2.5 points, 10 more seconds of average miss) and was an untuned first attempt: its error on
the tuning days was lowest after the first pass over the data (86.2 s) and rose afterwards (90.5, 92.0, 89.1), so
training was unstable or overfit, and early stopping kept epoch 1. A fairer network needs a lower learning rate,
more regularisation and several seeds; that was not tried.

**A caution about the Transit score.** The network scores highest on Transit's score (88.4) while being the least
accurate model by every other measure. Cause: Transit's window tolerates a bus arriving up to 90 s later than
predicted (for 0 to 3 minutes) but only 30 s earlier, and the network predicts early (median 34 s). A prediction
that runs early scores better, so the Transit score can be raised by a bias, not by accuracy. Our XGBoost is
trained to be unbiased (absolute-error loss), so its Transit score is probably a lower bound of what a shifted
version would get. Treat Transit's number as one view and keep the average miss next to it. Not tested: shifting
XGBoost's predictions by a fixed number of seconds to see how much of the score is bias.

**A mistake caught on the way.** The first LightGBM and network runs printed scores identical to XGBoost's: the
option choosing the model never reached the training code (an edit that silently did not apply). They were
retrained after the fix; a test now checks that every option reaches `run`. Identical scores from supposedly
different models are the signal to look for.
