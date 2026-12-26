-- Chapter 98 schema (RAG FinOps). Idempotent: safe to run on every deploy (see app/db/migrate.py).
-- Schemas: finops (registry, rate cards, budgets, ledger), data (tenant corpus and vectors), audit (append-only).

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS finops;
CREATE SCHEMA IF NOT EXISTS data;
CREATE SCHEMA IF NOT EXISTS audit;

-- ---------- registry (synthetic tenants, products, workflows) -----------------
CREATE TABLE IF NOT EXISTS finops.tenants (
    tenant_id   TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    plan        TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('active', 'suspended'))
);
CREATE TABLE IF NOT EXISTS finops.products (
    product_id  TEXT PRIMARY KEY,
    tenant_id   TEXT NOT NULL REFERENCES finops.tenants (tenant_id),
    name        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS finops.workflows (
    workflow_id TEXT NOT NULL,
    product_id  TEXT NOT NULL REFERENCES finops.products (product_id),
    name        TEXT NOT NULL,
    PRIMARY KEY (product_id, workflow_id)
);

-- ---------- rate cards and policies (versioned, one active at a time) ---------
CREATE TABLE IF NOT EXISTS finops.rate_cards (
    version     TEXT PRIMARY KEY,
    status      TEXT NOT NULL CHECK (status IN ('draft', 'active', 'retired')),
    content     JSONB NOT NULL,
    created_by  TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_rate_card ON finops.rate_cards (status) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS finops.policies (
    version      TEXT PRIMARY KEY,
    status       TEXT NOT NULL CHECK (status IN ('draft', 'active', 'retired')),
    content      JSONB NOT NULL,
    created_by   TEXT NOT NULL,
    approved_by  TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_policy ON finops.policies (status) WHERE status = 'active';

-- ---------- budgets, routes, shared pools ------------------------------------
CREATE TABLE IF NOT EXISTS finops.budgets (
    tenant_id         TEXT NOT NULL REFERENCES finops.tenants (tenant_id),
    period            TEXT NOT NULL CHECK (period ~ '^[0-9]{4}-[0-9]{2}$'),
    amount            NUMERIC(14, 6) NOT NULL CHECK (amount >= 0),
    approved_overrun  NUMERIC(14, 6) NOT NULL DEFAULT 0 CHECK (approved_overrun >= 0),
    currency          TEXT NOT NULL DEFAULT 'USD',
    updated_by        TEXT NOT NULL,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, period)
);

CREATE TABLE IF NOT EXISTS finops.model_routes (
    primary_model   TEXT NOT NULL,
    fallback_model  TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    index_name      TEXT NOT NULL,
    approved        BOOLEAN NOT NULL DEFAULT false,
    approved_by     TEXT,
    PRIMARY KEY (primary_model, fallback_model)
);

CREATE TABLE IF NOT EXISTS finops.shared_pools (
    period       TEXT PRIMARY KEY,
    amount       NUMERIC(14, 6) NOT NULL CHECK (amount >= 0),
    currency     TEXT NOT NULL DEFAULT 'USD',
    description  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS finops.provider_invoice_lines (
    id              BIGSERIAL PRIMARY KEY,
    period          TEXT NOT NULL,
    line_id         TEXT NOT NULL,
    resource_type   TEXT NOT NULL,
    billed_amount   NUMERIC(14, 6) NOT NULL,
    currency        TEXT NOT NULL DEFAULT 'USD',
    source          TEXT NOT NULL DEFAULT 'synthetic-invoice'
);
CREATE INDEX IF NOT EXISTS invoice_period_idx ON finops.provider_invoice_lines (period);

-- ---------- metering: usage records and the cost ledger -----------------------
CREATE TABLE IF NOT EXISTS finops.usage_records (
    usage_id           TEXT PRIMARY KEY,
    request_id         TEXT NOT NULL,
    tenant_id          TEXT NOT NULL,
    product_id         TEXT NOT NULL,
    workflow_id        TEXT NOT NULL,
    user_id            TEXT NOT NULL,
    model_id           TEXT NOT NULL,
    embedding_model    TEXT NOT NULL,
    index_name         TEXT NOT NULL,
    input_tokens       INT NOT NULL CHECK (input_tokens >= 0),
    output_tokens      INT NOT NULL CHECK (output_tokens >= 0),
    embedding_units    INT NOT NULL CHECK (embedding_units >= 0),
    rerank_units       INT NOT NULL CHECK (rerank_units >= 0),
    retrieval_count    INT NOT NULL CHECK (retrieval_count >= 0),
    storage_units      NUMERIC(14, 6) NOT NULL CHECK (storage_units >= 0),
    ingested_chunks    INT NOT NULL CHECK (ingested_chunks >= 0),
    network_bytes      BIGINT NOT NULL CHECK (network_bytes >= 0),
    duration_ms        INT NOT NULL CHECK (duration_ms >= 0),
    outcome            TEXT NOT NULL,
    attribution_status TEXT NOT NULL CHECK (attribution_status IN
                           ('attributed', 'partial', 'tag_rejected', 'unattributed')),
    billing_period     TEXT NOT NULL,
    occurred_at        TIMESTAMPTZ NOT NULL,
    rate_version       TEXT NOT NULL,
    policy_version     TEXT,
    fingerprint        TEXT NOT NULL,
    ingested_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Duplicate telemetry for the same tenant and request is rejected here, so it cannot double-count.
    UNIQUE (tenant_id, request_id)
);
CREATE INDEX IF NOT EXISTS usage_period_tenant_idx ON finops.usage_records (billing_period, tenant_id);
CREATE INDEX IF NOT EXISTS usage_tenant_time_idx ON finops.usage_records (tenant_id, ingested_at);

CREATE TABLE IF NOT EXISTS finops.cost_lines (
    id                BIGSERIAL PRIMARY KEY,
    usage_id          TEXT REFERENCES finops.usage_records (usage_id),
    source            TEXT NOT NULL CHECK (source IN ('usage', 'shared_allocation')),
    tenant_id         TEXT NOT NULL,
    product_id        TEXT NOT NULL,
    workflow_id       TEXT NOT NULL,
    billing_period    TEXT NOT NULL,
    resource_type     TEXT NOT NULL,
    quantity          NUMERIC(20, 6) NOT NULL CHECK (quantity >= 0),
    unit_rate         NUMERIC(20, 8) NOT NULL CHECK (unit_rate >= 0),
    cost              NUMERIC(14, 6) NOT NULL CHECK (cost >= 0),
    currency          TEXT NOT NULL,
    cost_type         TEXT NOT NULL CHECK (cost_type IN ('direct_measured', 'allocated_shared', 'estimated')),
    allocation_method TEXT NOT NULL,
    rate_version      TEXT NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (usage_id, resource_type)
);
CREATE INDEX IF NOT EXISTS cost_period_tenant_idx ON finops.cost_lines (billing_period, tenant_id);

CREATE TABLE IF NOT EXISTS finops.budget_decisions (
    id               BIGSERIAL PRIMARY KEY,
    request_id       TEXT NOT NULL,
    tenant_id        TEXT NOT NULL,
    period           TEXT NOT NULL,
    budget           NUMERIC(14, 6) NOT NULL,
    approved_overrun NUMERIC(14, 6) NOT NULL,
    actual           NUMERIC(14, 6) NOT NULL,
    forecast         NUMERIC(14, 6) NOT NULL,
    threshold        NUMERIC(14, 6) NOT NULL,
    state            TEXT NOT NULL,
    action           TEXT NOT NULL,
    route_model      TEXT,
    policy_version   TEXT NOT NULL,
    rate_card_version TEXT,
    reason           TEXT NOT NULL,
    decided_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS decisions_tenant_idx ON finops.budget_decisions (tenant_id, decided_at);

-- ---------- data plane (tenant corpus and vectors) ----------------------------
CREATE TABLE IF NOT EXISTS data.documents (
    doc_id          TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL,
    product_id      TEXT NOT NULL,
    title           TEXT NOT NULL,
    content_sha256  TEXT NOT NULL,
    chunk_count     INT NOT NULL,
    embedding_model TEXT NOT NULL,
    index_name      TEXT NOT NULL,
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Dimension 1536 = text-embedding-3-large with `dimensions=1536` (pgvector HNSW limit is 2000).
CREATE TABLE IF NOT EXISTS data.chunks (
    id              BIGSERIAL PRIMARY KEY,
    doc_id          TEXT NOT NULL REFERENCES data.documents (doc_id) ON DELETE CASCADE,
    chunk_index     INT NOT NULL,
    tenant_id       TEXT NOT NULL,
    product_id      TEXT NOT NULL,
    index_name      TEXT NOT NULL,
    title           TEXT NOT NULL,
    content         TEXT NOT NULL,
    embedding       vector(1536) NOT NULL,
    embedding_model TEXT NOT NULL,
    UNIQUE (doc_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS chunks_acl_idx ON data.chunks (tenant_id, product_id, index_name, embedding_model);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON data.chunks USING hnsw (embedding vector_cosine_ops);

-- ---------- audit (append-only evidence) ---------------------------------------
CREATE TABLE IF NOT EXISTS audit.events (
    id               BIGSERIAL PRIMARY KEY,
    request_id       TEXT NOT NULL,
    actor            TEXT NOT NULL,
    tenant_id        TEXT,
    service_identity TEXT NOT NULL,
    resource         TEXT NOT NULL,
    action           TEXT NOT NULL,
    decision         TEXT NOT NULL,
    policy_version   TEXT,
    reason           TEXT,
    detail           JSONB NOT NULL DEFAULT '{}'::jsonb,
    event_time       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION audit.reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit events are append-only';
END;
$$;

DROP TRIGGER IF EXISTS audit_append_only ON audit.events;
CREATE TRIGGER audit_append_only
    BEFORE UPDATE OR DELETE ON audit.events
    FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation();
