"""Attribution: decide which tenant, product and workflow a usage record belongs to, then build its charge.

Rules (PRD section 7 and requirement 9):
  * The tenant comes from the verified token or from a trusted platform gateway, never from a free-text tag.
  * A product or workflow tag that does not belong to the tenant is replaced by UNATTRIBUTED and the
    record is marked tag_rejected. A tenant cannot claim another tenant's product.
  * Missing tags give status "partial" (tenant known, product or workflow not). Unknown tenants give
    status "unattributed". Nothing is dropped; every record is either attributed or explicitly marked.

Attribution status values: attributed | partial | tag_rejected | unattributed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from app.finops.rates import price_usage

UNATTRIBUTED = "unattributed"
STATUS_RANK = {"attributed": 0, "partial": 1, "tag_rejected": 2, "unattributed": 3}

OUTCOMES = {
    "grounded",
    "refused_ungrounded",
    "denied",
    "blocked_tenant",
    "approval_required",
    "rate_limited",
    "queued",
    "budget_unavailable",
    "ingested",
}

USAGE_INT_FIELDS = (
    "input_tokens", "output_tokens", "embedding_units", "rerank_units", "retrieval_count",
    "ingested_chunks", "network_bytes", "duration_ms",
)


def resolve_attribution(
    *,
    tenant_id: str | None,
    product_id: str | None,
    workflow_id: str | None,
    registry: dict[str, Any],
) -> dict[str, str]:
    """Return {tenant_id, product_id, workflow_id, attribution_status} for one record.

    registry = {"tenants": {id: {...}}, "products": {id: {"tenant_id": str, "workflows": [str]}}}
    """
    tenants = registry["tenants"]
    products = registry["products"]
    if not tenant_id or tenant_id not in tenants:
        return {"tenant_id": UNATTRIBUTED, "product_id": UNATTRIBUTED, "workflow_id": UNATTRIBUTED,
                "attribution_status": "unattributed"}

    status = "attributed"
    product = UNATTRIBUTED
    workflow = UNATTRIBUTED
    if not product_id:
        status = "partial"
    else:
        entry = products.get(product_id)
        if entry is not None and entry["tenant_id"] == tenant_id:
            product = product_id
        else:
            status = "tag_rejected"

    if product != UNATTRIBUTED:
        valid_workflows = products[product]["workflows"]
        if not workflow_id:
            status = "partial" if status == "attributed" else status
        elif workflow_id in valid_workflows:
            workflow = workflow_id
        else:
            status = "tag_rejected"
    else:
        status = status if status == "tag_rejected" else "partial"
    return {"tenant_id": tenant_id, "product_id": product, "workflow_id": workflow,
            "attribution_status": status}


def worst_status(a: str, b: str) -> str:
    return a if STATUS_RANK[a] >= STATUS_RANK[b] else b


def fingerprint(record: dict[str, Any]) -> str:
    """Stable hash of the business content of a record. Used to tell a true duplicate from a conflict."""
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def usage_id_for(tenant_id: str, request_id: str) -> str:
    return hashlib.sha256(f"{tenant_id}|{request_id}".encode("utf-8")).hexdigest()[:32]


def build_charge(record: dict[str, Any], card: dict[str, Any], policy_version: str | None) -> dict[str, Any]:
    """Return {'usage': {...}, 'lines': [...]} for an attributed record. Raises UnknownRateError if unpriced."""
    if record["outcome"] not in OUTCOMES:
        raise ValueError(f"unknown outcome '{record['outcome']}'")
    occurred: datetime = record["occurred_at"]
    usage = {
        "usage_id": usage_id_for(record["tenant_id"], record["request_id"]),
        "request_id": record["request_id"],
        "tenant_id": record["tenant_id"],
        "product_id": record["product_id"],
        "workflow_id": record["workflow_id"],
        "user_id": record.get("user_id") or "system",
        "model_id": record["model_id"],
        "embedding_model": record["embedding_model"],
        "index_name": record.get("index_name") or "",
        "storage_units": str(record.get("storage_units", 0)),
        "outcome": record["outcome"],
        "attribution_status": record["attribution_status"],
        "billing_period": occurred.strftime("%Y-%m"),
        "occurred_at": occurred,
        "rate_version": card["version"],
        "policy_version": policy_version,
        "fingerprint": fingerprint({k: record.get(k) for k in sorted(record) if k != "occurred_at"}),
    }
    for field in USAGE_INT_FIELDS:
        usage[field] = int(record.get(field, 0) or 0)
    if any(usage[f] < 0 for f in USAGE_INT_FIELDS):
        raise ValueError("usage quantities must not be negative")
    lines = price_usage({**usage, "storage_units": record.get("storage_units", 0)}, card)
    for line in lines:
        line.update({
            "usage_id": usage["usage_id"],
            "tenant_id": usage["tenant_id"],
            "product_id": usage["product_id"],
            "workflow_id": usage["workflow_id"],
            "billing_period": usage["billing_period"],
            "source": "usage",
        })
    return {"usage": usage, "lines": lines}
