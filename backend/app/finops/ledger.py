"""Cost ledger writes. One usage record, its cost lines and its audit row commit in ONE transaction.

Idempotency: the unique key is (tenant_id, request_id). A second write with the same key is a
"duplicate" when the business content matches (fingerprint), and a "conflict" when it does not. Neither
writes cost lines, so duplicate telemetry cannot double-count spend. Conflicts are audited for review.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.audit.store import AuditStore
from app.finops.money import ZERO, to_decimal

USAGE_COLUMNS = (
    "usage_id", "request_id", "tenant_id", "product_id", "workflow_id", "user_id", "model_id",
    "embedding_model", "index_name", "input_tokens", "output_tokens", "embedding_units", "rerank_units",
    "retrieval_count", "storage_units", "ingested_chunks", "network_bytes", "duration_ms", "outcome",
    "attribution_status", "billing_period", "occurred_at", "rate_version", "policy_version", "fingerprint",
)
LINE_COLUMNS = (
    "usage_id", "source", "tenant_id", "product_id", "workflow_id", "billing_period", "resource_type",
    "quantity", "unit_rate", "cost", "currency", "cost_type", "allocation_method", "rate_version",
)


def write_charge(conn, plan: dict[str, Any], *, actor: str, service_identity: str,
                 policy_version: str | None) -> dict[str, Any]:
    usage = plan["usage"]
    usage_cols = ", ".join(USAGE_COLUMNS)
    usage_marks = ", ".join(f"%({c})s" for c in USAGE_COLUMNS)
    with conn.transaction():
        row = conn.execute(
            f"INSERT INTO finops.usage_records ({usage_cols}) VALUES ({usage_marks}) "
            "ON CONFLICT (tenant_id, request_id) DO NOTHING RETURNING usage_id",
            {c: usage[c] for c in USAGE_COLUMNS},
        ).fetchone()
        if row is None:
            existing = conn.execute(
                "SELECT usage_id, fingerprint FROM finops.usage_records WHERE tenant_id = %s AND request_id = %s",
                (usage["tenant_id"], usage["request_id"]),
            ).fetchone()
            status = "duplicate" if existing["fingerprint"] == usage["fingerprint"] else "conflict"
            AuditStore.record_on(
                conn, request_id=usage["request_id"], actor=actor, service_identity=service_identity,
                resource=f"usage:{existing['usage_id']}", action=f"usage.{status}", decision="deny",
                tenant_id=usage["tenant_id"], policy_version=policy_version,
                reason="telemetry already recorded; no cost lines written",
            )
            return {"status": status, "usage_id": existing["usage_id"], "total_cost": "0.000000", "lines": 0}

        line_cols = ", ".join(LINE_COLUMNS)
        line_marks = ", ".join(f"%({c})s" for c in LINE_COLUMNS)
        total = ZERO
        for line in plan["lines"]:
            params = {c: line[c] for c in LINE_COLUMNS}
            conn.execute(f"INSERT INTO finops.cost_lines ({line_cols}) VALUES ({line_marks})", params)
            total += to_decimal(line["cost"])
        AuditStore.record_on(
            conn, request_id=usage["request_id"], actor=actor, service_identity=service_identity,
            resource=f"usage:{usage['usage_id']}", action="usage.charged", decision="allow",
            tenant_id=usage["tenant_id"], policy_version=policy_version,
            reason=f"{len(plan['lines'])} cost lines at rate {usage['rate_version']}",
            detail={"total_cost": str(total), "attribution_status": usage["attribution_status"],
                    "outcome": usage["outcome"], "billing_period": usage["billing_period"]},
        )
    return {"status": "recorded", "usage_id": usage["usage_id"], "total_cost": str(total),
            "lines": len(plan["lines"])}


def cost_total(lines: list[dict[str, Any]]) -> Decimal:
    return sum((to_decimal(line["cost"]) for line in lines), ZERO)
