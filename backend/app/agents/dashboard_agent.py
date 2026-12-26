"""Dashboard agent (FinOps analyst, finance controller, auditor, tenant admin for own tenant).

Unit economics, not just cost per token: cost per request, per user, per tenant, and per successful grounded
answer. Also the attribution completeness and the share of direct, allocated and estimated cost.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.db import queries
from app.finops.money import cents, ledger


def _ratio(numerator: Decimal, denominator: int) -> str:
    if denominator <= 0:
        return "0.000000"
    return str(ledger(numerator / Decimal(denominator)))


def unit_economics(conn, period: str, tenant_id: str | None = None) -> dict[str, Any]:
    facts = queries.dashboard_facts(conn, period, tenant_id)
    usage = facts["usage"]
    cost = facts["cost"]
    total = cost["total"]
    requests = int(usage["requests"])
    grounded = int(usage["grounded"])
    users = int(usage["users"])
    attributed = int(usage["attributed"])
    completeness = _ratio(Decimal(attributed) * Decimal(100), int(usage["requests"]))
    return {
        "period": period,
        "scope": tenant_id or "all tenants",
        "totals": {
            "cost": str(cents(total)),
            "cost_unrounded": str(ledger(total)),
            "requests": requests,
            "grounded_answers": grounded,
            "refused_answers": int(usage["refused"]),
            "blocked_requests": int(usage["blocked"]),
            "distinct_users": users,
        },
        "unit_economics": {
            "cost_per_request": _ratio(total, requests),
            "cost_per_user": _ratio(total, users),
            "cost_per_successful_grounded_answer": _ratio(total, grounded),
        },
        "cost_types": {
            "direct_measured": str(ledger(cost["measured"])),
            "allocated_shared": str(ledger(cost["allocated"])),
            "estimated": str(ledger(cost["estimated"])),
        },
        "attribution": {
            "attributed_requests": attributed,
            "not_fully_attributed_requests": int(usage["not_attributed"]),
            "attribution_completeness_percent": completeness,
        },
        "per_product": [{"product_id": p["product_id"], "cost": str(ledger(p["cost"]))} for p in facts["per_product"]],
        "per_day": facts["per_day"],
    }
