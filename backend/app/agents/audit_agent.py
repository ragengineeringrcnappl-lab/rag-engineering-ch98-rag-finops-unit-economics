"""Audit agent (data plane). Writes the final outcome of the query with its policy version and reason."""

from __future__ import annotations

from typing import Any

from app.audit.store import question_hash


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    deps.audit.record(
        request_id=state["request_id"],
        actor=state.get("user_id", ""),
        service_identity="data-plane",
        resource=f"query:{state.get('usage_id', 'none')}",
        action="query.outcome",
        decision=state.get("outcome", "denied"),
        tenant_id=state.get("tenant_id"),
        policy_version=state.get("policy_version"),
        reason=state.get("reason"),
        detail={"question_sha256": question_hash(state.get("question")), "model_id": state.get("model_id"),
                "attribution_status": (state.get("attribution") or {}).get("attribution_status"),
                "total_cost": state.get("total_cost")},
    )
    return {"audited": True}
