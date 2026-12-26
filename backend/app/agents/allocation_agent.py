"""Allocation agent (FinOps analyst). Spreads the shared platform pool across tenants by request share.

Re-running for the same period replaces the previous allocation rows, so the run is idempotent. The
allocated amounts sum exactly to the pool (largest-remainder rounding at micro-dollar precision).
"""

from __future__ import annotations

from typing import Any

from app.db import queries
from app.finops.reconciliation import allocate_pool
from app.finops.money import to_decimal


def run(conn, period: str) -> dict[str, Any]:
    pool = conn.execute("SELECT amount, currency FROM finops.shared_pools WHERE period = %s", (period,)).fetchone()
    if pool is None:
        raise LookupError(f"no shared pool for {period}")
    shares_rows = conn.execute(
        "SELECT tenant_id, COUNT(*) AS n FROM finops.usage_records WHERE billing_period = %s "
        "AND outcome <> 'ingested' GROUP BY 1 ORDER BY 1",
        (period,),
    ).fetchall()
    shares = {r["tenant_id"]: int(r["n"]) for r in shares_rows if r["tenant_id"] != "unattributed"}
    amounts = allocate_pool(to_decimal(pool["amount"]), shares)
    card = conn.execute("SELECT version FROM finops.rate_cards WHERE status = 'active'").fetchone()
    version = card["version"] if card else "none"
    items = []
    for tenant_id, amount in sorted(amounts.items()):
        if amount == 0:
            continue
        items.append({"tenant_id": tenant_id, "quantity": "1", "unit_rate": str(amount), "cost": str(amount),
                      "currency": pool["currency"], "rate_version": version})
    queries.replace_shared_allocations(conn, period, items)
    total = sum((to_decimal(i["cost"]) for i in items), to_decimal("0"))
    return {"period": period, "pool": str(to_decimal(pool["amount"])), "allocated_total": str(total),
            "shares": shares, "allocations": items}
