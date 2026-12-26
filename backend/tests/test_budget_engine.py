"""Budget engine boundaries: exactly at the soft limit, exactly at the budget, overspend, forecast, overrun, routes,
tenant overrides, policy validation and deterministic output."""

from datetime import date
from decimal import Decimal

import pytest

from app.finops.budget import PolicyError, evaluate_budget, forecast_spend, max_overrun, validate_policy
from tests.helpers import POLICY


def run(actual, budget="0.50", overrun="0", days=26, total=31, route=None, tenant="tn-acme"):
    return evaluate_budget(tenant_id=tenant, period="2026-12", budget=Decimal(budget), approved_overrun=Decimal(overrun),
                           actual=Decimal(actual), days_elapsed=days, days_in_period=total, policy=POLICY,
                           route_model=route)


def test_spend_just_below_the_soft_limit_is_ok():
    # soft limit = 0.50 x 0.80 = 0.40
    assert run("0.399999")["state"] == "ok"


def test_spend_exactly_at_the_soft_limit_warns():
    result = run("0.40")
    assert result["state"] == "warn"
    assert result["threshold"] == "0.400000"
    assert result["action"] == "warn"


def test_spend_one_micro_dollar_below_the_budget_warns_not_exhausts():
    assert run("0.499999")["state"] == "warn"


def test_spend_exactly_at_the_budget_is_exhausted():
    result = run("0.50")
    assert result["state"] == "exhausted"
    assert result["action"] == "route_lower_cost" or result["action"] == "require_approval"


def test_overspend_is_exhausted_and_reports_the_real_actual():
    result = run("0.61")
    assert result["state"] == "exhausted"
    assert result["actual"] == "0.610000"


def test_zero_budget_is_exhausted_at_zero_spend():
    assert run("0", budget="0")["state"] == "exhausted"


def test_forecast_strictly_above_budget_warns_before_spend_reaches_the_soft_limit():
    result = run("0.02", days=1, total=31)  # forecast = 0.62, above 0.50
    assert result["state"] == "warn"
    assert "forecast" in result["reason"]


def test_forecast_exactly_equal_to_budget_does_not_warn():
    result = run("0.25", days=2, total=4)  # forecast = 0.50, equal to budget
    assert result["forecast"] == "0.500000"
    assert result["state"] == "ok"


def test_approved_overrun_extends_the_effective_budget_and_recovers_the_state():
    assert run("0.55")["state"] == "exhausted"
    recovered = run("0.55", overrun="0.10")  # effective budget 0.60, soft limit 0.48
    assert recovered["state"] == "warn"
    assert recovered["budget"] == "0.500000"
    assert recovered["approved_overrun"] == "0.100000"


def test_approved_route_is_used_when_exhausted():
    result = run("0.60", route="gpt-4o-mini")
    assert result["action"] == "route_lower_cost"
    assert result["route_model"] == "gpt-4o-mini"


def test_exhausted_without_an_approved_route_falls_back_to_approval():
    result = run("0.60", route=None)
    assert result["action"] == "require_approval"
    assert result["route_model"] is None
    assert "fallback" in result["reason"]


def test_tenant_override_rate_limits_brightpath_when_exhausted():
    assert run("0.25", budget="0.20", tenant="tn-brightpath", route="gpt-4o-mini")["action"] == "rate_limit"


def test_tenant_override_requires_approval_for_cobalt_even_with_a_route():
    result = run("0.06", budget="0.05", tenant="tn-cobalt", route="gpt-4o-mini")
    assert result["state"] == "exhausted"
    assert result["action"] == "require_approval"
    assert result["route_model"] is None


def test_decision_carries_the_policy_version_and_a_reason():
    result = run("0.10")
    assert result["policy_version"] == POLICY["version"]
    assert result["reason"]


def test_same_inputs_always_give_the_same_decision():
    assert run("0.45") == run("0.45")


def test_forecast_is_linear_and_handles_day_zero():
    assert forecast_spend(Decimal("0.26"), 26, 31) == Decimal("0.310000")
    assert forecast_spend(Decimal("0.10"), 0, 31) == Decimal("0.100000")


@pytest.mark.parametrize("days, total", [(0, 0), (32, 31), (-1, 31)])
def test_forecast_rejects_impossible_days(days, total):
    with pytest.raises(ValueError):
        forecast_spend(Decimal("1"), days, total)


def test_negative_actual_is_refused():
    with pytest.raises(ValueError):
        run("-0.01")


def test_policy_validation_accepts_the_shipped_policy_and_refuses_bad_ones():
    assert validate_policy(POLICY)["version"] == POLICY["version"]
    with pytest.raises(PolicyError):
        validate_policy({**POLICY, "soft_threshold_ratio": "1.5"})
    with pytest.raises(PolicyError):
        validate_policy({**POLICY, "actions": {"ok": "allow", "warn": "warn", "exhausted": "delete_tenant"}})
    with pytest.raises(PolicyError):
        validate_policy({k: v for k, v in POLICY.items() if k != "exhausted_fallback"})


def test_max_overrun_is_the_policy_ratio_of_the_budget():
    assert max_overrun(Decimal("0.50"), POLICY) == Decimal("0.250000")
