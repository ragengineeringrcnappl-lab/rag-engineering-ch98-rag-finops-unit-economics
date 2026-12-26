"""Token and cost budgets applied to every generation, derived from the signed decision.

Token counts are approximations (about 1.3 tokens per word). They are conservative enough
for budget enforcement. A tokenizer-exact count can replace `approx_tokens` later.
"""

from __future__ import annotations

TOKENS_PER_WORD = 1.3


def approx_tokens(text: str) -> int:
    return max(1, int(len(text.split()) * TOKENS_PER_WORD))


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    limit = max(1, int(max_tokens / TOKENS_PER_WORD))
    return " ".join(text.split()[:limit])


def fit_context(passages: list[dict], max_input_tokens: int) -> list[dict]:
    """Keep whole passages in rank order while they fit. If the first one does not fit, truncate it."""
    kept: list[dict] = []
    used = 0
    for passage in passages:
        cost = approx_tokens(passage["content"])
        if used + cost > max_input_tokens:
            break
        kept.append(passage)
        used += cost
    if not kept and passages:
        first = dict(passages[0])
        first["content"] = truncate_to_tokens(first["content"], max_input_tokens)
        kept = [first]
    return kept


def estimate_cost(input_tokens: int, output_tokens: int, price_in_per_1k: float, price_out_per_1k: float) -> float:
    return round(input_tokens / 1000 * price_in_per_1k + output_tokens / 1000 * price_out_per_1k, 6)
