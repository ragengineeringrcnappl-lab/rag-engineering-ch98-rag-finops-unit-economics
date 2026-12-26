"""Generation agent (data plane). Produces an answer from the retrieved passages with the selected model.

The offline answerer is extractive. It bills at the selected model's published rate, so the cost
math is real while the text is not produced by that model. FF_AZURE_CHAT_ENABLED switches to Azure OpenAI.
"""

from __future__ import annotations

from typing import Any

from app.llm.budget import approx_tokens, fit_context

MAX_INPUT_TOKENS = 1200
MAX_OUTPUT_TOKENS = 200


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    passages = fit_context(state.get("passages", []), MAX_INPUT_TOKENS)
    if not passages:
        return {"passages": [], "answer": None, "input_tokens": 0, "output_tokens": 0}
    answer = await deps.answerer.answer(state["question"], passages, MAX_OUTPUT_TOKENS)
    input_tokens = approx_tokens(state["question"]) + sum(approx_tokens(p["content"]) for p in passages)
    return {"passages": passages, "answer": answer, "input_tokens": input_tokens,
            "output_tokens": approx_tokens(answer) if answer else 0}
