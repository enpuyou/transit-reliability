# 0029: The model never sees the agency's own prediction

Date: 2026-10-23, revised 2026-10-27
Status: accepted (owner's decision); in force.

## The question

The training table has the agency's predicted arrival (`kcm_pred_ts`, `kcm_delay_s`, `kcm_age_s`, `kcm_has_bus`,
`kcm_canceled`). The goal of the project is to beat the agency. A model that is handed the agency's guess may
only be correcting it, which is a different claim from "we predict better".

## Decision

No model uses any `kcm_*` column as an input. On 2026-10-23 the plan was two models (without, and with a
correction variant); on 2026-10-27 the owner dropped the second one ("we are trying to beat it"), so only one
model is trained. The `kcm_*` columns stay in the training table for one purpose: scoring the agency as a
baseline, and choosing the rows every predictor is scored on (the agency had a fresh, assigned, non-canceled
prediction). A test (`test_model_never_sees_the_agency_prediction_or_the_answer`) fails if a `kcm_*` column or an
answer column ever enters the feature list.

## Consequence

The scoreboard compares the model with the agency fairly: the model uses only where the bus is, how late it has
been, the route, time, past days and weather, all of which are public. If the model wins, it is because those
inputs are used better, not because it borrowed the agency's guess.
