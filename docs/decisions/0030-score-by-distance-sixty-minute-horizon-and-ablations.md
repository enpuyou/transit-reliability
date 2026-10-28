# 0030: Score by distance, extend to 60 minutes, and keep ablations as the way to judge a new input

Date: 2026-10-27
Status: accepted

## Why

The owner asked about a bus that has just left the first stop and a rider 20 or 30 stops down the line. Our first
scoreboard blended every distance into one number, and both public benchmarks stop at 15 (Transit app) or 30
(WMATA) minutes, so the far case was invisible.

## Decisions

1. **Report error by real minutes until arrival** (0-3, 3-6, 6-10, 10-15, 15-30, 30-60), on the same rows for every
   predictor, with no window rule, so nothing is dropped. The headline window scores stay, but the distance table
   is the honest picture of the far case.
2. **Targets up to 60 minutes ahead** (was 40). Only 5 percent more rows, because few trips last longer than an
   hour, but the last band is now covered.
3. **A second scoring language, the Transit app benchmark**, next to WMATA's: stricter windows, sorted by the
   real time left, overall = plain average of the four groups. It is our re-implementation of its README.
4. **A new input is judged by an ablation, not by argument.** The same model is trained with and without the new
   group on the same rows, and the difference reported with the day-resampled interval. Done for "typical
   change" (kept: +3.0 points) and "previous bus" (no gain, still kept in the table and the model's inputs
   because it costs nothing and the evidence is only four days; revisit with more data).
5. Training rebuilds and runs are one-off jobs with the dev wheel (`docs/commands.md`), not scheduled.
