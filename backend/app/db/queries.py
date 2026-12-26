"""Read and write helpers shared by the control plane and the data plane.

Every function takes an open psycopg connection (rows are dicts). Money comes back as Decimal.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from app.finops.money import ZERO, to_decimal


def load_registry(conn) -> dict[str, Any]:
    tenants = {r["tenant_id"]: dict(r) for r in conn.execute("SELECT * FROM finops.tenants").fetchall()}
    products: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT product_id, tenant_id FROM finops.products").fetchall():
        products[row["product_id"]] = {"tenant_id": row["tenant_id"], "workflows": []}
    for row in conn.execute("SELECT product_id, workflow_id FROM finops.workflows").fetchall():
        if row["product_id"] in products:
            products[row["product_id"]]["workflows"].append(row["workflow_id"])
    return {"tenants": tenants, "products": products}


def get_tenant(conn, tenant_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM finops.tenants WHERE tenant_id = %s", (tenant_id,)).fetchone()
    return dict(row) if row else None


def active_rate_card(conn) -> dict[str, Any] | None:
    row = conn.execute("SELECT version, content FROM finops.rate_cards WHERE status = 'active'").fetchone()
    return dict(row) if row else None


def active_policy(conn) -> dict[str, Any] | None:
    row = conn.execute("SELECT version, content FROM finops.policies WHERE status = 'active'").fetchone()
    return row["content"] if row else None


def get_budget(conn, tenant_id: str, period: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT amount, approved_overrun, currency FROM finops.budgets WHERE tenant_id = %s AND period = %s",
        (tenant_id, period),
    ).fetchone()
    return dict(row) if row else None


def period_actual(conn, tenant_id: str, period: str) -> Decimal:
    row = conn.execute(
        "SELECT COALESCE(SUM(cost), 0) AS total FROM finops.cost_lines WHERE tenant_id = %s AND billing_period = %s",
        (tenant_id, period),
    ).fetchone()
    return to_decimal(row["total"])


def routes(conn) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM finops.model_routes").fetchall()]


def requests_last_minute(conn, tenant_id: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM finops.usage_records WHERE tenant_id = %s "
        "AND ingested_at >= now() - interval '60 seconds'",
        (tenant_id,),
    ).fetchone()
    return int(row["n"])


def record_decision(conn, *, request_id: str, decision: dict[str, Any], rate_card_version: str | None) -> None:
    conn.execute(
        """INSERT INTO finops.budget_decisions
           (request_id, tenant_id, period, budget, approved_overrun, actual, forecast, threshold, state,
            action, route_model, policy_version, rate_card_version, reason)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (request_id, decision["tenant_id"], decision["period"], decision["budget"], decision["approved_overrun"],
         decision["actual"], decision["forecast"], decision["threshold"], decision["state"], decision["action"],
         decision.get("route_model"), decision["policy_version"], rate_card_version, decision["reason"]),
    )


