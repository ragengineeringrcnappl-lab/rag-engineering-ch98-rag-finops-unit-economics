"""Budget engine: state, forecast and the policy action for one tenant and one billing period.

Definitions (all Decimal, all deterministic for the same inputs):
  effective_budget = budget + approved_overrun
  threshold        = effective_budget * soft_ratio          (soft limit)
  forecast         = actual / days_elapsed * days_in_period (linear run-rate; actual when no day elapsed)

  state = "exhausted" when actual >= effective_budget          (hard limit reached; equality counts)
  state = "warn"      when actual >= threshold, or forecast > effective_budget (strictly over)
  state = "ok"        otherwise

The action comes from the policy version. "exhausted" may route to an approved lower-cost model,
and when no approved route exists it falls back to the policy's exhausted_fallback. Enforcement
never changes access checks or grounding; it only chooses the model, or refuses or defers the call.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.finops.money import ZERO, cents, ledger, non_negative, to_decimal

ALLOWED_ACTIONS = {"allow", "warn", "route_lower_cost", "rate_limit", "queue", "require_approval"}
ALLOWED_POLICY_STATES = {"ok", "warn", "exhausted"}


class PolicyError(ValueError):
    """Raised when a budget policy is malformed or names an unknown action."""


def validate_policy(content: dict[str, Any]) -> dict[str, Any]:
    for key in ("version", "soft_threshold_ratio", "actions", "exhausted_fallback", "rate_limit_per_minute",
                "max_overrun_ratio"):
        if key not in content:
            raise PolicyError(f"policy is missing '{key}'")
    ratio = to_decimal(content["soft_threshold_ratio"])
    if not (ZERO < ratio < Decimal(1)):
        raise PolicyError("soft_threshold_ratio must be greater than 0 and less than 1")
    for state, action in content["actions"].items():
        if state not in ALLOWED_POLICY_STATES:
            raise PolicyError(f"unknown policy state '{state}'")
        if action not in ALLOWED_ACTIONS:
            raise PolicyError(f"unknown action '{action}'")
    if content["exhausted_fallback"] not in ALLOWED_ACTIONS:
        raise PolicyError("exhausted_fallback is not a known action")
    if int(content["rate_limit_per_minute"]) < 1:
        raise PolicyError("rate_limit_per_minute must be at least 1")
    non_negative(to_decimal(content["max_overrun_ratio"]), "max_overrun_ratio")
    for tenant, overrides in content.get("tenant_overrides", {}).items():
        for state, action in overrides.items():
            if state not in ALLOWED_POLICY_STATES or action not in ALLOWED_ACTIONS:
                raise PolicyError(f"invalid override for tenant '{tenant}'")
    return content


def forecast_spend(actual: Decimal, days_elapsed: int, days_in_period: int) -> Decimal:
    """Linear run-rate forecast. Rounded to micro-dollars, half-up."""
    if days_in_period < 1 or days_elapsed < 0 or days_elapsed > days_in_period:
        raise ValueError("days_elapsed must be between 0 and days_in_period")
    if days_elapsed == 0:
        return ledger(actual)
    return ledger(actual * Decimal(days_in_period) / Decimal(days_elapsed))


def evaluate_budget(
    *,
    tenant_id: str,
    period: str,
    budget: Decimal,
    approved_overrun: Decimal,
    actual: Decimal,
    days_elapsed: int,
    days_in_period: int,
    policy: dict[str, Any],
    route_model: str | None,
) -> dict[str, Any]:
    """Return the BudgetDecision fields. Deterministic: the same inputs always give the same output."""
    budget = non_negative(to_decimal(budget), "budget")
    approved_overrun = non_negative(to_decimal(approved_overrun), "approved_overrun")
    actual = non_negative(to_decimal(actual), "actual")
    effective = budget + approved_overrun
    threshold = ledger(effective * to_decimal(policy["soft_threshold_ratio"]))
    forecast = forecast_spend(actual, days_elapsed, days_in_period)

    if actual >= effective:
        state = "exhausted"
        reason = f"actual {cents(actual)} reached the budget {cents(effective)}"
    elif actual >= threshold or forecast > effective:
        state = "warn"
        if actual >= threshold:
            reason = f"actual {cents(actual)} reached the soft limit {cents(threshold)}"
        else:
            reason = f"forecast {cents(forecast)} exceeds the budget {cents(effective)}"
    else:
        state = "ok"
        reason = f"actual {cents(actual)} below the soft limit {cents(threshold)}"

    overrides = policy.get("tenant_overrides", {}).get(tenant_id, {})
    configured = overrides.get(state, policy["actions"][state])
    action = configured
    if state == "exhausted" and action == "route_lower_cost" and route_model is None:
        action = policy["exhausted_fallback"]
        reason += "; no approved compatible lower-cost route, fallback applied"
    return {
        "tenant_id": tenant_id,
        "period": period,
        "budget": str(ledger(budget)),
        "approved_overrun": str(ledger(approved_overrun)),
        "actual": str(ledger(actual)),
        "forecast": str(forecast),
        "threshold": str(threshold),
        "state": state,
        "action": action,
        "route_model": route_model if action == "route_lower_cost" else None,
        "policy_version": policy["version"],
        "reason": reason,
    }


def max_overrun(budget: Decimal, policy: dict[str, Any]) -> Decimal:
    return ledger(budget * to_decimal(policy["max_overrun_ratio"]))
