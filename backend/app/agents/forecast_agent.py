"""Forecast agent (FinOps analyst). Run-rate forecast and variance per tenant for one period."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.agents import budget_agent
from app.db import queries
from app.finops.money import ledger, to_decimal


def report(conn, period: str, as_of: date) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT tenant_id FROM finops.budgets WHERE period = %s ORDER BY tenant_id", (period,)).fetchall()
    out = []
    for row in rows:
        decision = budget_agent.evaluate(conn, row["tenant_id"], period, as_of)
        budget = to_decimal(decision["budget"]) + to_decimal(decision["approved_overrun"])
        forecast = to_decimal(decision["forecast"])
        variance = ledger(forecast - budget)
        out.append({
            "tenant_id": row["tenant_id"],
            "period": period,
            "budget": decision["budget"],
            "actual": decision["actual"],
            "forecast": decision["forecast"],
            "variance_to_budget": str(variance),
            "projected_breach": forecast > budget,
            "state": decision["state"],
            "action": decision["action"],
        })
    return out
