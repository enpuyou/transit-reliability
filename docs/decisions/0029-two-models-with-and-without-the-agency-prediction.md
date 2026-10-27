# 0029: Two models, with and without the agency's own prediction

Date: 2026-10-23
Status: accepted (owner's decision); not built yet.

## The question

The training table has a column `kcm_delay_s`: the agency's own predicted arrival, expressed as how late it
says the bus will be. The owner pointed out that if the goal is to beat the agency, giving the model the
agency's guess blurs the comparison: a model that leans on that guess may only be correcting the agency, not
beating it.

## Decision

Train every model type twice and report both:

- **Model A, from scratch** (headline). Never sees any `kcm_*` column. The fair test of "can we predict arrivals
  better than the agency, using only what the agency's own public feed also shows us about where the bus is".
- **Model B, a correction.** Model A plus the agency prediction. Shows how much the agency's guess adds, and
  whether correcting it beats both A and the agency. Real systems are often built this way.

Both are scored on exactly the same rows and with the same scoring (docs/ml_design.md section 4). The
scoreboard in `docs/ml_results.md` already shows the agency is about as good as "the bus stays as late as it is
now" (83.8 vs 84.7 percent inside the agency window, 2026-10-22), so A is expected to lose little.

## How

In the feature groups (docs/ml_design.md section 3) "the agency's own prediction" becomes its own group so it can
be switched off. Columns in that group: `kcm_pred_ts`, `kcm_delay_s`, `kcm_age_s`, `kcm_has_bus`,
`kcm_canceled`. The ablation table then has one extra row for it.
