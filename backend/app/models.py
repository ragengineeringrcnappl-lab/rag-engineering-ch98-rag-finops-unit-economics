"""Pydantic contracts for both services. Money fields are strings on the wire (Decimal, never float)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Money = str  # decimal string such as "0.001500"

Outcome = Literal[
    "grounded", "refused_ungrounded", "denied", "blocked_tenant", "approval_required",
    "rate_limited", "queued", "budget_unavailable", "ingested",
]


class LoginRequest(BaseModel):
    user_id: str = Field(..., examples=["ten-acme-admin"], description="Synthetic demo identity.")


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    sub: str
    name: str
    tenant_id: str
    roles: list[str]


class UsageRecordIn(BaseModel):
    """One metered event. tenant_id is honoured only for platform gateways; tenant tokens must match it."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(..., min_length=1, max_length=120, examples=["req-tel-0001"])
    tenant_id: str | None = Field(None, examples=["tn-acme"], description="Missing means unattributed.")
    product_id: str | None = Field(None, examples=["prod-insights"])
    workflow_id: str | None = Field(None, examples=["wf-qa"])
    user_id: str | None = Field(None, examples=["ten-acme-admin"])
    model_id: str = Field("gpt-4o-mini", examples=["gpt-4o"])
    embedding_model: str = Field("local-hash-1536", examples=["local-hash-1536"])
    index_name: str = Field("kb-main", examples=["kb-main"])
    input_tokens: int = Field(0, ge=0)
    output_tokens: int = Field(0, ge=0)
    embedding_units: int = Field(0, ge=0, description="Tokens embedded.")
    rerank_units: int = Field(0, ge=0, description="Candidates scored by a reranker.")
    retrieval_count: int = Field(0, ge=0, description="Vector searches.")
    storage_units: Money = Field("0", description="Thousand chunk-months stored (allocated share).")
    ingested_chunks: int = Field(0, ge=0)
    network_bytes: int = Field(0, ge=0)
    duration_ms: int = Field(0, ge=0)
    outcome: Outcome = Field("grounded")
    occurred_at: datetime = Field(..., examples=["2026-12-03T10:15:00+00:00"])


class TelemetryBatch(BaseModel):
    records: list[UsageRecordIn] = Field(..., min_length=1, max_length=500)


class ChargeResult(BaseModel):
    request_id: str
    status: Literal["recorded", "duplicate", "conflict", "rejected"]
    usage_id: str
    attribution_status: str
    total_cost: Money
    lines: int
    reason: str | None = None


class TelemetryResponse(BaseModel):
    recorded: int
    duplicates: int
    conflicts: int
    rejected: int
    results: list[ChargeResult]


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=500, examples=["What is the refund window for annual plans?"])
    product_id: str | None = Field(None, examples=["prod-insights"])
    workflow_id: str | None = Field(None, examples=["wf-qa"])
    top_k: int = Field(3, ge=1, le=5)


class CostLineOut(BaseModel):
    resource_type: str
    quantity: str
    unit_rate: str
    cost: str
    cost_type: str
    allocation_method: str


class BudgetOut(BaseModel):
    state: Literal["ok", "warn", "exhausted"]
    action: str
    route_model: str | None
    budget: Money
    actual: Money
    forecast: Money
    threshold: Money
    policy_version: str
    rate_card_version: str | None
    reason: str


class Citation(BaseModel):
    number: int
    doc_id: str
    title: str


class QueryResponse(BaseModel):
    request_id: str
    outcome: Outcome
    grounded: bool
    answer: str | None
    citations: list[Citation]
    model_id: str | None
    input_tokens: int
    output_tokens: int
    attribution_status: str
    budget: BudgetOut | None
    reason: str
    total_cost: Money
    cost_lines: list[CostLineOut]
    usage_id: str


class BudgetDecisionRequest(BaseModel):
    request_id: str
    tenant_id: str
    product_id: str | None = None
    workflow_id: str | None = None
    model_id: str
    embedding_model: str
    index_name: str
    as_of: str | None = Field(None, description="ISO date. Defaults to today. Lets evaluations replay a period.")


class BudgetDecisionOut(BaseModel):
    tenant_id: str
    tenant_status: Literal["active", "suspended"]
    period: str
    budget: Money
    approved_overrun: Money
    actual: Money
    forecast: Money
    threshold: Money
    state: Literal["ok", "warn", "exhausted"]
    action: Literal["allow", "warn", "route_lower_cost", "rate_limit", "queue", "require_approval", "deny"]
    route_model: str | None
    policy_version: str
    rate_card_version: str
    reason: str
    requests_last_minute: int
    rate_limit_per_minute: int


class RateCardIn(BaseModel):
    content: dict[str, Any] = Field(..., description="Rate card document. See data/fixtures/rate_card_v1.json.")
    activate: bool = Field(False, description="Make this the active card for records ingested from now on.")


class BudgetIn(BaseModel):
    amount: Money = Field(..., examples=["0.50"])


class ApprovalIn(BaseModel):
    amount: Money = Field(..., examples=["0.10"], description="Extra spend allowed this period.")
    reason: str = Field(..., min_length=5, max_length=300)


class PolicyIn(BaseModel):
    content: dict[str, Any]
    activate: bool = False


class RouteIn(BaseModel):
    primary_model: str
    fallback_model: str
    embedding_model: str
    index_name: str
    approved: bool = False


class InvoiceLineIn(BaseModel):
    line_id: str
    resource_type: str
    billed_amount: Money
    currency: str = "USD"


class ReconcileIn(BaseModel):
    lines: list[InvoiceLineIn] | None = Field(None, description="Omit to reconcile the stored invoice.")
    usage_missing_cost: int = Field(0, ge=0, description="Billable usage records with no cost lines, if known.")


class InvoiceIn(BaseModel):
    lines: list[InvoiceLineIn]
