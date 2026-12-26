"""Reconciliation agent (finance controller). Compares the cost ledger with provider billing for one period."""

from __future__ import annotations

from typing import Any

from app.db import queries
from app.finops.reconciliation import reconcile


def stored_invoice(conn, period: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT line_id, resource_type, billed_amount, currency FROM finops.provider_invoice_lines "
        "WHERE period = %s ORDER BY id",
        (period,),
    ).fetchall()
    return [{"line_id": r["line_id"], "resource_type": r["resource_type"],
             "billed_amount": str(r["billed_amount"]), "currency": r["currency"]} for r in rows]


def run(conn, period: str, lines: list[dict[str, Any]] | None, usage_missing_cost: int | None) -> dict[str, Any]:
    invoice = lines if lines is not None else stored_invoice(conn, period)
    missing = usage_missing_cost if usage_missing_cost is not None else queries.usage_missing_cost(conn, period)
    result = reconcile(
        ledger_totals=queries.ledger_totals_by_resource(conn, period),
        invoice_lines=invoice,
        usage_missing_cost=missing,
    )
    result["period"] = period
    result["invoice_source"] = "request body" if lines is not None else "stored invoice"
    return result
