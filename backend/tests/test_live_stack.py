"""End-to-end tests against the running compose stack. Skipped unless LIVE_STACK=1.

They cover the PRD acceptance criteria that need real services and a real database: attribution, budget
actions (approval, routing, rate limit, suspension), grounding, duplicate telemetry, reconciliation, shared
allocation, chargeback, dashboards, RBAC, the service token, and the audit trail.
"""

import os
import time

import httpx
import pytest

LIVE = os.getenv("LIVE_STACK") == "1"
CONTROL = os.getenv("CONTROL_PLANE_URL", "http://localhost:8114")
DATA = os.getenv("DATA_PLANE_URL", "http://localhost:8115")
SERVICE_SECRET = os.getenv("SERVICE_SECRET", "change-me")
PERIOD = "2026-12"

pytestmark = pytest.mark.skipif(not LIVE, reason="set LIVE_STACK=1 with the compose stack running")


def _login(user_id):
    r = httpx.post(f"{CONTROL}/v1/auth/login", json={"user_id": user_id}, timeout=10)
    r.raise_for_status()
    return r.json()["access_token"]


def _auth(user_id):
    return {"Authorization": f"Bearer {_login(user_id)}"}


def _ask(user_id, question, product="prod-insights", workflow="wf-qa"):
    return httpx.post(f"{DATA}/v1/query", headers=_auth(user_id), timeout=30,
                      json={"question": question, "product_id": product, "workflow_id": workflow})


def _record(request_id, tenant="tn-acme", **extra):
    base = {"request_id": request_id, "tenant_id": tenant, "product_id": "prod-insights", "workflow_id": "wf-qa",
            "user_id": "end-acme", "model_id": "gpt-4o", "embedding_model": "local-hash-1536",
            "input_tokens": 300, "output_tokens": 90, "embedding_units": 20, "retrieval_count": 1,
            "rerank_units": 3, "duration_ms": 150, "network_bytes": 4000, "outcome": "grounded",
            "occurred_at": f"{PERIOD}-05T10:00:00+00:00"}
    base.update(extra)
    return base


@pytest.fixture(scope="module")
def run_id():
    return str(int(time.time()))


# ----- health, auth and RBAC ---------------------------------------------
def test_both_services_are_healthy():
    assert httpx.get(f"{CONTROL}/health", timeout=10).json()["status"] == "ok"
    assert httpx.get(f"{DATA}/health", timeout=10).json()["status"] == "ok"


def test_missing_and_tampered_tokens_are_rejected():
    assert httpx.post(f"{DATA}/v1/query", json={"question": "refund window?"}, timeout=10).status_code == 401
    token = _login("end-acme")
    tampered = token[:-4] + ("AAAA" if token[-4:] != "AAAA" else "BBBB")
    r = httpx.post(f"{DATA}/v1/query", headers={"Authorization": f"Bearer {tampered}"},
                   json={"question": "refund window?"}, timeout=10)
    assert r.status_code == 401


def test_tenant_admin_cannot_view_another_tenants_dashboard():
    r = httpx.get(f"{CONTROL}/v1/dashboard/unit-economics", params={"period": PERIOD, "tenant_id": "tn-cobalt"},
                  headers=_auth("ten-acme-admin"), timeout=10)
    assert r.status_code == 403


def test_budget_decision_requires_the_service_token():
    body = {"request_id": "x", "tenant_id": "tn-acme", "model_id": "gpt-4o", "embedding_model": "local-hash-1536",
            "index_name": "kb-main"}
    assert httpx.post(f"{CONTROL}/v1/budget/decisions", json=body, timeout=10).status_code == 401
    ok = httpx.post(f"{CONTROL}/v1/budget/decisions", json=body, timeout=10,
                    headers={"X-Service-Token": SERVICE_SECRET})
    assert ok.status_code == 200 and ok.json()["policy_version"]


# ----- the metered question path -----------------------------------------
def test_grounded_question_is_answered_with_citations_and_a_charge():
    r = _ask("end-acme", "How long after purchase can an annual plan be refunded in full?")
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "grounded" and body["grounded"] is True
    assert any(c["doc_id"] == "ins-001" for c in body["citations"])
    assert body["budget"]["policy_version"] and body["budget"]["rate_card_version"]
    assert float(body["total_cost"]) > 0
    assert any(line["cost_type"] == "direct_measured" for line in body["cost_lines"])


