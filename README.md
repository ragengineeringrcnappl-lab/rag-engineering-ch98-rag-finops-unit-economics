# Chapter 98: RAG FinOps, Unit Economics, Chargeback, and Budget Enforcement

A synthetic multi-tenant SaaS RAG platform that meters every question, attributes its cost to a tenant, product
and workflow, reconciles the ledger against a provider invoice, allocates shared cost, produces a chargeback file,
and enforces budgets before retrieval runs. All tenants, users, documents, usage, prices and invoices are synthetic.

## What it does

* **Metering:** each question, ingestion run and gateway telemetry event becomes one usage record with cost lines
  (compute, model input, model output, embedding, vector search, rerank, storage, network, ingestion, shared platform).
  The usage row, its cost lines and an audit row are written in one transaction. Duplicate request IDs write nothing.
* **Attribution:** the tenant comes only from the token. Telemetry tags are validated; bad tags are kept as
  `tag_rejected` or `unattributed`, so no cost disappears from the books.
* **Budgets:** the control plane evaluates state (ok, warn, exhausted), forecast and a policy action
  (allow, warn, route to a lower-cost approved model, rate limit, queue, require approval, deny). The data plane
  fails closed if the control plane is unreachable.
* **Routing:** only approved routes that keep the same embedding model and index are allowed. Access and grounding
  always run.
* **Close:** shared-pool allocation (largest remainder, sums exactly), reconciliation against a provider invoice
  inside a stated tolerance, and a chargeback CSV with a rounding-residual footer.

Decision record: [docs/adr/ADR-001-central-budget-decisions-metered-ledger.md](docs/adr/ADR-001-central-budget-decisions-metered-ledger.md).
Evaluation: [docs/evaluation/finops-evaluation.md](docs/evaluation/finops-evaluation.md) (raw numbers in `finops-eval.json`).

## Architecture

```
            +-----------------+        decision (service token)
 browser -> | React UI :8207  |        +-------------------------+
            | nginx           |        | Control plane :8114     |
            +---+---------+---+        | rate cards, policies,   |
                |         |            | budgets, routes, close, |
     /api/control|         | /api/data  | chargeback, dashboard   |
                v         v            +------------^------------+
   +------------+---+  +--+-------------------+     |
   | Control plane  |  | Data plane :8115     +-----+
   | FastAPI        |  | FastAPI + LangGraph  |  budget gate (fail closed)
   +-------+--------+  | identity > attribution > budget gate > access >
           |           | retrieval > generation > grounding > metering > audit
           |           +----------+-----------+
           |                      |
           +----------+-----------+
                      v
          PostgreSQL 17 + pgvector :5447
          schemas: finops, data, audit (append-only audit trigger)
```

Backend: FastAPI, Pydantic v2, LangGraph (query workflow), LangChain (text splitting, embeddings interface),
psycopg 3 with pooling, Decimal money at micro-dollar precision. One file per agent under `backend/app/agents/`.
Frontend: React 18 and Vite, built inside Docker, served by nginx.

## Run it with Docker Compose

Requirements: Docker with Compose v2. Ports used: 5447 (Postgres), 8114 (control plane), 8115 (data plane), 8207 (UI).

```bash
cp .env.example .env          # optional; defaults work
docker compose up -d --build  # postgres, migrate (one-shot), control-plane, data-plane, frontend
docker compose ps             # wait for "healthy"
```

* UI: http://localhost:8207
* Control plane Swagger: http://localhost:8114/docs
* Data plane Swagger: http://localhost:8115/docs

Sign in from the UI with a synthetic demo user (for example `fin-lee`, FinOps analyst, or `end-cobalt`, an end user of
the tenant whose budget is exhausted). Login needs no password; this is a demo, see limitations.

Stop with `docker compose down` (volumes are kept). Use `docker compose down -v` to reset the data.

## Tests

Unit tests (no database, no network; 105 tests):

```bash
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pytest -q
```

Live tests run against the compose stack and are skipped unless `LIVE_STACK=1` (25 tests):

```bash
LIVE_STACK=1 CONTROL_PLANE_URL=http://localhost:8114 DATA_PLANE_URL=http://localhost:8115 pytest tests/test_live_stack.py
```

Or in the compose test profile: `docker compose --profile test run --rm tests`.

Evaluation (writes `docs/evaluation/finops-eval.json`): `python scripts/run_finops_eval.py`.
Screenshots (needs Playwright and Chromium): `python scripts/take_screenshots.py`.

## API

