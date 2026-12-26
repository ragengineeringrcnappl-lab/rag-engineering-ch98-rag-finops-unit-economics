"""Rate card: versioned unit prices, and pricing of one usage record into cost lines.

Every cost line carries its cost type, which is one of:
  * direct_measured   : counted by the platform itself (tokens, embedding units, searches, chunks)
  * allocated_shared  : a share of a shared pool (storage, shared platform cost)
  * estimated         : modelled from a proxy (duration for compute, bytes for network, rerank candidates)

Pricing an unknown model or embedding model raises UnknownRateError. Unpriced usage is never
written to the ledger silently.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.finops.money import ZERO, ledger, non_negative, to_decimal

RESOURCE_COST_TYPE: dict[str, str] = {
    "model_input": "direct_measured",
    "model_output": "direct_measured",
    "embedding": "direct_measured",
    "vector_search": "direct_measured",
    "ingestion": "direct_measured",
    "rerank": "estimated",
    "compute": "estimated",
    "network": "estimated",
    "storage": "allocated_shared",
    "shared_platform": "allocated_shared",
}

UNIT_RATE_KEYS = (
    "rerank_per_1k",
    "vector_search_per_1k",
    "compute_per_1k_ms",
    "network_per_gb",
    "storage_per_1k_chunk_month",
    "ingestion_per_1k_chunks",
)


class RateCardError(ValueError):
    """Raised when a rate card is malformed."""


class UnknownRateError(LookupError):
    """Raised when usage refers to a model or embedder with no published rate."""


def validate_rate_card(content: dict[str, Any]) -> dict[str, Any]:
    """Check shape and non-negativity. Returns the card with every rate normalised to a string."""
    for key in ("version", "currency", "model_rates", "embedding_rates", "unit_rates"):
        if key not in content:
            raise RateCardError(f"rate card is missing '{key}'")
    if not str(content["version"]).strip():
        raise RateCardError("rate card version must not be empty")
    normalised: dict[str, Any] = {**content, "model_rates": {}, "embedding_rates": {}, "unit_rates": {}}
    for model, rates in content["model_rates"].items():
        normalised["model_rates"][model] = {
            k: str(non_negative(to_decimal(rates[k]), f"{model}.{k}")) for k in ("input_per_1k", "output_per_1k")
        }
    for model, rates in content["embedding_rates"].items():
        normalised["embedding_rates"][model] = {"per_1k": str(non_negative(to_decimal(rates["per_1k"]), model))}
    for key in UNIT_RATE_KEYS:
        if key not in content["unit_rates"]:
            raise RateCardError(f"unit_rates is missing '{key}'")
        normalised["unit_rates"][key] = str(non_negative(to_decimal(content["unit_rates"][key]), key))
    return normalised


def _add(lines: list[dict], resource: str, quantity: Decimal, unit_rate: Decimal, method: str,
         currency: str, rate_version: str) -> None:
    if quantity <= ZERO:
        return
    quantity = ledger(quantity)
    cost = ledger(quantity * unit_rate)
    lines.append({
        "resource_type": resource,
        "quantity": str(quantity),
        "unit_rate": str(unit_rate),
        "cost": str(cost),
        "currency": currency,
        "cost_type": RESOURCE_COST_TYPE[resource],
        "allocation_method": method,
        "rate_version": rate_version,
    })


def price_usage(usage: dict[str, Any], card: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn one usage record into cost lines. Zero quantities produce no line."""
    version = card["version"]
    currency = card["currency"]
    units = card["unit_rates"]
    model = card["model_rates"].get(usage["model_id"])
    if model is None:
        raise UnknownRateError(f"no published rate for model '{usage['model_id']}'")
    embedder = card["embedding_rates"].get(usage["embedding_model"])
    if embedder is None:
        raise UnknownRateError(f"no published rate for embedding model '{usage['embedding_model']}'")

    lines: list[dict[str, Any]] = []
    thousand = Decimal(1000)
    _add(lines, "model_input", Decimal(usage["input_tokens"]) / thousand,
         to_decimal(model["input_per_1k"]), "metered_tokens", currency, version)
    _add(lines, "model_output", Decimal(usage["output_tokens"]) / thousand,
         to_decimal(model["output_per_1k"]), "metered_tokens", currency, version)
    _add(lines, "embedding", Decimal(usage["embedding_units"]) / thousand,
         to_decimal(embedder["per_1k"]), "metered_embedding_units", currency, version)
    _add(lines, "rerank", Decimal(usage["rerank_units"]) / thousand,
         to_decimal(units["rerank_per_1k"]), "candidate_count", currency, version)
    _add(lines, "vector_search", Decimal(usage["retrieval_count"]) / thousand,
         to_decimal(units["vector_search_per_1k"]), "metered_searches", currency, version)
    _add(lines, "compute", Decimal(usage["duration_ms"]) / thousand,
         to_decimal(units["compute_per_1k_ms"]), "duration_estimate", currency, version)
    _add(lines, "network", Decimal(usage["network_bytes"]) / Decimal(1_000_000_000),
         to_decimal(units["network_per_gb"]), "bytes_estimate", currency, version)
    _add(lines, "storage", to_decimal(usage["storage_units"]),
         to_decimal(units["storage_per_1k_chunk_month"]), "storage_share", currency, version)
    _add(lines, "ingestion", Decimal(usage["ingested_chunks"]) / thousand,
         to_decimal(units["ingestion_per_1k_chunks"]), "metered_chunks", currency, version)
    return lines


def price_model_tokens(card: dict[str, Any], model_id: str, input_tokens: int, output_tokens: int) -> Decimal:
    """Price a token count on one model. Used for the fixed-routing baseline in the evaluation."""
    model = card["model_rates"].get(model_id)
    if model is None:
        raise UnknownRateError(f"no published rate for model '{model_id}'")
    thousand = Decimal(1000)
    return ledger(
        Decimal(input_tokens) / thousand * to_decimal(model["input_per_1k"])
        + Decimal(output_tokens) / thousand * to_decimal(model["output_per_1k"])
    )
