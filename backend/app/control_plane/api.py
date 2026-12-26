"""Control plane API: budgets, rate cards, policies, routes, forecasts, reconciliation, allocation,
chargeback and the budget decision that data-plane services call before every question.

It never answers questions and never stores document text. Run: uvicorn app.control_plane.api:app --port 8001
Docs: http://localhost:8001/docs (Swagger)   http://localhost:8001/redoc
"""

from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.responses import PlainTextResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agents import (
    allocation_agent,
    budget_agent,
    chargeback_agent,
    dashboard_agent,
    enforcement_agent,
    forecast_agent,
    rate_card_agent,
    reconciliation_agent,
    routing_agent,
)
from app.audit.store import AuditStore
from app.config import load_settings
from app.control_plane.bootstrap import bootstrap
from app.control_plane.identity import load_identities, token_for
from app.db import queries
from app.feature_flags import load_flags
from app.finops.budget import PolicyError, validate_policy
from app.finops.money import MoneyError, to_decimal
from app.finops.rates import RateCardError
from app.models import (
    ApprovalIn,
    BudgetDecisionOut,
    BudgetDecisionRequest,
    BudgetIn,
    LoginRequest,
    PolicyIn,
    RateCardIn,
    ReconcileIn,
    RouteIn,
    TokenResponse,
)
from app.security.tokens import TokenError, verify_token

SERVICE_IDENTITY = "control-plane"
PLATFORM_ROLES = {"finops_analyst", "finance_controller", "auditor", "security_owner", "platform_engineer"}
PERIOD_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"

TAGS = [
    {"name": "auth", "description": "Demo identity login (synthetic users, no password). Replace with OIDC in production."},
    {"name": "registry", "description": "Synthetic tenants and their products and workflows."},
    {"name": "rate-cards", "description": "Versioned unit prices. Records are priced with the card active when they are metered."},
    {"name": "policies", "description": "Versioned budget policies. Every enforcement decision records the version it used."},
    {"name": "budgets", "description": "Per-tenant, per-period budgets, state, forecast and approved overruns."},
    {"name": "decisions", "description": "Budget decisions requested by the data plane (service token required)."},
    {"name": "routes", "description": "Lower-cost model routes. Only approved and index-compatible routes are used."},
    {"name": "forecast", "description": "Run-rate forecast and variance to budget per tenant."},
    {"name": "reconciliation", "description": "Ledger to provider invoice reconciliation with a declared tolerance."},
    {"name": "allocation", "description": "Spread the shared platform pool across tenants by request share."},
    {"name": "chargeback", "description": "Period chargeback export (CSV) for finance."},
    {"name": "dashboards", "description": "Unit economics: cost per request, per user and per successful grounded answer."},
    {"name": "audit", "description": "Read-only, append-only audit trail."},
    {"name": "health", "description": "Liveness."},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=10, open=True, timeout=30,
                          kwargs={"row_factory": dict_row})
    app.state.settings = settings
    app.state.flags = load_flags()
    app.state.pool = pool
    app.state.audit = AuditStore(pool)
    app.state.identities = load_identities(settings.identity_fixture_path)
    bootstrap(pool, settings, app.state.audit)
    yield
    pool.close()


