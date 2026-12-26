"""Retrieval agent (data plane). One tenant-scoped vector search. Counts as one retrieval for metering."""

from __future__ import annotations

from typing import Any

from app.llm.budget import approx_tokens


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    query_vector = deps.embedder.embed_query(state["question"])
    passages = deps.retriever.search(
        tenant_id=state["tenant_id"],
        product_id=state.get("attribution", {}).get("product_id"),
        index_name=deps.settings.index_name,
        embedding_model=deps.settings.embedding_model_id,
        query_vector=query_vector,
        top_k=state.get("top_k", 3),
    )
    return {
        "passages": passages,
        "retrieval_count": 1,
        "rerank_units": len(passages),
        "embedding_units": approx_tokens(state["question"]),
    }
