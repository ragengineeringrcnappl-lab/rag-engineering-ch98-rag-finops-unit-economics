"""LangGraph query path with in-memory dependencies.

Checks the PRD acceptance criteria that enforcement must not weaken security or grounding:
the same question gets the same passages, citations and grounding verdict whether the budget is fine,
exhausted with an approved route, or exhausted with no route. Also checks each halt path and the fail-closed rule.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agents import attribution_agent, audit_agent, metering_agent
from app.agents.budget_gate_agent import BudgetUnavailable
from app.data_plane.retriever import MemoryRetriever
from app.finops.attribution import resolve_attribution
from app.llm.answerer import ExtractiveAnswerer
from app.llm.embeddings import HashingEmbeddings
from app.ingestion.chunking import chunk_text
from app.runtime import Deps
from app.workflows.query_graph import build_query_graph, new_state
from tests.helpers import registry

EMB = HashingEmbeddings(1536)
DOCS = {d["doc_id"]: d for d in json.loads(
    (Path(__file__).resolve().parents[1] / "data" / "fixtures" / "tenant_corpus.json").read_text())["documents"]}


def _chunks():
    out = []
    for doc in DOCS.values():
        for i, piece in enumerate(chunk_text(doc["text"])):
            out.append({"doc_id": doc["doc_id"], "tenant_id": doc["tenant_id"], "product_id": doc["product_id"],
                        "index_name": doc["index_name"], "embedding_model": "local-hash-1536", "title": doc["title"],
                        "content": piece, "vector": EMB.embed_documents([piece])[0]})
    return out


class FakeBudget:
    def __init__(self, decision=None, error=None):
        self.decision, self.error, self.calls = decision, error, []

    def decide(self, payload):
        self.calls.append(payload)
        if self.error:
            raise self.error
        return self.decision


class RecordingRetriever(MemoryRetriever):
    def __init__(self, chunks):
        super().__init__(chunks)
        self.calls = []

    def search(self, **kw):
        self.calls.append({k: v for k, v in kw.items() if k != "query_vector"})
        return super().search(**kw)


def _decision(**overrides):
    base = {"tenant_id": "tn-acme", "tenant_status": "active", "period": "2026-12", "budget": "0.500000",
            "approved_overrun": "0.000000", "actual": "0.100000", "forecast": "0.120000", "threshold": "0.400000",
            "state": "ok", "action": "allow", "route_model": None, "policy_version": "budget-policy-2026-12-v1",
            "rate_card_version": "rc-2026-12-a", "reason": "ok", "requests_last_minute": 0,
            "rate_limit_per_minute": 20}
    base.update(overrides)
    return base


@pytest.fixture
def ledger_calls(monkeypatch):
    calls = {"metering": [], "audit": []}

    async def fake_attribution(state, deps):
        result = resolve_attribution(tenant_id=state["tenant_id"], product_id=state.get("product_id"),
                                     workflow_id=state.get("workflow_id"), registry=registry())
        return {"attribution": result, "product_id": result["product_id"], "workflow_id": result["workflow_id"]}

    async def fake_metering(state, deps):
        calls["metering"].append({"outcome": state.get("outcome"), "model": state.get("model_id"),
                                  "halt": state.get("halt")})
        return {"usage_id": "usage-test", "total_cost": "0.000000", "cost_lines": [], "charge_status": "recorded"}

    async def fake_audit(state, deps):
        calls["audit"].append(state.get("outcome"))
        return {"audited": True}

    monkeypatch.setattr(attribution_agent, "run", fake_attribution)
    monkeypatch.setattr(metering_agent, "run", fake_metering)
    monkeypatch.setattr(audit_agent, "run", fake_audit)
    return calls


def _deps(budget, retriever=None):
    settings = SimpleNamespace(primary_model="gpt-4o", embedding_model_id="local-hash-1536", index_name="kb-main",
                               control_plane_url="http://fake", service_secret="x" * 32)
    return Deps(settings=settings, flags={}, pool=None, embedder=EMB, answerer=ExtractiveAnswerer(),
                retriever=retriever or RecordingRetriever(_chunks()), budget_client=budget, audit=None)


def _claims(tenant="tn-acme", roles=("end_user",)):
    return {"sub": "end-acme", "tenant_id": tenant, "roles": list(roles), "name": "t"}


async def _ask_async(budget, question="How long after purchase can an annual plan be refunded in full?",
               tenant="tn-acme", retriever=None, roles=("end_user",)):
    deps = _deps(budget, retriever)
    graph = build_query_graph(deps)
    state = new_state("req-test", _claims(tenant, roles), question, "prod-insights", "wf-qa", 3)
    return await graph.ainvoke(state)


def _ask(*args, **kwargs):
    return asyncio.run(_ask_async(*args, **kwargs))


def test_normal_question_is_grounded_on_the_tenant_document(ledger_calls):
    result = _ask(FakeBudget(_decision()))
    assert result["outcome"] == "grounded"
    assert result["grounded"] is True
    assert any(c["doc_id"] == "ins-001" for c in result["citations"])
    assert result["model_id"] == "gpt-4o"
    assert ledger_calls["metering"][-1]["outcome"] == "grounded"


def test_exhausted_budget_with_approved_route_changes_only_the_model(ledger_calls):
    normal_retriever = RecordingRetriever(_chunks())
    normal = _ask(FakeBudget(_decision()), retriever=normal_retriever)
    routed_retriever = RecordingRetriever(_chunks())
    routed = _ask(FakeBudget(_decision(state="exhausted", action="route_lower_cost",
                                             route_model="gpt-4o-mini")), retriever=routed_retriever)
    assert routed["model_id"] == "gpt-4o-mini" and normal["model_id"] == "gpt-4o"
    assert routed["outcome"] == normal["outcome"] == "grounded"
    assert routed["citations"] == normal["citations"]
    assert routed["answer"] == normal["answer"]
    assert routed_retriever.calls == normal_retriever.calls


def test_exhausted_budget_without_route_requires_approval_and_skips_retrieval(ledger_calls):
    retriever = RecordingRetriever(_chunks())
    result = _ask(FakeBudget(_decision(state="exhausted", action="require_approval")), retriever=retriever)
    assert result["http_status"] == 402
    assert result["outcome"] == "approval_required"
    assert retriever.calls == []
    assert ledger_calls["metering"][-1]["halt"] is True


def test_suspended_tenant_is_denied_whatever_the_budget_says(ledger_calls):
    result = _ask(FakeBudget(_decision(tenant_status="suspended", action="deny")), tenant="tn-delta")
    assert result["http_status"] == 403
    assert result["outcome"] == "blocked_tenant"


def test_control_plane_down_fails_closed_with_503(ledger_calls):
    result = _ask(FakeBudget(error=BudgetUnavailable("control plane unreachable")))
    assert result["http_status"] == 503
    assert result["outcome"] == "budget_unavailable"
    assert result.get("answer") is None
    assert ledger_calls["audit"] == ["budget_unavailable"]


def test_rate_limit_and_queue_actions_map_to_429_and_202(ledger_calls):
    limited = _ask(FakeBudget(_decision(state="exhausted", action="rate_limit")))
    queued = _ask(FakeBudget(_decision(state="exhausted", action="queue")))
    assert (limited["http_status"], limited["outcome"]) == (429, "rate_limited")
    assert (queued["http_status"], queued["outcome"]) == (202, "queued")


def test_a_decision_for_another_tenant_never_reaches_retrieval(ledger_calls):
    retriever = RecordingRetriever(_chunks())
    result = _ask(FakeBudget(_decision(tenant_id="tn-brightpath")), retriever=retriever)
    assert result["http_status"] == 403
    assert retriever.calls == []


def test_tenant_retrieval_never_returns_another_tenants_documents(ledger_calls):
    result = _ask(FakeBudget(_decision()), question="What is the refund window for an annual plan?")
    assert result["citations"], "an answer from the tenant's own documents is expected"
    assert all(DOCS[c["doc_id"]]["tenant_id"] == "tn-acme" for c in result["citations"])


def test_platform_roles_cannot_ask_tenant_questions(ledger_calls):
    result = _ask(FakeBudget(_decision()), tenant="platform", roles=("finops_analyst",))
    assert result["http_status"] == 403
    assert result["outcome"] == "denied"


def test_no_evidence_is_refused_not_answered(ledger_calls):
    empty = MemoryRetriever([])
    result = _ask(FakeBudget(_decision()), retriever=empty)
    assert result["outcome"] == "refused_ungrounded"
    assert result["grounded"] is False
    assert result["answer"] is None