app = FastAPI(
    title="RAG FinOps - Control Plane",
    version="1.0.0",
    summary="Budgets, rate cards, policies, routes, forecasts, reconciliation, allocation and chargeback (Chapter 98).",
    description=(
        "The control plane decides budget actions and owns the cost books. It never retrieves documents or "
        "generates answers. Every charge, decision and approval is written to an append-only audit trail with the "
        "policy version and the reason. All money is decimal. Data is synthetic."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)


# ----- auth dependencies -------------------------------------------------
def current_claims(request: Request, authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    try:
        return verify_token(authorization[len("Bearer "):], request.app.state.settings.identity_secret)
    except TokenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def require_any(*roles: str):
    def dependency(claims: dict = Depends(current_claims)) -> dict:
        if not roles or set(roles) & set(claims.get("roles", [])):
            return claims
        raise HTTPException(status_code=403, detail=f"one of {list(roles)} is required")

    return dependency


def _tenant_scope(claims: dict, tenant_id: str | None) -> str | None:
    """Platform roles may view any tenant. Tenant admins may view only their own tenant."""
    roles = set(claims.get("roles", []))
    if roles & PLATFORM_ROLES:
        return tenant_id
    if "tenant_admin" in roles:
        if tenant_id and tenant_id != claims.get("tenant_id"):
            raise HTTPException(status_code=403, detail="tenant admins may only view their own tenant")
        return claims.get("tenant_id")
    raise HTTPException(status_code=403, detail="no permission to view tenant data")


def _as_of(value: str | None) -> date:
    if value is None:
        return datetime.now(timezone.utc).date()
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="as_of must be an ISO date") from exc


def _money(value: str, name: str) -> Decimal:
    try:
        return to_decimal(value)
    except MoneyError as exc:
        raise HTTPException(status_code=422, detail=f"{name}: {exc}") from exc


def _pool(request: Request) -> ConnectionPool:
    return request.app.state.pool


# ----- health and auth ---------------------------------------------------
@app.get("/health", tags=["health"], summary="Liveness probe")
def health() -> dict:
    return {"status": "ok", "service": SERVICE_IDENTITY}


@app.post("/v1/auth/login", tags=["auth"], response_model=TokenResponse, summary="Sign in as a synthetic user",
          responses={403: {"description": "Demo identities are disabled"}, 404: {"description": "Unknown user"}})
def login(body: LoginRequest, request: Request) -> TokenResponse:
    settings = request.app.state.settings
    if not settings.demo_identity_enabled:
        raise HTTPException(status_code=403, detail="demo identities are disabled")
    identity = request.app.state.identities.get(body.user_id)
    if identity is None:
        raise HTTPException(status_code=404, detail="unknown demo user")
    return TokenResponse(access_token=token_for(identity, settings.identity_secret), expires_in=3600,
                         sub=identity["user_id"], name=identity["name"], tenant_id=identity["tenant_id"],
                         roles=identity["roles"])


# ----- registry ----------------------------------------------------------
@app.get("/v1/tenants", tags=["registry"], summary="List tenants with their products and workflows",
         responses={401: {"description": "Missing or invalid token"}})
def list_tenants(request: Request, claims: dict = Depends(current_claims)) -> dict:
    with _pool(request).connection() as conn:
        registry = queries.load_registry(conn)
        tenants = [dict(r) for r in conn.execute("SELECT * FROM finops.tenants ORDER BY tenant_id").fetchall()]
    return {"tenants": tenants, "products": registry["products"]}


# ----- rate cards --------------------------------------------------------
@app.get("/v1/rate-cards", tags=["rate-cards"], summary="List rate card versions")
def list_rate_cards(request: Request, _: dict = Depends(require_any())) -> list[dict]:
    with _pool(request).connection() as conn:
        return rate_card_agent.listing(conn)


@app.get("/v1/rate-cards/active", tags=["rate-cards"], summary="Get the active rate card")
def active_rate_card(request: Request, _: dict = Depends(require_any())) -> dict:
    with _pool(request).connection() as conn:
        card = rate_card_agent.active(conn)
    if card is None:
        raise HTTPException(status_code=404, detail="no active rate card")
    return card


@app.post("/v1/rate-cards", tags=["rate-cards"], status_code=201, summary="Create a rate card version",
          responses={403: {"description": "finance_controller role required"},
                     422: {"description": "Malformed or negative rate, or duplicate version"}})
def create_rate_card(body: RateCardIn, request: Request, claims: dict = Depends(require_any("finance_controller"))) -> dict:
    try:
        with _pool(request).connection() as conn:
            result = rate_card_agent.create(conn, body.content, claims["sub"], body.activate)
            request.app.state.audit.record_on(
                conn, request_id=f"rate-card-{result['version']}", actor=claims["sub"],
                service_identity=SERVICE_IDENTITY, resource=f"rate_card:{result['version']}",
                action="rate_card.created", decision="allow", policy_version=None,
                reason="activated" if body.activate else "draft created",
            )
        return result
    except (RateCardError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ----- policies ----------------------------------------------------------
@app.get("/v1/policies/active", tags=["policies"], summary="Get the active budget policy")
def active_policy(request: Request, _: dict = Depends(require_any())) -> dict:
    with _pool(request).connection() as conn:
        policy = queries.active_policy(conn)
    if policy is None:
        raise HTTPException(status_code=404, detail="no active policy")
    return policy


@app.post("/v1/policies", tags=["policies"], status_code=201, summary="Create a budget policy version",
          responses={403: {"description": "security_owner role required"},
                     422: {"description": "Invalid policy (unknown action, bad ratio, and so on)"}})
def create_policy(body: PolicyIn, request: Request, claims: dict = Depends(require_any("security_owner"))) -> dict:
    try:
        content = validate_policy(body.content)
    except (PolicyError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with _pool(request).connection() as conn:
        if conn.execute("SELECT 1 FROM finops.policies WHERE version = %s", (content["version"],)).fetchone():
            raise HTTPException(status_code=422, detail="policy version already exists")
        queries.insert_policy(conn, content["version"], content, claims["sub"], body.activate)
        request.app.state.audit.record_on(
            conn, request_id=f"policy-{content['version']}", actor=claims["sub"], service_identity=SERVICE_IDENTITY,
            resource=f"policy:{content['version']}", action="policy.created", decision="allow",
            policy_version=content["version"], reason="activated" if body.activate else "draft created",
        )
    return {"version": content["version"], "status": "active" if body.activate else "draft"}


# ----- budgets -----------------------------------------------------------
@app.get("/v1/budgets", tags=["budgets"], summary="List budgets for a period")
def list_budgets(request: Request, period: str = Query(..., pattern=PERIOD_PATTERN, examples=["2026-12"]),
                 claims: dict = Depends(require_any())) -> list[dict]:
    scope = _tenant_scope(claims, None)
    with _pool(request).connection() as conn:
        rows = conn.execute(
            "SELECT tenant_id, period, amount, approved_overrun, currency FROM finops.budgets WHERE period = %s "
            "AND (%s::text IS NULL OR tenant_id = %s) ORDER BY tenant_id",
            (period, scope, scope),
        ).fetchall()
    return [{**dict(r), "amount": str(r["amount"]), "approved_overrun": str(r["approved_overrun"])} for r in rows]


@app.put("/v1/budgets/{tenant_id}/{period}", tags=["budgets"], summary="Set a tenant's budget for a period",
         responses={403: {"description": "finance_controller role required"},
                    404: {"description": "Unknown tenant"}, 422: {"description": "Negative amount"}})
def set_budget(body: BudgetIn, request: Request, tenant_id: str = Path(...),
               period: str = Path(..., pattern=PERIOD_PATTERN),
               claims: dict = Depends(require_any("finance_controller"))) -> dict:
    amount = _money(body.amount, "amount")
    if amount < 0:
        raise HTTPException(status_code=422, detail="amount must not be negative")
    with _pool(request).connection() as conn:
        if queries.get_tenant(conn, tenant_id) is None:
            raise HTTPException(status_code=404, detail="unknown tenant")
        conn.execute(
            """INSERT INTO finops.budgets (tenant_id, period, amount, updated_by) VALUES (%s,%s,%s,%s)
               ON CONFLICT (tenant_id, period) DO UPDATE SET amount = EXCLUDED.amount,
               updated_by = EXCLUDED.updated_by, updated_at = now()""",
            (tenant_id, period, amount, claims["sub"]),
        )
        request.app.state.audit.record_on(
            conn, request_id=f"budget-{tenant_id}-{period}-{datetime.now(timezone.utc).timestamp():.0f}",
            actor=claims["sub"], service_identity=SERVICE_IDENTITY, resource=f"budget:{tenant_id}:{period}",
            action="budget.set", decision="allow", tenant_id=tenant_id, reason=f"amount set to {amount}",
        )
    return {"tenant_id": tenant_id, "period": period, "amount": str(amount)}


@app.get("/v1/budgets/{tenant_id}/{period}/status", tags=["budgets"], summary="Budget state and forecast (read only)",
         responses={404: {"description": "No budget for this tenant and period"}})
def budget_status(request: Request, tenant_id: str = Path(...), period: str = Path(..., pattern=PERIOD_PATTERN),
                  as_of: str | None = Query(None, description="ISO date. Defaults to today."),
                  claims: dict = Depends(require_any())) -> dict:
    _tenant_scope(claims, tenant_id)
    with _pool(request).connection() as conn:
        try:
            return budget_agent.evaluate(conn, tenant_id, period, _as_of(as_of))
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/budgets/{tenant_id}/{period}/approvals", tags=["budgets"], status_code=201,
          summary="Approve extra spend for one period (finance controller)",
          responses={403: {"description": "finance_controller role required"},
                     422: {"description": "Approval exceeds the policy cap"}})
def approve_overrun(body: ApprovalIn, request: Request, tenant_id: str = Path(...),
                    period: str = Path(..., pattern=PERIOD_PATTERN),
                    claims: dict = Depends(require_any("finance_controller"))) -> dict:
    amount = _money(body.amount, "amount")
    if amount <= 0:
        raise HTTPException(status_code=422, detail="amount must be positive")
    with _pool(request).connection() as conn:
        try:
            result = budget_agent.approve_overrun(conn, tenant_id, period, amount, claims["sub"])
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        request.app.state.audit.record_on(
            conn, request_id=f"approval-{tenant_id}-{period}-{amount}", actor=claims["sub"],
            service_identity=SERVICE_IDENTITY, resource=f"budget:{tenant_id}:{period}", action="budget.overrun_approved",
            decision="allow", tenant_id=tenant_id, reason=body.reason, detail={"amount": str(amount), **result},
        )
    return {"tenant_id": tenant_id, "period": period, "added": str(amount), **result}


# ----- budget decisions (service to service) ----------------------------
@app.post("/v1/budget/decisions", tags=["decisions"], response_model=BudgetDecisionOut,
          summary="Budget decision for one request (service token)",
          responses={401: {"description": "Missing or wrong X-Service-Token"}})
def budget_decision(body: BudgetDecisionRequest, request: Request,
                    x_service_token: str | None = Header(default=None)) -> dict:
    expected = request.app.state.settings.service_secret
    if not x_service_token or not hmac.compare_digest(x_service_token, expected):
        raise HTTPException(status_code=401, detail="service token required")
    with _pool(request).connection() as conn:
        return enforcement_agent.decide(
            conn, body.model_dump(), flags=request.app.state.flags, as_of=_as_of(body.as_of),
            actor="data-plane", service_identity="data-plane",
        )


# ----- routes ------------------------------------------------------------
@app.get("/v1/routes", tags=["routes"], summary="List lower-cost routes and their approval state")
def list_routes(request: Request, _: dict = Depends(require_any())) -> list[dict]:
    with _pool(request).connection() as conn:
        return routing_agent.list_routes(conn)


@app.put("/v1/routes", tags=["routes"], summary="Create or update a route (security owner approves)",
         responses={403: {"description": "security_owner role required"}})
def put_route(body: RouteIn, request: Request, claims: dict = Depends(require_any("security_owner"))) -> dict:
    with _pool(request).connection() as conn:
        routing_agent.upsert_route(conn, body.model_dump(), claims["sub"])
        request.app.state.audit.record_on(
            conn, request_id=f"route-{body.primary_model}-{body.fallback_model}", actor=claims["sub"],
            service_identity=SERVICE_IDENTITY, resource=f"route:{body.primary_model}->{body.fallback_model}",
            action="route.updated", decision="allow" if body.approved else "deny",
            reason=f"approved={body.approved}; index={body.index_name}; embedding={body.embedding_model}",
        )
    return body.model_dump()


# ----- forecast, reconciliation, allocation, chargeback -----------------
@app.get("/v1/forecast/{period}", tags=["forecast"], summary="Run-rate forecast and variance per tenant")
def forecast(request: Request, period: str = Path(..., pattern=PERIOD_PATTERN),
             as_of: str | None = Query(None), _: dict = Depends(require_any("finops_analyst", "finance_controller", "auditor"))) -> list[dict]:
    with _pool(request).connection() as conn:
        return forecast_agent.report(conn, period, _as_of(as_of))


@app.get("/v1/provider-invoices/{period}", tags=["reconciliation"], summary="Stored provider invoice lines for a period")
def provider_invoice(request: Request, period: str = Path(..., pattern=PERIOD_PATTERN),
                     _: dict = Depends(require_any("finance_controller", "finops_analyst", "auditor"))) -> dict:
    with _pool(request).connection() as conn:
        lines = reconciliation_agent.stored_invoice(conn, period)
    return {"period": period, "lines": lines}


@app.post("/v1/reconciliations/{period}", tags=["reconciliation"], summary="Reconcile the ledger to provider billing",
          responses={403: {"description": "finance_controller role required"}})
def reconcile(body: ReconcileIn, request: Request, period: str = Path(..., pattern=PERIOD_PATTERN),
              claims: dict = Depends(require_any("finance_controller"))) -> dict:
    lines = [line.model_dump() for line in body.lines] if body.lines is not None else None
    with _pool(request).connection() as conn:
        result = reconciliation_agent.run(conn, period, lines, body.usage_missing_cost)
        request.app.state.audit.record_on(
            conn, request_id=f"reconcile-{period}-{datetime.now(timezone.utc).timestamp():.0f}",
            actor=claims["sub"], service_identity=SERVICE_IDENTITY, resource=f"reconciliation:{period}",
            action="reconciliation.run", decision="allow" if result["status"] == "pass" else "deny",
            reason=f"status={result['status']}; duplicates={len(result['duplicate_invoice_lines'])}",
        )
    return result


@app.post("/v1/shared-costs/{period}/allocations", tags=["allocation"], summary="Allocate the shared pool by request share",
          responses={404: {"description": "No shared pool for this period"}})
def allocate(request: Request, period: str = Path(..., pattern=PERIOD_PATTERN),
             claims: dict = Depends(require_any("finops_analyst"))) -> dict:
    with _pool(request).connection() as conn:
        try:
            result = allocation_agent.run(conn, period)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        request.app.state.audit.record_on(
            conn, request_id=f"allocation-{period}", actor=claims["sub"], service_identity=SERVICE_IDENTITY,
            resource=f"shared_pool:{period}", action="allocation.run", decision="allow",
            reason=f"allocated {result['allocated_total']} of {result['pool']}",
        )
    return result


@app.get("/v1/chargeback/{period}", tags=["chargeback"], summary="Chargeback export for a period (CSV)",
         response_class=PlainTextResponse,
         responses={200: {"content": {"text/csv": {}}, "description": "CSV export"}})
def chargeback(request: Request, period: str = Path(..., pattern=PERIOD_PATTERN),
               tenant_id: str | None = Query(None), claims: dict = Depends(require_any())) -> PlainTextResponse:
    scope = _tenant_scope(claims, tenant_id)
    with _pool(request).connection() as conn:
        body = chargeback_agent.export_csv(conn, period, scope)
    return PlainTextResponse(body, media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=chargeback-{period}.csv"})


# ----- dashboards and audit ---------------------------------------------
@app.get("/v1/dashboard/unit-economics", tags=["dashboards"], summary="Unit economics for a period")
def unit_economics(request: Request, period: str = Query(..., pattern=PERIOD_PATTERN),
                   tenant_id: str | None = Query(None), claims: dict = Depends(require_any())) -> dict:
    scope = _tenant_scope(claims, tenant_id)
    with _pool(request).connection() as conn:
        return dashboard_agent.unit_economics(conn, period, scope)


@app.get("/v1/audit/events", tags=["audit"], summary="Read the append-only audit trail (auditor)",
         responses={403: {"description": "auditor role required"}})
def audit_events(request: Request, limit: int = Query(100, ge=1, le=500), tenant_id: str | None = Query(None),
                 _: dict = Depends(require_any("auditor"))) -> list[dict]:
    return request.app.state.audit.list_events(limit=limit, tenant_id=tenant_id)

