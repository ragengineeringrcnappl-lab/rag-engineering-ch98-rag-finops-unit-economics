"""Money handling. Every amount is a Decimal. Floats never enter the ledger.

* Ledger precision is 6 decimal places (micro-dollars), rounded half-up on every line.
* Reports round to cents, half-up, and expose the rounding residual so totals can be checked.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

LEDGER_QUANTUM = Decimal("0.000001")
CENT = Decimal("0.01")
ZERO = Decimal("0")


class MoneyError(ValueError):
    """Raised for amounts that are not finite non-negative decimals."""


def to_decimal(value: object) -> Decimal:
    if isinstance(value, float):
        # Go through repr so 0.1 becomes 0.1, not 0.1000000000000000055511...
        value = repr(value)
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise MoneyError(f"not a decimal amount: {value!r}") from exc
    if not result.is_finite():
        raise MoneyError(f"amount must be finite: {value!r}")
    return result


def ledger(value: Decimal) -> Decimal:
    """Round to micro-dollars, half-up."""
    return value.quantize(LEDGER_QUANTUM, rounding=ROUND_HALF_UP)


def cents(value: Decimal) -> Decimal:
    """Round to whole cents, half-up."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def non_negative(value: Decimal, name: str) -> Decimal:
    if value < ZERO:
        raise MoneyError(f"{name} must not be negative")
    return value
