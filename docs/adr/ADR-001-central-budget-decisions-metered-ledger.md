# ADR-001: Central budget decisions with a metered, idempotent cost ledger

Status: accepted for this project. Scope: synthetic multi-tenant SaaS RAG platform (Chapter 98).

## Context

Tenant cost cannot be read from the cloud bill. A monthly bill shows totals per service, not which tenant or
workflow caused them, and it hides retrieval, storage and ingestion overhead. Token counters inside the app
are close to the model bill but miss everything else. Budgets must also stop runaway spend without weakening
access checks or grounding, and every decision must be explainable later.

## Baseline (the simplest working version)

1. Log token counts per request in the application.
2. Multiply by a single price per model at the end of the month.
3. Compare the monthly total with the budget in a spreadsheet and stop the service by hand when it is exceeded.

Problems: no tenant split beyond the logs; retries and duplicate log lines double-count; rate changes rewrite
history; no decision record; the stop is manual and late; cost per token is the only metric.

## Decision

Three parts, each a separate module with its own tests:

1. **Metered, idempotent ledger.** Every question, ingestion run and gateway event becomes one usage record
   keyed by (tenant, request id). Its cost lines (one per resource type) are written in one transaction with
   an audit row. A duplicate writes nothing; a conflicting duplicate is audited. Each cost line stores its rate
   version and cost type (direct measured, allocated shared, estimated).
2. **Budget engine as pure functions.** State (ok, warn, exhausted), forecast and policy action come from
   `app/finops/budget.py` with exact boundaries: warn at or above the soft limit, exhausted at or above the
   budget. The engine returns the policy version and a reason. It runs in the control plane.
3. **Enforcement adapter in the request path.** The data plane asks the control plane for a decision before
   retrieval (fail closed). Only the generator model can change (approved, index-compatible routes). Access
   and grounding always run, and every halted request still writes a usage row and an audit row.

## Alternatives considered

| Option | Why not chosen here |
|---|---|
| Cloud cost export only (per resource group or tag) | Cannot split one shared database or model deployment across tenants. Kept as the reconciliation target instead. |
| Streaming pipeline (Kafka or Event Hubs) for usage | Right at scale, but adds a moving part the learner must operate. The ledger keeps the same idempotency key so a stream can be added later. |
| Budget check inside the data plane with a local counter | Each replica would see a different spend. The control plane is the single source of truth for the period. |
| Hard block at the budget with no alternatives | Stops the product for every user. Policy actions (warn, route, rate-limit, approval) keep service with controls. |
| Route to any cheaper model | Could change which passages are visible or the embedding space. Only approved, index- and embedding-compatible routes are allowed. |

## Consequences

* The control plane must be reachable for every question. When it is not, questions are refused with 503 and
  recorded. This protects budgets and the audit trail at the cost of availability; it is a deliberate choice.
* Shared platform cost is allocated at period close, not per request. Budget actuals therefore exclude shared
  cost until the close runs. This is documented in the README limitations.
* Rate changes create a new card version. Historical records keep their rate version, so restated history is
  never silent.
* Reconciliation compares the ledger with an invoice inside a declared tolerance (the larger of 0.5 percent or
  0.01 USD). Usage recorded after the invoice snapshot appears as variance; that is intended.
* Money is `Decimal` at micro-dollar precision with half-up rounding. Floats never enter the ledger.

## Verification

* Unit tests: boundaries (exactly at soft limit, at budget, one micro-dollar below), rounding, duplicates,
  conflicts, rollback and retry, route compatibility, reconciliation tolerance, allocation exactness,
  invariance of retrieval and grounding under routing, fail-closed client behaviour.
* Live tests against the compose stack: token and tenant checks, suspended tenant, approval, tag rejection,
  duplicate and conflict telemetry, reconciliation, allocation idempotency, chargeback footer, audit contents.
* Evaluation: docs/evaluation/finops-evaluation.md (numbers measured on the running stack).
