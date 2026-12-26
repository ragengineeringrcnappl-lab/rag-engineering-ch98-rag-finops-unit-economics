"""Access agent (data plane). Confirms the decision belongs to the caller's tenant before any retrieval.

Budget actions never relax this check. A decision for another tenant, or a missing decision, stops the
request. Retrieval is then restricted to the caller's tenant by retrieval_agent.
"""

from __future__ import annotations

from typing import Any


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    decision = state.get("budget") or {}
    if decision.get("tenant_id") != state["tenant_id"] or decision.get("tenant_status") != "active":
        return {"halt": True, "outcome": "blocked_tenant", "http_status": 403,
                "reason": "ACCESS_DENIED: decision does not match an active tenant"}
    return {"allowed": True}
