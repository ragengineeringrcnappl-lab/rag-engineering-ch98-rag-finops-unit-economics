"""Enforcement agent (policy enforcement adapter). Turns a budget state into one action for one request.

Order of checks:
  1. unknown or suspended tenant          -> deny (the access gate is never bypassed by budget logic)
  2. no budget configured for the period  -> deny (fail closed)
  3. budget engine action                 -> allow | warn | route_lower_cost | rate_limit | queue | require_approval
  4. rate_limit only refuses when the tenant has reached the per-minute limit
  5. queue degrades to require_approval when the budget_actions feature flag is off

Every decision is written to finops.budget_decisions and audited with the policy version and reason.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.agents import budget_agent, routing_agent
from app.agents import rate_card_agent
from app.audit.store import AuditStore
from app.db import queries
from app.finops.money import to_decimal


def decide(conn, req: dict[str, Any], *, flags: dict[str, bool], as_of: date, actor: str,
           service_identity: str) -> dict[str, Any]:
    period = budget_agent.period_of(as_of)
    policy = budget_agent.current_policy(conn)
    card = rate_card_agent.active(conn)
    card_version = card["version"] if card else "none"
    tenant = queries.get_tenant(conn, req["tenant_id"])
    tenant_status = tenant["status"] if tenant else "unknown"

    if queries.get_budget(conn, req["tenant_id"], period) is None:
        decision = _deny_shell(req, period, policy["version"], "no budget configured for this period (fail closed)")
    else:
        route = None
        if flags.get("budget_routing_enabled", True):
            route = routing_agent.route_for(conn, model_id=req["model_id"],
                                            embedding_model=req["embedding_model"], index_name=req["index_name"])
        decision = budget_agent.evaluate(conn, req["tenant_id"], period, as_of, route_model=route)
        if decision["action"] == "rate_limit":
            used = queries.requests_last_minute(conn, req["tenant_id"])
            if used < policy["rate_limit_per_minute"]:
                decision["action"] = "allow"
                decision["reason"] += f"; within rate limit ({used} of {policy['rate_limit_per_minute']} per minute)"
        if decision["action"] == "queue" and not flags.get("budget_actions_enabled", True):
            decision["action"] = "require_approval"
            decision["reason"] += "; queue disabled by feature flag"

    if tenant_status != "active" and decision["action"] != "deny":
        decision["action"] = "deny"
        decision["reason"] = f"tenant status is {tenant_status}; access gate denies regardless of budget"
    if decision["action"] == "route_lower_cost" and decision.get("route_model") is None:
        decision["action"] = policy["exhausted_fallback"]

    decision["route_model"] = decision.get("route_model") if decision["action"] == "route_lower_cost" else None
    used_now = queries.requests_last_minute(conn, req["tenant_id"])
    queries.record_decision(conn, request_id=req["request_id"], decision=decision, rate_card_version=card_version)
    AuditStore.record_on(
        conn, request_id=req["request_id"], actor=actor, service_identity=service_identity,
        resource=f"budget:{req['tenant_id']}:{period}", action="budget.decision", decision=decision["action"],
        tenant_id=req["tenant_id"], policy_version=decision["policy_version"], reason=decision["reason"],
        detail={"state": decision["state"], "actual": decision["actual"], "budget": decision["budget"],
                "rate_card_version": card_version, "tenant_status": tenant_status},
    )
    return {
        **decision,
        "tenant_status": tenant_status,
        "rate_card_version": card_version,
        "requests_last_minute": used_now,
        "rate_limit_per_minute": policy["rate_limit_per_minute"],
    }


def _deny_shell(req: dict[str, Any], period: str, policy_version: str, reason: str) -> dict[str, Any]:
    return {
        "tenant_id": req["tenant_id"], "period": period, "budget": "0.000000", "approved_overrun": "0.000000",
        "actual": "0.000000", "forecast": "0.000000", "threshold": "0.000000", "state": "exhausted",
        "action": "deny", "route_model": None, "policy_version": policy_version, "reason": reason,
    }


def spend_ratio(decision: dict[str, Any]) -> float:
    budget = to_decimal(decision["budget"]) + to_decimal(decision["approved_overrun"])
    if budget == 0:
        return 1.0
    return float(to_decimal(decision["actual"]) / budget)
