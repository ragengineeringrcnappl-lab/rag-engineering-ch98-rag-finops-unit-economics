"""Attribution: tenant, product and workflow tags. Tag manipulation is rejected, gaps are marked, nothing is dropped."""

import pytest

from app.finops.attribution import build_charge, fingerprint, resolve_attribution, usage_id_for
from tests.helpers import CARD, POLICY, registry, usage


def _resolve(**kw):
    base = {"tenant_id": "tn-acme", "product_id": "prod-insights", "workflow_id": "wf-qa", "registry": registry()}
    base.update(kw)
    return resolve_attribution(**base)


def test_fully_tagged_record_is_attributed():
    result = _resolve()
    assert result == {"tenant_id": "tn-acme", "product_id": "prod-insights", "workflow_id": "wf-qa",
                      "attribution_status": "attributed"}


def test_missing_product_is_partial_and_marked_unattributed():
    result = _resolve(product_id=None)
    assert result["attribution_status"] == "partial"
    assert result["product_id"] == "unattributed"
    assert result["workflow_id"] == "unattributed"


def test_missing_workflow_is_partial_but_keeps_the_product():
    result = _resolve(workflow_id=None)
    assert result["attribution_status"] == "partial"
    assert result["product_id"] == "prod-insights"


def test_tenant_claiming_another_tenants_product_is_tag_rejected():
    result = _resolve(product_id="prod-hrhelp", workflow_id="wf-policy-qa")
    assert result["attribution_status"] == "tag_rejected"
    assert result["product_id"] == "unattributed"
    assert result["tenant_id"] == "tn-acme"


def test_workflow_that_belongs_to_another_product_is_tag_rejected():
    result = _resolve(workflow_id="wf-policy-qa")
    assert result["attribution_status"] == "tag_rejected"
    assert result["workflow_id"] == "unattributed"


def test_unknown_product_is_tag_rejected():
    assert _resolve(product_id="prod-made-up")["attribution_status"] == "tag_rejected"


def test_missing_tenant_is_unattributed_not_dropped():
    result = _resolve(tenant_id=None)
    assert result["attribution_status"] == "unattributed"
    assert result["tenant_id"] == "unattributed"


def test_unknown_tenant_is_unattributed():
    assert _resolve(tenant_id="tn-ghost")["attribution_status"] == "unattributed"


def test_product_without_workflow_tag_when_product_unknown_stays_partial():
    result = _resolve(product_id=None, workflow_id="wf-qa")
    assert result["attribution_status"] == "partial"


def test_usage_id_is_deterministic_per_tenant_and_request():
    assert usage_id_for("tn-acme", "req-1") == usage_id_for("tn-acme", "req-1")
    assert usage_id_for("tn-acme", "req-1") != usage_id_for("tn-brightpath", "req-1")


def test_identical_records_have_identical_fingerprints_and_changed_records_do_not():
    a = build_charge(usage(attribution_status="attributed"), CARD, POLICY["version"])["usage"]["fingerprint"]
    b = build_charge(usage(attribution_status="attributed"), CARD, POLICY["version"])["usage"]["fingerprint"]
    c = build_charge(usage(attribution_status="attributed", input_tokens=999),
                     CARD, POLICY["version"])["usage"]["fingerprint"]
    assert a == b
    assert a != c
    assert fingerprint({"x": 1}) == fingerprint({"x": 1})


def test_every_cost_line_carries_the_record_attribution():
    plan = build_charge(usage(attribution_status="attributed"), CARD, POLICY["version"])
    assert plan["lines"]
    assert all(l["tenant_id"] == "tn-acme" and l["product_id"] == "prod-insights" for l in plan["lines"])
    assert all(l["billing_period"] == "2026-12" for l in plan["lines"])


@pytest.mark.parametrize("bad_outcome", ["maybe", "", "GROUNDED"])
def test_unknown_outcome_is_refused(bad_outcome):
    with pytest.raises(ValueError):
        build_charge(usage(outcome=bad_outcome), CARD, POLICY["version"])
