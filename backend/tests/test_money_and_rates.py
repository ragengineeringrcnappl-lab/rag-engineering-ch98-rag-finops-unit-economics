"""Money rounding and rate-card pricing: normal, boundary (half-up), negative and recovery cases."""

from decimal import Decimal

import pytest

from app.finops.money import MoneyError, cents, ledger, to_decimal
from app.finops.rates import UnknownRateError, price_model_tokens, price_usage, validate_rate_card
from tests.helpers import CARD, charge, usage


def test_ledger_rounds_half_up_at_micro_dollars():
    assert ledger(Decimal("0.0000005")) == Decimal("0.000001")
    assert ledger(Decimal("0.0000004")) == Decimal("0.000000")


def test_cents_round_half_up_not_bankers():
    assert cents(Decimal("0.005")) == Decimal("0.01")
    assert cents(Decimal("0.015")) == Decimal("0.02")
    assert cents(Decimal("0.004999")) == Decimal("0.00")


def test_float_inputs_go_through_repr_so_no_binary_noise():
    assert to_decimal(0.1) == Decimal("0.1")


@pytest.mark.parametrize("bad", ["abc", "NaN", "Infinity", None])
def test_non_numeric_or_non_finite_amounts_are_rejected(bad):
    with pytest.raises(MoneyError):
        to_decimal(bad)


def test_one_input_token_on_premium_model_rounds_half_up_to_micro_dollars():
    # 1 token = 0.001 thousand tokens x 0.0025 USD = 0.0000025, which rounds half-up to 0.000003.
    lines = price_usage(usage(input_tokens=1, output_tokens=0, embedding_units=0, retrieval_count=0,
                              rerank_units=0, duration_ms=0), CARD)
    assert [(l["resource_type"], l["cost"]) for l in lines] == [("model_input", "0.000003")]


def test_full_query_cost_is_the_sum_of_its_lines():
    result = charge()
    total = sum(Decimal(l["cost"]) for l in result["lines"])
    assert total == Decimal("0.007557")
    types = {l["resource_type"]: l["cost_type"] for l in result["lines"]}
    assert types["model_input"] == "direct_measured"
    assert types["rerank"] == "estimated"
    assert types["compute"] == "estimated"


def test_zero_usage_produces_no_cost_lines():
    result = charge(input_tokens=0, output_tokens=0, embedding_units=0, retrieval_count=0,
                    rerank_units=0, duration_ms=0)
    assert result["lines"] == []


def test_unknown_model_is_refused_not_priced_at_zero():
    with pytest.raises(UnknownRateError):
        charge(model_id="gpt-unknown")


def test_unknown_embedding_model_is_refused():
    with pytest.raises(UnknownRateError):
        charge(embedding_model="mystery-embedder")


def test_negative_quantities_are_refused():
    with pytest.raises(ValueError):
        charge(input_tokens=-1)


def test_rate_card_rejects_negative_rate_and_missing_keys():
    bad = {**CARD, "model_rates": {"gpt-4o": {"input_per_1k": "-0.1", "output_per_1k": "0.01"}}}
    with pytest.raises(ValueError):
        validate_rate_card(bad)
    with pytest.raises(ValueError):
        validate_rate_card({"version": "x", "currency": "USD", "model_rates": {}, "embedding_rates": {}})


def test_rate_change_recovery_new_version_prices_new_records_only():
    cheaper = validate_rate_card({**CARD, "version": "rc-test-b",
                                  "model_rates": {**CARD["model_rates"],
                                                  "gpt-4o": {"input_per_1k": "0.0010", "output_per_1k": "0.0040"}}})
    old = charge()
    new = build_new = price_usage(usage(), cheaper)
    assert {l["rate_version"] for l in old["lines"]} == {CARD["version"]}
    assert {l["rate_version"] for l in new} == {"rc-test-b"}
    assert sum(Decimal(l["cost"]) for l in new) < sum(Decimal(l["cost"]) for l in old["lines"])
    assert build_new is new


def test_price_model_tokens_is_the_fixed_routing_baseline():
    assert price_model_tokens(CARD, "gpt-4o", 1000, 500) == Decimal("0.0075")
    assert price_model_tokens(CARD, "gpt-4o-mini", 1000, 500) == Decimal("0.00045")
