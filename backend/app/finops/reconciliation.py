"""Reconciliation of the cost ledger to provider billing, and allocation of shared cost pools.

Tolerance is declared, not guessed: a resource type reconciles when
    |billed - ledger| <= max(billed * tolerance_ratio, tolerance_abs)
Both bounds are inclusive. The defaults are 0.5 percent or one cent, whichever is larger.

Findings that fail the run:
  * duplicate invoice line ids (the same provider charge counted twice)
  * a resource type billed but absent from the ledger, or in the ledger but not billed
  * a variance outside tolerance
  * usage records that are billable but have no cost lines (missing cost records)
"""

from __future__ import annotations

from decimal import Decimal, ROUND_DOWN
from typing import Any

from app.finops.money import LEDGER_QUANTUM, ZERO, ledger, to_decimal

DEFAULT_TOLERANCE_RATIO = Decimal("0.005")
DEFAULT_TOLERANCE_ABS = Decimal("0.01")


def reconcile(
    *,
    ledger_totals: dict[str, Decimal],
    invoice_lines: list[dict[str, Any]],
    usage_missing_cost: int = 0,
    tolerance_ratio: Decimal = DEFAULT_TOLERANCE_RATIO,
    tolerance_abs: Decimal = DEFAULT_TOLERANCE_ABS,
) -> dict[str, Any]:
    seen: set[str] = set()
    duplicates: list[str] = []
    billed: dict[str, Decimal] = {}
    for line in invoice_lines:
        line_id = str(line["line_id"])
        if line_id in seen:
            duplicates.append(line_id)
            continue
        seen.add(line_id)
        resource = line["resource_type"]
        billed[resource] = billed.get(resource, ZERO) + to_decimal(line["billed_amount"])

    resources = sorted(set(ledger_totals) | set(billed))
    rows = []
    missing_in_invoice: list[str] = []
    missing_in_ledger: list[str] = []
    for resource in resources:
        booked = ledger_totals.get(resource, ZERO)
        charged = billed.get(resource)
        if charged is None:
            if booked > ZERO:
                missing_in_invoice.append(resource)
            charged = ZERO
        if booked == ZERO and charged > ZERO:
            missing_in_ledger.append(resource)
        variance = ledger(charged - booked)
        tolerance = max(charged * tolerance_ratio, tolerance_abs)
        within = abs(variance) <= tolerance
        rows.append({
            "resource_type": resource,
            "ledger": str(ledger(booked)),
            "billed": str(ledger(charged)),
            "variance": str(variance),
            "tolerance": str(ledger(tolerance)),
            "within_tolerance": within,
        })

    total_ledger = sum(ledger_totals.values(), ZERO)
    total_billed = sum(billed.values(), ZERO)
    failed = bool(
        duplicates or missing_in_invoice or missing_in_ledger or usage_missing_cost
        or any(not r["within_tolerance"] for r in rows)
    )
    return {
        "status": "fail" if failed else "pass",
        "rows": rows,
        "total_ledger": str(ledger(total_ledger)),
        "total_billed": str(ledger(total_billed)),
        "total_variance": str(ledger(total_billed - total_ledger)),
        "duplicate_invoice_lines": duplicates,
        "missing_in_invoice": missing_in_invoice,
        "missing_in_ledger": missing_in_ledger,
        "usage_missing_cost": usage_missing_cost,
        "tolerance": {"ratio": str(tolerance_ratio), "absolute": str(tolerance_abs),
                      "rule": "max(billed * ratio, absolute), inclusive"},
    }


def allocate_pool(pool: Decimal, shares: dict[str, int]) -> dict[str, Decimal]:
    """Split a shared cost pool by request share. Largest-remainder rounding keeps the sum exact.

    The pool is split into whole micro-dollars. Each tenant gets the floor of its proportional
    share, and the leftover micro-dollars go to the largest fractional remainders (ties by tenant id).
    """
    pool = ledger(to_decimal(pool))
    units = int(pool / LEDGER_QUANTUM)
    total = sum(shares.values())
    if total <= 0 or units == 0:
        return {tenant: ZERO for tenant in shares}
    base: dict[str, int] = {}
    remainders: list[tuple[Decimal, str]] = []
    for tenant, count in sorted(shares.items()):
        exact = Decimal(units) * Decimal(count) / Decimal(total)
        floor = int(exact.to_integral_value(rounding=ROUND_DOWN))
        base[tenant] = floor
        remainders.append((exact - floor, tenant))
    leftover = units - sum(base.values())
    for _, tenant in sorted(remainders, key=lambda item: (-item[0], item[1]))[:leftover]:
        base[tenant] += 1
    return {tenant: LEDGER_QUANTUM * amount for tenant, amount in base.items()}
