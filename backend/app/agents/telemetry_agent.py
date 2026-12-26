"""Telemetry agent (data plane). Ingests metered events from gateways. Duplicates never double-count.

Tenant tokens may only report usage for their own tenant. Platform engineers may report for any tenant,
and a missing tenant is kept as unattributed.
"""

from __future__ import annotations

from typing import Any

from app.agents import attribution_agent as shared  # noqa: E501
from app.db import queries
from app.finops.attribution import build_charge
from app.finops.ledger import write_charge
from app.finops.rates import validate_rate_card

PLATFORM_ROLES = {"platform_engineer", "finops_analyst", "finance_controller", "security_owner"}


def ingest(pool, audit_actor: str, roles: set[str], token_tenant: str, records: list[dict[str, Any]],
           policy_version: str | None) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    platform = bool(roles & PLATFORM_ROLES) and token_tenant == "platform"
    with pool.connection() as conn:
        registry = queries.load_registry(conn)
        card_row = queries.active_rate_card(conn)
        if card_row is None:
            raise RuntimeError("no active rate card")
        card = validate_rate_card(card_row["content"])
        for rec in records:
            if not platform and rec.get("tenant_id") not in (None, token_tenant):
                results.append({"request_id": rec["request_id"], "status": "rejected", "usage_id": "",
                                "attribution_status": "rejected", "total_cost": "0.000000", "lines": 0,
                                "reason": "tenant token cannot report usage for another tenant"})
                continue
            tenant = rec.get("tenant_id") if platform else token_tenant
            attr = shared.resolve(conn, request_id=rec["request_id"], actor=audit_actor,
                                  service_identity="data-plane", tenant_id=tenant,
                                  product_id=rec.get("product_id"), workflow_id=rec.get("workflow_id"),
                                  registry=registry)
            record = {**rec, **attr, "attribution_status": attr["attribution_status"]}
            plan = build_charge(record, card, policy_version)
            outcome = write_charge(conn, plan, actor=audit_actor, service_identity="data-plane",
                                   policy_version=policy_version)
            results.append({"request_id": rec["request_id"], "status": outcome["status"],
                            "usage_id": outcome["usage_id"], "attribution_status": attr["attribution_status"],
                            "total_cost": outcome["total_cost"], "lines": outcome["lines"]})
    return {
        "recorded": sum(1 for r in results if r["status"] == "recorded"),
        "duplicates": sum(1 for r in results if r["status"] == "duplicate"),
        "conflicts": sum(1 for r in results if r["status"] == "conflict"),
        "rejected": sum(1 for r in results if r["status"] == "rejected"),
        "results": results,
    }
