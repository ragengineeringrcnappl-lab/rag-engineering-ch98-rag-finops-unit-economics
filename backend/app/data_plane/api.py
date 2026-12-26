"""Data plane API: metered questions, usage telemetry ingestion, corpus ingestion and tenant usage views.

Every question first asks the control plane for a budget decision (fail closed), then runs the LangGraph
workflow. Run: uvicorn app.data_plane.api:app --port 8000
Docs: http://localhost:8000/docs (Swagger)   http://localhost:8000/redoc
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agents import ingestion_agent, telemetry_agent
from app.agents.budget_gate_agent import BudgetClient
from app.audit.store import AuditStore
from app.config import load_settings
from app.control_plane.api import PLATFORM_ROLES, current_claims
from app.data_plane.retriever import PgRetriever
from app.data_plane.seed import seed
from app.db import queries
from app.feature_flags import load_flags
from app.llm.answerer import build_answerer
from app.llm.embeddings import build_embedder
from app.models import (
    CostLineOut,
    QueryRequest,
    QueryResponse,
    TelemetryBatch,
    TelemetryResponse,
)
from app.runtime import Deps
from app.workflows.query_graph import build_query_graph, new_state

TAGS = [
    {"name": "query", "description": "Metered, tenant-scoped questions with a budget gate and grounding verification."},
    {"name": "telemetry", "description": "Usage telemetry from gateways. Duplicates and conflicts never double-count."},
    {"name": "ingestion", "description": "Chunk, embed and store a tenant's corpus. Metered as one ingestion record."},
    {"name": "usage", "description": "Recent usage records for the caller's tenant."},
    {"name": "health", "description": "Liveness."},
]

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    flags = load_flags()
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=10, open=True, timeout=30,
                          kwargs={"row_factory": dict_row})
    embedder = build_embedder(settings, flags)
    deps = Deps(
        settings=settings,
        flags=flags,
        pool=pool,
        embedder=embedder,
        answerer=build_answerer(flags),
        retriever=PgRetriever(pool),
        budget_client=BudgetClient(settings.control_plane_url, settings.service_secret,
                                   settings.control_plane_timeout_seconds),
        audit=AuditStore(pool),
    )
    app.state.settings = settings
    app.state.pool = pool
    app.state.deps = deps
    app.state.graph = build_query_graph(deps)
    if settings.seed_on_start:
        app.state.seed_report = seed(pool, settings, embedder)
    yield
    pool.close()


app = FastAPI(
    title="RAG FinOps - Data Plane",
    version="1.0.0",
    summary="Metered questions, usage telemetry, corpus ingestion and tenant usage (Chapter 98).",
    description=(
        "Each question is priced and budget-gated before retrieval. The budget gate can only choose the generator "
        "model (approved, index-compatible routes). Access checks and grounding verification always run. Every "
        "request writes a usage row with cost lines and an audit row, including refused and blocked requests."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)


def _deps(request: Request) -> Deps:
    return request.app.state.deps


@app.get("/health", tags=["health"], summary="Liveness probe")
def health() -> dict:
    return {"status": "ok", "service": "data-plane"}


@app.post(
    "/v1/query",
    tags=["query"],
    response_model=QueryResponse,
    summary="Ask a metered, tenant-scoped question",
    description=(
        "Returns 200 for grounded and refused answers. Returns 402 when the budget requires approval, 429 when the "
        "tenant hit its per-minute rate limit, 202 when the budget queues the call (not executed), 403 when the "
        "tenant is suspended or the role may not ask questions, and 503 when the control plane cannot decide "
        "(fail closed)."
    ),
    responses={
        200: {"description": "Grounded answer, or refused_ungrounded with no answer"},
        202: {"description": "Queued by the budget action. Not executed in this build."},
        401: {"description": "Missing or invalid bearer token"},
        402: {"description": "Budget exhausted. Finance approval required."},
        403: {"description": "Tenant suspended or role not permitted"},
        429: {"description": "Rate limit reached for the tenant"},
        503: {"description": "Budget decision unavailable (fail closed)"},
    },
)
async def query(body: QueryRequest, request: Request, claims: dict = Depends(current_claims)) -> JSONResponse:
    state = new_state(f"req-{uuid.uuid4().hex[:12]}", claims, body.question, body.product_id, body.workflow_id,
                      body.top_k)
    result = await request.app.state.graph.ainvoke(state)
    budget = result.get("budget")
    attribution = result.get("attribution") or {}
    response = QueryResponse(
        request_id=result["request_id"],
        outcome=result.get("outcome", "denied"),
        grounded=bool(result.get("grounded", False)),
        answer=result.get("answer"),
        citations=result.get("citations", []),
        model_id=result.get("model_id"),
        input_tokens=result.get("input_tokens", 0),
        output_tokens=result.get("output_tokens", 0),
        attribution_status=attribution.get("attribution_status", "partial"),
        budget=None if budget is None else {
            "state": budget["state"], "action": budget["action"], "route_model": budget.get("route_model"),
            "budget": budget["budget"], "actual": budget["actual"], "forecast": budget["forecast"],
            "threshold": budget["threshold"], "policy_version": budget["policy_version"],
            "rate_card_version": budget.get("rate_card_version"), "reason": budget["reason"],
        },
        reason=result.get("reason", ""),
        total_cost=result.get("total_cost", "0.000000"),
        cost_lines=[CostLineOut(**line) for line in result.get("cost_lines", [])],
        usage_id=result.get("usage_id", ""),
    )
    return JSONResponse(status_code=result.get("http_status", 200), content=response.model_dump())


@app.post(
    "/v1/telemetry/usage",
    tags=["telemetry"],
    response_model=TelemetryResponse,
    summary="Ingest a batch of usage records",
    description=(
        "Tenant tokens may report only their own tenant (other tenants are rejected per record). Platform engineers "
        "may report for any tenant. A record without a tenant is unattributed. Re-sending the same record is a "
        "duplicate and writes no cost lines. The same request id with different content is a conflict."
    ),
    responses={401: {"description": "Missing or invalid bearer token"},
               403: {"description": "Role may not report usage"}},
)
def telemetry(body: TelemetryBatch, request: Request, claims: dict = Depends(current_claims)) -> dict:
    roles = set(claims.get("roles", []))
    if not (roles & (PLATFORM_ROLES | {"tenant_admin"})):
        raise HTTPException(status_code=403, detail="role may not report usage")
    records = [r.model_dump() for r in body.records]
    return telemetry_agent.ingest(request.app.state.pool, claims["sub"], roles, claims.get("tenant_id", ""),
                                  records, _policy_version(request))


@app.post(
    "/v1/ingest",
    tags=["ingestion"],
    summary="Chunk, embed and store the corpus for a tenant (metered)",
    description="Platform engineers ingest every tenant. Tenant admins ingest only their own tenant.",
    responses={403: {"description": "Role may not ingest this tenant"}},
)
def ingest(request: Request, claims: dict = Depends(current_claims)) -> dict:
    deps = _deps(request)
    roles = set(claims.get("roles", []))
    corpus = ingestion_agent.load_corpus(deps.settings.corpus_path)
    if "platform_engineer" in roles and claims.get("tenant_id") == "platform":
        tenants = sorted({d["tenant_id"] for d in corpus})
    elif "tenant_admin" in roles:
        tenants = [claims["tenant_id"]]
    else:
        raise HTTPException(status_code=403, detail="role may not ingest corpora")
    runs = [ingestion_agent.ingest_tenant(request.app.state.pool, deps.embedder, corpus, t, claims["sub"],
                                          _policy_version(request), deps.settings.embedding_model_id)
            for t in tenants]
    return {"runs": runs}


def _policy_version(request: Request) -> str | None:
    with request.app.state.pool.connection() as conn:
        row = queries.active_policy(conn)
    return row["version"] if row else None


@app.get(
    "/v1/usage/recent",
    tags=["usage"],
    summary="Recent usage records for the caller's tenant",
    responses={403: {"description": "Platform users see usage through the control plane dashboards"}},
)
def recent_usage(request: Request, claims: dict = Depends(current_claims)) -> dict:
    if claims.get("tenant_id") == "platform":
        raise HTTPException(status_code=403, detail="platform users read usage from the control plane")
    with request.app.state.pool.connection() as conn:
        rows = queries.get_usage_for_tenant(conn, claims["tenant_id"])
    return {"tenant_id": claims["tenant_id"], "records": rows}


@app.get("/v1/corpus/status", tags=["ingestion"], summary="Documents and chunks per tenant")
def corpus_status(request: Request, _: dict = Depends(current_claims)) -> dict:
    with request.app.state.pool.connection() as conn:
        rows = conn.execute(
            """SELECT d.tenant_id, COUNT(DISTINCT d.doc_id) AS documents, COUNT(c.id) AS chunks
               FROM data.documents d LEFT JOIN data.chunks c ON c.doc_id = d.doc_id
               GROUP BY d.tenant_id ORDER BY d.tenant_id"""
        ).fetchall()
    return {"tenants": [dict(r) for r in rows]}