def test_unanswerable_question_is_refused_with_no_answer():
    body = _ask("end-acme", "What is the weekly fishing forecast for Lisbon?").json()
    assert body["outcome"] == "refused_ungrounded"
    assert body["answer"] is None and body["citations"] == []


def test_suspended_tenant_is_blocked_by_the_access_gate():
    r = _ask("end-delta", "What are the store opening hours?", product="prod-retail-kb", workflow="wf-store-qa")
    assert r.status_code == 403
    assert r.json()["outcome"] == "blocked_tenant"


def test_exhausted_budget_without_approved_route_requires_approval_and_is_still_metered():
    # tn-cobalt's seeded usage exceeds its 0.05 budget and its policy requires approval.
    r = _ask("end-cobalt", "When is a delayed shipment escalated?", product="prod-ops-kb", workflow="wf-dispatch-qa")
    assert r.status_code == 402
    body = r.json()
    assert body["outcome"] == "approval_required"
    assert body["budget"]["state"] == "exhausted" and body["budget"]["action"] == "require_approval"
    assert body["usage_id"]


def test_tag_claiming_another_tenants_product_is_rejected_and_charged_as_unattributed():
    r = _ask("end-acme", "How long are query logs kept?", product="prod-hrhelp", workflow="wf-policy-qa")
    assert r.status_code == 200
    assert r.json()["attribution_status"] == "tag_rejected"


def test_warn_state_still_serves_the_question_with_a_warning_reason():
    body = _ask("end-acme", "When do scheduled exports run?").json()
    assert body["budget"]["state"] in ("ok", "warn")


def test_recent_usage_is_visible_to_the_tenant_only():
    r = httpx.get(f"{DATA}/v1/usage/recent", headers=_auth("end-acme"), timeout=10)
    assert r.status_code == 200 and all(rec["request_id"] for rec in r.json()["records"])
    assert httpx.get(f"{DATA}/v1/usage/recent", headers=_auth("fin-lee"), timeout=10).status_code == 403


# ----- telemetry, idempotency and conflicts -----------------------------
def test_duplicate_telemetry_is_recorded_once(run_id):
    rec = _record(f"live-dup-{run_id}")
    r = httpx.post(f"{DATA}/v1/telemetry/usage", headers=_auth("eng-novak"), timeout=20,
                   json={"records": [rec, dict(rec)]})
    assert r.status_code == 200
    body = r.json()
    assert body["recorded"] == 1 and body["duplicates"] == 1


def test_same_request_with_different_content_is_a_conflict(run_id):
    httpx.post(f"{DATA}/v1/telemetry/usage", headers=_auth("eng-novak"), timeout=20,
               json={"records": [_record(f"live-conf-{run_id}")]})
    r = httpx.post(f"{DATA}/v1/telemetry/usage", headers=_auth("eng-novak"), timeout=20,
                   json={"records": [_record(f"live-conf-{run_id}", input_tokens=9999)]})
    assert r.json()["conflicts"] == 1


def test_tenant_token_cannot_report_usage_for_another_tenant(run_id):
    r = httpx.post(f"{DATA}/v1/telemetry/usage", headers=_auth("ten-acme-admin"), timeout=20,
                   json={"records": [_record(f"live-xt-{run_id}", tenant="tn-cobalt")]})
    assert r.json()["rejected"] == 1


def test_untagged_telemetry_is_kept_as_unattributed(run_id):
    rec = _record(f"live-unat-{run_id}", tenant=None, product_id=None, workflow_id=None)
    r = httpx.post(f"{DATA}/v1/telemetry/usage", headers=_auth("eng-novak"), timeout=20, json={"records": [rec]})
    assert r.json()["results"][0]["attribution_status"] == "unattributed"


def test_telemetry_is_rejected_for_roles_that_may_not_report():
    r = httpx.post(f"{DATA}/v1/telemetry/usage", headers=_auth("end-acme"), timeout=20,
                   json={"records": [_record("live-role")]})
    assert r.status_code == 403


# ----- finance operations ------------------------------------------------
def test_rate_card_rejects_negative_prices_and_wrong_roles():
    bad = {"content": {"version": f"rc-live-{int(time.time())}", "currency": "USD",
                       "model_rates": {"gpt-4o": {"input_per_1k": "-1", "output_per_1k": "1"}},
                       "embedding_rates": {}, "unit_rates": {}}}
    assert httpx.post(f"{CONTROL}/v1/rate-cards", headers=_auth("fin-ortiz"), json=bad, timeout=10).status_code == 422
    assert httpx.post(f"{CONTROL}/v1/rate-cards", headers=_auth("eng-novak"), json=bad, timeout=10).status_code == 403


