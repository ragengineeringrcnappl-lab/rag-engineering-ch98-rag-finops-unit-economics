"""Metering agent (data plane). Writes this request's usage record and its cost lines in one transaction.

Runs for every request, including refused ones, so every request leaves a usage row. Refused requests
only carry duration and their own tags, so they cost little but are still visible.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from app.finops.attribution import build_charge
from app.finops.ledger import write_charge
from app.db import queries


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    duration_ms = int((time.perf_counter() - state["started"]) * 1000)
    attribution = state.get("attribution") or {"tenant_id": state["tenant_id"], "product_id": "unattributed",
                                               "workflow_id": "unattributed", "attribution_status": "partial"}
    record = {
        "request_id": state["request_id"],
        "tenant_id": attribution["tenant_id"],
        "product_id": attribution["product_id"],
        "workflow_id": attribution["workflow_id"],
        "attribution_status": attribution["attribution_status"],
        "user_id": state.get("user_id"),
        "model_id": state.get("model_id") or deps.settings.primary_model,
        "embedding_model": deps.settings.embedding_model_id,
        "index_name": deps.settings.index_name,
        "input_tokens": state.get("input_tokens", 0),
        "output_tokens": state.get("output_tokens", 0),
        "embedding_units": state.get("embedding_units", 0),
        "rerank_units": state.get("rerank_units", 0),
        "retrieval_count": state.get("retrieval_count", 0),
        "storage_units": 0,
        "ingested_chunks": 0,
        "network_bytes": len((state.get("answer") or "").encode("utf-8")) + 512,
        "duration_ms": duration_ms,
        "outcome": state.get("outcome", "denied"),
        "occurred_at": datetime.now(timezone.utc),
    }
    with deps.pool.connection() as conn:
        card = queries.active_rate_card(conn)
        if card is None:
            raise RuntimeError("no active rate card; cannot meter the request")
        from app.finops.rates import validate_rate_card
        plan = build_charge(record, validate_rate_card(card["content"]), state.get("policy_version"))
        result = write_charge(conn, plan, actor=state.get("user_id", ""), service_identity="data-plane",
                              policy_version=state.get("policy_version"))
    return {"usage_id": result["usage_id"], "total_cost": result["total_cost"],
            "cost_lines": [{"resource_type": line["resource_type"], "quantity": line["quantity"],
                            "unit_rate": line["unit_rate"], "cost": line["cost"], "cost_type": line["cost_type"],
                            "allocation_method": line["allocation_method"]} for line in plan["lines"]],
            "charge_status": result["status"]}
