"""LangGraph workflow for one metered question:

    identity -> attribution -> budget_gate -> access -> retrieval -> generation -> grounding -> metering -> audit

Any node that sets halt=True (role refused, budget action, control plane unavailable, access refused, empty
retrieval) jumps straight to metering and audit. Every request therefore leaves a usage row and an audit row.
Budget actions can change only the generator model. They never change retrieval, access or grounding.
"""

from __future__ import annotations

import time
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app.agents import (
    access_agent,
    attribution_agent,
    audit_agent,
    budget_gate_agent,
    generation_agent,
    grounding_agent,
    identity_agent,
    metering_agent,
    retrieval_agent,
)
from app.runtime import Deps


class QueryState(TypedDict, total=False):
    request_id: str
    claims: dict[str, Any]
    question: str
    product_id: str | None
    workflow_id: str | None
    top_k: int
    started: float
    tenant_id: str
    user_id: str
    roles: list[str]
    budget: dict[str, Any] | None
    model_id: str | None
    policy_version: str | None
    rate_card_version: str | None
    attribution: dict[str, Any]
    allowed: bool
    passages: list[dict[str, Any]]
    retrieval_count: int
    rerank_units: int
    embedding_units: int
    answer: str | None
    citations: list[dict[str, Any]]
    grounded: bool
    input_tokens: int
    output_tokens: int
    outcome: str
    reason: str
    http_status: int
    halt: bool
    usage_id: str
    total_cost: str
    cost_lines: list[dict[str, Any]]
    charge_status: str
    audited: bool


def _next_or_meter(next_node: str):
    def route(state: QueryState) -> str:
        return "metering" if state.get("halt") else next_node

    return route


def build_query_graph(deps: Deps):
    def wrap(agent):
        async def node(state: QueryState) -> dict:
            return await agent.run(state, deps)

        return node

    graph = StateGraph(QueryState)
    graph.add_node("identity", wrap(identity_agent))
    graph.add_node("budget_gate", wrap(budget_gate_agent))
    graph.add_node("attribution", wrap(attribution_agent))
    graph.add_node("access", wrap(access_agent))
    graph.add_node("retrieval", wrap(retrieval_agent))
    graph.add_node("generation", wrap(generation_agent))
    graph.add_node("grounding", wrap(grounding_agent))
    graph.add_node("metering", wrap(metering_agent))
    graph.add_node("audit", wrap(audit_agent))

    graph.set_entry_point("identity")
    graph.add_conditional_edges("identity", _next_or_meter("attribution"))
    graph.add_conditional_edges("attribution", _next_or_meter("budget_gate"))
    graph.add_conditional_edges("budget_gate", _next_or_meter("access"))
    graph.add_conditional_edges("access", _next_or_meter("retrieval"))
    graph.add_conditional_edges("retrieval", _next_or_meter("generation"))
    graph.add_conditional_edges("generation", _next_or_meter("grounding"))
    graph.add_edge("grounding", "metering")
    graph.add_edge("metering", "audit")
    graph.add_edge("audit", END)
    return graph.compile()


def new_state(request_id: str, claims: dict[str, Any], question: str, product_id: str | None,
              workflow_id: str | None, top_k: int) -> QueryState:
    return {"request_id": request_id, "claims": claims, "question": question, "product_id": product_id,
            "workflow_id": workflow_id, "top_k": top_k, "started": time.perf_counter(), "halt": False,
            "http_status": 200, "outcome": "", "reason": ""}
