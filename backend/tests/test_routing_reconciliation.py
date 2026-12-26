"""Routing (approved and compatible only), reconciliation tolerance and duplicates, shared-pool allocation,
and the chargeback export rounding."""

from decimal import Decimal

from app.finops.chargeback import build_chargeback_csv
from app.finops.reconciliation import allocate_pool, reconcile
from app.finops.routing import is_compatible, select_route

ROUTES = [
    {"primary_model": "gpt-4o", "fallback_model": "gpt-4o-mini", "embedding_model": "local-hash-1536",
     "index_name": "kb-main", "approved": True},
    {"primary_model": "gpt-4o", "fallback_model": "gpt-4o-mini-experimental", "embedding_model": "local-hash-1536",
     "index_name": "kb-main", "approved": False},
    {"primary_model": "gpt-4o", "fallback_model": "gpt-4o-mini", "embedding_model": "text-embedding-3-large",
     "index_name": "kb-archive", "approved": True},
]


def test_approved_compatible_route_is_selected():
    assert select_route(ROUTES, "gpt-4o", "local-hash-1536", "kb-main") == "gpt-4o-mini"


def test_unapproved_route_is_never_selected():
    routes = [ROUTES[1]]
    assert select_route(routes, "gpt-4o", "local-hash-1536", "kb-main") is None


def test_route_with_a_different_index_or_embedder_is_refused():
    assert select_route(ROUTES, "gpt-4o", "local-hash-1536", "kb-archive") is None
    assert select_route(ROUTES, "gpt-4o", "text-embedding-3-large", "kb-main") is None


def test_a_model_cannot_route_to_itself():
    assert not is_compatible({**ROUTES[0], "fallback_model": "gpt-4o"}, "gpt-4o", "local-hash-1536", "kb-main")


def _ledger(value):
    return {"model_input": Decimal(value)}


def _invoice(*lines):
    return [{"line_id": lid, "resource_type": rt, "billed_amount": amt} for lid, rt, amt in lines]


def test_reconciles_when_billed_matches_ledger():
    result = reconcile(ledger_totals=_ledger("0.2215"), invoice_lines=_invoice(("L1", "model_input", "0.2215")))
    assert result["status"] == "pass"


def test_variance_exactly_at_the_absolute_tolerance_passes():
    # billed 1.00, ledger 0.99: variance 0.01 equals the 0.01 absolute tolerance (inclusive)
    result = reconcile(ledger_totals=_ledger("0.99"), invoice_lines=_invoice(("L1", "model_input", "1.00")))
    assert result["status"] == "pass"


def test_variance_one_cent_over_the_tolerance_fails():
    result = reconcile(ledger_totals=_ledger("0.98"), invoice_lines=_invoice(("L1", "model_input", "1.00")))
    assert result["status"] == "fail"
    assert result["rows"][0]["within_tolerance"] is False


def test_percentage_tolerance_dominates_for_large_amounts_and_is_inclusive():
    ok = reconcile(ledger_totals=_ledger("99.50"), invoice_lines=_invoice(("L1", "model_input", "100.00")))
    bad = reconcile(ledger_totals=_ledger("99.49"), invoice_lines=_invoice(("L1", "model_input", "100.00")))
    assert ok["status"] == "pass"
    assert bad["status"] == "fail"


def test_duplicate_invoice_line_is_counted_once_and_fails_the_run():
    result = reconcile(ledger_totals=_ledger("0.10"),
                       invoice_lines=_invoice(("L1", "model_input", "0.10"), ("L1", "model_input", "0.10")))
    assert result["duplicate_invoice_lines"] == ["L1"]
    assert result["total_billed"] == "0.100000"
    assert result["status"] == "fail"


def test_resource_in_ledger_but_not_billed_is_missing_in_invoice():
    result = reconcile(ledger_totals={"storage": Decimal("0.5")}, invoice_lines=[])
    assert result["missing_in_invoice"] == ["storage"]
    assert result["status"] == "fail"


def test_resource_billed_but_not_in_ledger_is_missing_in_ledger():
    result = reconcile(ledger_totals={}, invoice_lines=_invoice(("L9", "ingestion", "0.20")))
    assert result["missing_in_ledger"] == ["ingestion"]
    assert result["status"] == "fail"


def test_billable_usage_without_cost_lines_fails_the_run():
    result = reconcile(ledger_totals=_ledger("0.10"), invoice_lines=_invoice(("L1", "model_input", "0.10")),
                       usage_missing_cost=2)
    assert result["usage_missing_cost"] == 2
    assert result["status"] == "fail"


def test_allocation_splits_the_pool_exactly_with_largest_remainder_rounding():
    result = allocate_pool(Decimal("0.00001"), {"tn-a": 1, "tn-b": 2})
    assert result == {"tn-a": Decimal("0.000003"), "tn-b": Decimal("0.000007")}
    assert sum(result.values()) == Decimal("0.00001")


def test_allocation_of_the_month_pool_sums_exactly_to_the_pool():
    shares = {"tn-acme": 210, "tn-brightpath": 20, "tn-cobalt": 8, "tn-delta": 3}
    result = allocate_pool(Decimal("0.030000"), shares)
    assert sum(result.values()) == Decimal("0.030000")
    assert result["tn-acme"] > result["tn-brightpath"] > result["tn-delta"]


def test_allocation_with_no_usage_allocates_nothing():
    assert allocate_pool(Decimal("0.03"), {}) == {}
    assert allocate_pool(Decimal("0.03"), {"tn-a": 0}) == {"tn-a": Decimal("0")}


def test_chargeback_footer_shows_the_rounding_residual():
    rows = [{"tenant_id": "tn-a", "product_id": "p", "workflow_id": "w", "resource_type": "model_input",
             "cost_type": "direct_measured", "quantity": "1", "cost": "0.004", "currency": "USD",
             "rate_version": "rc"} for _ in range(3)]
    csv_text = build_chargeback_csv("2026-12", rows)
    assert "# total_unrounded,0.012000,USD" in csv_text
    assert "# total_rounded_cents,0.01,USD" in csv_text
    assert "# rounding_residual,0.002000,USD" in csv_text
    assert csv_text.splitlines()[0].startswith("billing_period,tenant_id")
