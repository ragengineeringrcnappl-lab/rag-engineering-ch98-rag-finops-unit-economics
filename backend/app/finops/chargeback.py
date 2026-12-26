"""Chargeback export. One CSV per billing period, one row per tenant, product, workflow, resource and cost type.

Line amounts keep ledger precision. The footer rounds the grand total to cents, half-up, and reports the
rounding residual (sum of unrounded lines minus the rounded total), so finance can see the difference.
"""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from typing import Any

from app.finops.money import ZERO, cents, ledger, to_decimal

COLUMNS = ["billing_period", "tenant_id", "product_id", "workflow_id", "resource_type",
           "cost_type", "quantity", "cost", "currency", "rate_version"]


def build_chargeback_csv(period: str, rows: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS)
    total = ZERO
    currency = "USD"
    for row in sorted(rows, key=lambda r: (r["tenant_id"], r["product_id"], r["workflow_id"], r["resource_type"])):
        cost = ledger(to_decimal(row["cost"]))
        total += cost
        currency = row["currency"]
        writer.writerow([period, row["tenant_id"], row["product_id"], row["workflow_id"], row["resource_type"],
                         row["cost_type"], row["quantity"], str(cost), row["currency"], row["rate_version"]])
    rounded = cents(total)
    residual = ledger(total - rounded)
    writer.writerow([])
    writer.writerow(["# total_unrounded", str(ledger(total)), currency])
    writer.writerow(["# total_rounded_cents", str(rounded), currency])
    writer.writerow(["# rounding_residual", str(residual), currency])
    return buffer.getvalue()


def summarise_by(rows: list[dict[str, Any]], keys: tuple[str, ...]) -> dict[tuple, Decimal]:
    totals: dict[tuple, Decimal] = {}
    for row in rows:
        key = tuple(row[k] for k in keys)
        totals[key] = totals.get(key, ZERO) + to_decimal(row["cost"])
    return {k: ledger(v) for k, v in totals.items()}