def cost_rows(conn, period: str, tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Cost lines aggregated per tenant, product, workflow, resource, cost type and rate version."""
    sql = """SELECT tenant_id, product_id, workflow_id, resource_type, cost_type, currency, rate_version,
                    SUM(quantity) AS quantity, SUM(cost) AS cost
             FROM finops.cost_lines WHERE billing_period = %s"""
    params: list[Any] = [period]
    if tenant_id:
        sql += " AND tenant_id = %s"
        params.append(tenant_id)
    sql += " GROUP BY 1,2,3,4,5,6,7 ORDER BY 1,2,3,4"
    out = []
    for row in conn.execute(sql, params).fetchall():
        item = dict(row)
        item["quantity"] = str(item["quantity"])
        item["cost"] = str(to_decimal(item["cost"]))
        out.append(item)
    return out


def ledger_totals_by_resource(conn, period: str) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = {}
    for row in conn.execute(
        "SELECT resource_type, SUM(cost) AS cost FROM finops.cost_lines WHERE billing_period = %s GROUP BY 1",
        (period,),
    ).fetchall():
        totals[row["resource_type"]] = to_decimal(row["cost"])
    return totals


def usage_missing_cost(conn, period: str) -> int:
    row = conn.execute(
        """SELECT COUNT(*) AS n FROM finops.usage_records u
           WHERE u.billing_period = %s
             AND (u.input_tokens + u.output_tokens + u.embedding_units + u.retrieval_count + u.ingested_chunks) > 0
             AND NOT EXISTS (SELECT 1 FROM finops.cost_lines c WHERE c.usage_id = u.usage_id)""",
        (period,),
    ).fetchone()
    return int(row["n"])


def dashboard_facts(conn, period: str, tenant_id: str | None = None) -> dict[str, Any]:
    params: list[Any] = [period]
    scope = ""
    if tenant_id:
        scope = " AND tenant_id = %s"
        params.append(tenant_id)
    usage = conn.execute(
        f"""SELECT COUNT(*) AS requests,
                   COUNT(*) FILTER (WHERE outcome = 'grounded') AS grounded,
                   COUNT(*) FILTER (WHERE outcome = 'refused_ungrounded') AS refused,
                   COUNT(*) FILTER (WHERE outcome IN ('denied','blocked_tenant','approval_required','rate_limited',
                                                       'queued','budget_unavailable')) AS blocked,
                   COUNT(*) FILTER (WHERE attribution_status = 'attributed') AS attributed,
                   COUNT(*) FILTER (WHERE attribution_status <> 'attributed') AS not_attributed,
                   COUNT(DISTINCT user_id) AS users
            FROM finops.usage_records WHERE billing_period = %s{scope}""",
        params,
    ).fetchone()
    cost = conn.execute(
        f"""SELECT COALESCE(SUM(cost),0) AS total,
                   COALESCE(SUM(cost) FILTER (WHERE cost_type = 'direct_measured'),0) AS measured,
                   COALESCE(SUM(cost) FILTER (WHERE cost_type = 'allocated_shared'),0) AS allocated,
                   COALESCE(SUM(cost) FILTER (WHERE cost_type = 'estimated'),0) AS estimated
            FROM finops.cost_lines WHERE billing_period = %s{scope}""",
        params,
    ).fetchone()
    per_product = conn.execute(
        f"""SELECT product_id, SUM(cost) AS cost FROM finops.cost_lines
            WHERE billing_period = %s{scope} GROUP BY 1 ORDER BY 2 DESC""",
        params,
    ).fetchall()
    per_day = conn.execute(
        f"""SELECT to_char(occurred_at, 'YYYY-MM-DD') AS day, COUNT(*) AS requests
            FROM finops.usage_records WHERE billing_period = %s{scope} GROUP BY 1 ORDER BY 1""",
        params,
    ).fetchall()
    return {
        "usage": dict(usage),
        "cost": {k: to_decimal(v) for k, v in dict(cost).items()},
        "per_product": [{"product_id": r["product_id"], "cost": to_decimal(r["cost"])} for r in per_product],
        "per_day": [dict(r) for r in per_day],
    }


def get_usage_for_tenant(conn, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT usage_id, request_id, product_id, workflow_id, user_id, model_id, outcome,
                  attribution_status, billing_period, occurred_at, rate_version, policy_version
           FROM finops.usage_records WHERE tenant_id = %s ORDER BY ingested_at DESC LIMIT %s""",
        (tenant_id, limit),
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["occurred_at"] = item["occurred_at"].isoformat()
        out.append(item)
    return out


def insert_rate_card(conn, version: str, content: dict[str, Any], actor: str, activate: bool) -> None:
    if activate:
        conn.execute("UPDATE finops.rate_cards SET status = 'retired' WHERE status = 'active'")
    conn.execute(
        "INSERT INTO finops.rate_cards (version, status, content, created_by) VALUES (%s, %s, %s, %s)",
        (version, "active" if activate else "draft", Jsonb(content), actor),
    )


def insert_policy(conn, version: str, content: dict[str, Any], actor: str, activate: bool) -> None:
    if activate:
        conn.execute("UPDATE finops.policies SET status = 'retired' WHERE status = 'active'")
    conn.execute(
        "INSERT INTO finops.policies (version, status, content, created_by, approved_by) VALUES (%s, %s, %s, %s, %s)",
        (version, "active" if activate else "draft", Jsonb(content), actor, actor if activate else None),
    )


def replace_shared_allocations(conn, period: str, allocations: list[dict[str, Any]]) -> None:
    conn.execute("DELETE FROM finops.cost_lines WHERE billing_period = %s AND source = 'shared_allocation'", (period,))
    for item in allocations:
        conn.execute(
            """INSERT INTO finops.cost_lines (usage_id, source, tenant_id, product_id, workflow_id, billing_period,
               resource_type, quantity, unit_rate, cost, currency, cost_type, allocation_method, rate_version)
               VALUES (NULL, 'shared_allocation', %s, 'unattributed', 'unattributed', %s, 'shared_platform',
                       %s, %s, %s, %s, 'allocated_shared', 'request_share', %s)""",
            (item["tenant_id"], period, item["quantity"], item["unit_rate"], item["cost"], item["currency"],
             item["rate_version"]),
        )


def zero() -> Decimal:
    return ZERO
