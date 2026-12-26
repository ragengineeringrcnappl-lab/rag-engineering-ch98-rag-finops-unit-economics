"""Budget agent (finance controller and FinOps analyst). Evaluates state, forecast and the policy action.

Read-only: it reports what the budget engine says for a tenant and period. Enforcement is decided by
enforcement_agent, which also records the decision and its reason.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from app.db import queries
from app.finops.budget import evaluate_budget, max_overrun, validate_policy
from app.finops.money import to_decimal


def period_of(as_of: date) -> str:
    return as_of.strftime("%Y-%m")


def days_of(as_of: date) -> tuple[int, int]:
    return as_of.day, calendar.monthrange(as_of.year, as_of.month)[1]


def current_policy(conn) -> dict[str, Any]:
    content = queries.active_policy(conn)
    if content is None:
        raise LookupError("no active budget policy")
    return validate_policy(content)


def evaluate(conn, tenant_id: str, period: str, as_of: date, route_model: str | None = None) -> dict[str, Any]:
    budget_row = queries.get_budget(conn, tenant_id, period)
    if budget_row is None:
        raise LookupError(f"no budget for {tenant_id} in {period}")
    policy = current_policy(conn)
    actual = queries.period_actual(conn, tenant_id, period)
    elapsed, total_days = days_of(as_of)
    result = evaluate_budget(
        tenant_id=tenant_id,
        period=period,
        budget=to_decimal(budget_row["amount"]),
        approved_overrun=to_decimal(budget_row["approved_overrun"]),
        actual=actual,
        days_elapsed=elapsed,
        days_in_period=total_days,
        policy=policy,
        route_model=route_model,
    )
    result["budget_row_amount"] = str(budget_row["amount"])
    return result


def approve_overrun(conn, tenant_id: str, period: str, amount: Decimal, actor: str) -> dict[str, Any]:
    """Raise the approved overrun for one period. Capped by the policy's max_overrun_ratio."""
    budget_row = queries.get_budget(conn, tenant_id, period)
    if budget_row is None:
        raise LookupError(f"no budget for {tenant_id} in {period}")
    policy = current_policy(conn)
    base = to_decimal(budget_row["amount"])
    new_total = to_decimal(budget_row["approved_overrun"]) + amount
    if new_total > max_overrun(base, policy):
        raise ValueError(f"approved overrun {new_total} exceeds the policy cap {max_overrun(base, policy)}")
    conn.execute(
        "UPDATE finops.budgets SET approved_overrun = %s, updated_by = %s, updated_at = now() "
        "WHERE tenant_id = %s AND period = %s",
        (new_total, actor, tenant_id, period),
    )
    return {"approved_overrun": str(new_total), "cap": str(max_overrun(base, policy))}