Control plane (`:8114`), all under `/v1` unless noted:

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| POST | `/v1/auth/login` | demo token for a synthetic user |
| GET | `/v1/tenants` | tenants and budget state |
| GET / POST | `/v1/rate-cards` | list and publish rate-card versions |
| GET / POST | `/v1/policies` | active budget policy and new versions |
| GET / PUT | `/v1/budgets` | budgets per tenant, status |
| POST | `/v1/budgets/approvals` | approve a budget overrun |
| POST | `/v1/budget/decisions` | data-plane decision (service token) |
| GET / PUT | `/v1/routes` | approved model routes |
| GET | `/v1/forecast/{period}` | month-end forecast |
| GET | `/v1/provider-invoices/{period}` | invoice lines |
| POST | `/v1/reconciliations/{period}` | ledger vs invoice, tolerance rules |
| POST | `/v1/shared-costs/{period}/allocations` | allocate the shared pool |
| GET | `/v1/chargeback/{period}` | chargeback CSV |
| GET | `/v1/dashboard/unit-economics` | unit economics |
| GET | `/v1/audit/events` | append-only audit trail |

Data plane (`:8115`):

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| POST | `/v1/query` | metered, budget-gated question (200, 202, 402, 403, 429, 503) |
| POST | `/v1/telemetry/usage` | gateway usage batch (idempotent) |
| POST | `/v1/ingest` | tenant corpus ingestion |
| GET | `/v1/usage/recent` | recent usage records |
| GET | `/v1/corpus/status` | document and chunk counts |

## Screenshots

| | |
|---|---|
| ![Unit economics](docs/screenshots/01-unit-economics.png) | ![Grounded answer](docs/screenshots/02-ask-grounded.png) |
| 01 Unit economics | 02 Ask, grounded answer |
| ![Refused ungrounded](docs/screenshots/03-ask-refused-ungrounded.png) | ![Approval required](docs/screenshots/04-ask-approval-required.png) |
| 03 Ask, refused as ungrounded | 04 Ask, halted by budget gate |
| ![Budgets and forecast](docs/screenshots/05-budgets-forecast.png) | ![Reconciliation](docs/screenshots/06-reconciliation.png) |
| 05 Budgets and forecast | 06 Reconciliation |
| ![Chargeback export](docs/screenshots/07-chargeback-export.png) | ![Rate cards and routes](docs/screenshots/08-rate-cards-routes.png) |
| 07 Chargeback export | 08 Rate cards and routes |
| ![Telemetry duplicates](docs/screenshots/09-telemetry-duplicates.png) | ![Audit trail](docs/screenshots/10-audit-trail.png) |
| 09 Telemetry and duplicates | 10 Audit trail |
| ![API reference](docs/screenshots/11-api-reference.png) | ![KB about](docs/screenshots/12-kb-about.png) |
| 11 API reference | 12 Knowledge Base, about |
| ![KB glossary](docs/screenshots/13-kb-glossary.png) | ![KB tools](docs/screenshots/14-kb-tools.png) |
| 13 Knowledge Base, glossary | 14 Knowledge Base, tools and frameworks |
| ![KB code](docs/screenshots/15-kb-code.png) | ![Check my understanding](docs/screenshots/16-check-understanding.png) |
| 15 Knowledge Base, explain the code | 16 Check My Understanding |

## Knowledge Base pointers

The UI has a Knowledge Base section in the sidebar: About this Project, Term Glossary, Tools & Frameworks,
Explain the Code, and Check My Understanding last (at least seven questions per topic). Content lives in
`frontend/src/content/kb.js`.

## Fixtures and data

All data is synthetic: `backend/data/fixtures/` (tenants, identities, rate card, budget policy, corpus, eval queries,
usage telemetry, provider invoice). Regenerate usage and invoice with `python scripts/generate_fixtures.py` (seeded).

## Azure

`deploy/azure/main.bicep` sketches Container Apps, PostgreSQL Flexible Server with the VECTOR extension, and Azure
OpenAI, with `FF_*` feature flags as environment variables. **It is not validated:** no Azure CLI was available, so
`az bicep build` and `what-if` have not run. Nothing is deployed.

## Honest limitations

* Synthetic data only. Tenants, users, prices, invoices and documents are invented. Prices are not real provider prices.
* Demo authentication uses HMAC tokens and a passwordless login. Do not run this as-is in production.
* The answerer is offline and extractive, so answers are billed at the selected model's rate; no real model is called
  unless the Azure flags are on and configured.
* Routing to a cheaper model is implemented and unit-tested, but the evaluation data never pushed a tenant into an
  exhausted state, so the live routing path is not exercised in the evaluation. No routing saving is claimed.
* The `queue` action is recorded but not executed.
* Shared-platform cost is allocated only at period close. Budget actuals count direct usage until the close runs.
* Reconciliation fails after the eval and tests add usage past the invoice snapshot. This is the check working as
  designed, but a real close needs an invoice issued after the period.
* The forecast is linear and overshoots on bursty traffic (32.7% error in the eval back-test).
* The retriever is in-memory for unit tests; the live stack uses pgvector.
* Azure is not deployed and the Bicep file is not validated.
