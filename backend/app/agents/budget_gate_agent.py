"""Budget gate agent (data plane). Asks the control plane for a budget decision, then applies it.

Fail closed: if the control plane does not answer, the request is refused with 503 and metered as
budget_unavailable. The gate can change the generator model (approved, compatible routes only). It cannot
change retrieval, access, or grounding.
"""

from __future__ import annotations

from typing import Any

import httpx

ACTION_HTTP = {
    "deny": (403, "blocked_tenant"),
    "require_approval": (402, "approval_required"),
    "rate_limit": (429, "rate_limited"),
    "queue": (202, "queued"),
}


class BudgetUnavailable(RuntimeError):
    """The control plane did not return a usable decision."""


class BudgetClient:
    def __init__(self, base_url: str, service_secret: str, timeout: float, transport=None):
        self._client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport,
                                    headers={"X-Service-Token": service_secret})

    def decide(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.post("/v1/budget/decisions", json=payload)
        except httpx.HTTPError as exc:
            raise BudgetUnavailable(f"control plane unreachable: {exc.__class__.__name__}") from exc
        if response.status_code != 200:
            raise BudgetUnavailable(f"control plane returned {response.status_code}")
        return response.json()


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    payload = {
        "request_id": state["request_id"],
        "tenant_id": state["tenant_id"],
        "product_id": state.get("product_id"),
        "workflow_id": state.get("workflow_id"),
        "model_id": deps.settings.primary_model,
        "embedding_model": deps.settings.embedding_model_id,
        "index_name": deps.settings.index_name,
    }
    try:
        decision = deps.budget_client.decide(payload)
    except BudgetUnavailable as exc:
        return {"halt": True, "outcome": "budget_unavailable", "http_status": 503,
                "reason": f"BUDGET_DECISION_UNAVAILABLE: {exc}", "budget": None, "model_id": None}

    action = decision["action"]
    update: dict[str, Any] = {"budget": decision, "policy_version": decision["policy_version"],
                              "rate_card_version": decision["rate_card_version"]}
    if action in ACTION_HTTP:
        status, outcome = ACTION_HTTP[action]
        update.update({"halt": True, "outcome": outcome, "http_status": status, "reason": decision["reason"],
                       "model_id": None})
        return update
    update["model_id"] = deps.settings.primary_model
    if action == "route_lower_cost" and decision.get("route_model"):
        update["model_id"] = decision["route_model"]
    return update