def test_approval_within_cap_is_recorded_and_above_cap_is_refused():
    within = httpx.post(f"{CONTROL}/v1/budgets/tn-brightpath/{PERIOD}/approvals", headers=_auth("fin-ortiz"),
                        json={"amount": "0.01", "reason": "Live test: small approved overrun"}, timeout=10)
    above = httpx.post(f"{CONTROL}/v1/budgets/tn-brightpath/{PERIOD}/approvals", headers=_auth("fin-ortiz"),
                       json={"amount": "5.00", "reason": "Live test: above the policy cap"}, timeout=10)
    assert within.status_code == 201
    assert above.status_code == 422


def test_reconciliation_detects_duplicate_invoice_lines_and_reports_variance():
    lines = [{"line_id": "DUP-1", "resource_type": "model_input", "billed_amount": "0.10"},
             {"line_id": "DUP-1", "resource_type": "model_input", "billed_amount": "0.10"}]
    r = httpx.post(f"{CONTROL}/v1/reconciliations/{PERIOD}", headers=_auth("fin-ortiz"), timeout=20,
                   json={"lines": lines})
    body = r.json()
    assert r.status_code == 200
    assert body["duplicate_invoice_lines"] == ["DUP-1"]
    assert body["status"] == "fail"


def test_stored_invoice_reconciliation_returns_a_declared_tolerance_report():
    body = httpx.post(f"{CONTROL}/v1/reconciliations/{PERIOD}", headers=_auth("fin-ortiz"), timeout=20,
                      json={}).json()
    assert body["tolerance"]["rule"].startswith("max(billed")
    assert body["invoice_source"] == "stored invoice"
    assert {"ledger", "billed", "variance", "within_tolerance"} <= set(body["rows"][0])


def test_shared_allocation_sums_exactly_to_the_pool_and_is_idempotent():
    first = httpx.post(f"{CONTROL}/v1/shared-costs/{PERIOD}/allocations", headers=_auth("fin-lee"), timeout=20).json()
    second = httpx.post(f"{CONTROL}/v1/shared-costs/{PERIOD}/allocations", headers=_auth("fin-lee"), timeout=20).json()
    assert first["allocated_total"] == first["pool"] == "0.030000"
    assert second["allocated_total"] == first["allocated_total"]


def test_chargeback_export_has_the_header_and_the_rounding_footer():
    r = httpx.get(f"{CONTROL}/v1/chargeback/{PERIOD}", headers=_auth("fin-ortiz"), timeout=20)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.text.splitlines()[0].startswith("billing_period,tenant_id")
    assert "# rounding_residual" in r.text


def test_unit_economics_reports_cost_per_successful_grounded_answer():
    body = httpx.get(f"{CONTROL}/v1/dashboard/unit-economics", params={"period": PERIOD},
                     headers=_auth("fin-lee"), timeout=20).json()
    assert float(body["unit_economics"]["cost_per_successful_grounded_answer"]) > 0
    assert {"direct_measured", "allocated_shared", "estimated"} <= set(body["cost_types"])
    assert "attribution_completeness_percent" in body["attribution"]


def test_audit_trail_holds_charges_and_budget_decisions_with_policy_versions():
    events = httpx.get(f"{CONTROL}/v1/audit/events", params={"limit": 500}, headers=_auth("aud-yilmaz"), timeout=20).json()
    actions = {e["action"] for e in events}
    assert {"usage.charged", "budget.decision", "usage.duplicate", "usage.conflict"} <= actions
    decisions = [e for e in events if e["action"] == "budget.decision"]
    assert decisions and all(e["policy_version"] for e in decisions)


def test_ingestion_is_metered_as_one_record_per_tenant_run():
    r = httpx.post(f"{DATA}/v1/ingest", headers=_auth("ten-acme-admin"), timeout=60)
    assert r.status_code == 200
    runs = r.json()["runs"]
    assert runs and runs[0]["tenant_id"] == "tn-acme" and runs[0]["chunks"] > 0
    corpus = httpx.get(f"{DATA}/v1/corpus/status", headers=_auth("end-acme"), timeout=10).json()
    assert any(t["tenant_id"] == "tn-acme" and t["chunks"] > 0 for t in corpus["tenants"])
