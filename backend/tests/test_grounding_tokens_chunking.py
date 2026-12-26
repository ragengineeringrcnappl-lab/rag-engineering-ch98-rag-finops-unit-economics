"""Grounding verification, signed tokens, chunking and the embedding fallback."""

import time
from types import SimpleNamespace

import pytest

from app.agents.grounding_agent import verify
from app.feature_flags import load_flags
from app.ingestion.chunking import chunk_text
from app.llm.budget import fit_context
from app.llm.embeddings import HashingEmbeddings, build_embedder
from app.security.tokens import TokenError, issue_token, verify_token

PASSAGES = [{"doc_id": "a", "title": "A", "content": "x"}, {"doc_id": "b", "title": "B", "content": "y"}]


def test_answer_with_valid_citations_is_grounded_and_citations_are_sorted_unique():
    ok, used = verify("Yes [2]. Also [1] and [2].", PASSAGES)
    assert ok and used == [1, 2]


@pytest.mark.parametrize("answer", ["No citation here.", "Cites a missing source [3].", "Zero [0].", "", None])
def test_answers_without_verifiable_citations_are_refused(answer):
    assert verify(answer, PASSAGES) == (False, [])


def test_no_passages_means_nothing_to_ground_on():
    assert verify("Anything [1].", []) == (False, [])


def test_token_round_trip_and_tamper_and_expiry_are_detected():
    token = issue_token({"sub": "end-acme", "tenant_id": "tn-acme", "roles": ["end_user"]}, "s" * 32, 60)
    assert verify_token(token, "s" * 32)["tenant_id"] == "tn-acme"
    with pytest.raises(TokenError):
        verify_token(token[:-3] + "abc", "s" * 32)
    with pytest.raises(TokenError):
        verify_token(token, "t" * 32)
    with pytest.raises(TokenError):
        verify_token(token, "s" * 32, now=time.time() + 3600)
    with pytest.raises(TokenError):
        verify_token("not-a-token", "s" * 32)


def test_chunks_respect_the_size_limit_and_are_never_empty():
    chunks = chunk_text(("word " * 400).strip())
    assert len(chunks) > 1
    assert all(0 < len(c) <= 500 for c in chunks)


def test_hashing_embedder_is_deterministic_normalised_and_dimensioned():
    e = HashingEmbeddings(1536)
    v = e.embed_query("refund window for annual plans")
    assert len(v) == 1536
    assert abs(sum(x * x for x in v) - 1.0) < 1e-9
    assert v == e.embed_query("refund window for annual plans")
    assert v != e.embed_query("dispatch escalation timing")


def test_azure_embeddings_flag_without_credentials_fails_closed(monkeypatch):
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    settings = SimpleNamespace(embedding_dimensions=1536, embedding_model_id="text-embedding-3-large")
    with pytest.raises(RuntimeError):
        build_embedder(settings, {"azure_embeddings_enabled": True})
    assert isinstance(build_embedder(settings, {"azure_embeddings_enabled": False}), HashingEmbeddings)


def test_feature_flags_default_and_environment_override():
    assert load_flags({})["budget_routing_enabled"] is True
    assert load_flags({"FF_BUDGET_ROUTING_ENABLED": "false"})["budget_routing_enabled"] is False


def test_context_fitting_keeps_rank_order_and_truncates_a_lone_oversized_passage():
    big = {"doc_id": "d", "title": "t", "content": " ".join(["w"] * 2000)}
    kept = fit_context([big], 100)
    assert len(kept) == 1 and len(kept[0]["content"].split()) < 2000
