# FinOps evaluation report (Chapter 98)

Source: `docs/evaluation/finops-eval.json`, produced by `scripts/run_finops_eval.py` against the running compose stack
(period 2026-12, synthetic data only). Re-run the script to refresh the numbers; they are not hand-edited.

## Workload

| Measure | Value |
|---|---|
| Fixed eval questions (20, from `backend/data/fixtures/eval_queries.json`) | 20 |
| HTTP 200 (served) | 15 |
| HTTP 402 (approval required by policy) | 5 |

## Quality (answer behaviour, not a retrieval benchmark)

| Measure | Value |
|---|---|
| Answerable questions served | 13 |
| Answerable questions where the expected document was cited | 9 of 13 |
| Unanswerable questions (EQ-17, EQ-18) | 2 of 2 returned HTTP 200 with outcome `refused_ungrounded` (no invented answer) |
| Answers grounded by model | gpt-4o: 9 (the offline extractive answerer is billed at the selected model rate) |

Honest reading: 9 of 13 is a small sample. Four answerable questions were served but did not cite the expected document.

## Cost and unit economics

| Measure | Value |
|---|---|
| Cost per request (all served and halted requests, period to date) | 0.001781 USD |
| Cost per user | 0.091711 USD |
| Cost per successful grounded answer | 0.002175 USD |
| Attribution, workload-level | 100.0% |
| Attribution, period completeness | 95.1% (the rest is seeded telemetry with partial, rejected or unattributed tags, shown on purpose) |

## Budget behaviour

| Measure | Value |
|---|---|
| Budget actions recorded | warn 10, allow 5, require_approval 5 |
| Requests in warn or exhausted state | 75% |
| Routed answers (budget-driven model change) | 0 |

Routing did not trigger in this run. No tenant that sent eval traffic reached `exhausted` (the 0.80 soft line produced
warnings, and the cobalt tenant's exhausted policy is approval, not routing). The fixture set therefore does not exercise
the route-to-cheaper-model path end to end. The unit tests cover that path. No savings figure is claimed.

## Reconciliation and allocation

| Measure | Value |
|---|---|
| Shared pool allocated at close | 0.030000 USD (exact, largest-remainder split) |
| Reconciliation status after close | fail |
| Total ledger vs billed | 0.550268 vs 0.509431 USD |
| Largest per-resource variance | 20.0% of billed |

Why it fails: the synthetic provider invoice was snapshotted when the fixtures were generated. Live tests, smoke tests and
this eval then added usage, so the ledger is higher than the invoice on `model_input` and `model_output`, which exceed the
tolerance (larger of 0.5% or 0.01 USD). The check is working as designed: it flags post-snapshot usage. A real close would
compare against an invoice issued after the usage period ends.

## Forecast back-test

| Measure | Value |
|---|---|
| Forecast at day 15 | 0.634903 USD |
| Month-end actual (at this point) | 0.478475 USD |
| Error | 32.7% |

The linear forecast (`actual * days_in_period / days_elapsed`) overshoots by a third on this data. The eval run is a
burst of traffic at one point in the period, not a steady daily rate, so a straight-line extrapolation from it is
not a fair test of the forecast. Treat this number as a limitation, not a forecast accuracy claim.

## What this does not show

* Quality numbers come from 20 questions and one tenant corpus of synthetic documents.
* Costs use the synthetic rate card `rc-2026-12-a`; they are not real provider prices.
* Routing savings are unmeasured in this run.
