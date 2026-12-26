"""Grounding agent (data plane). Accepts an answer only when every citation points at a retrieved passage.

An answer with no citation, or with a citation outside the passages, is refused and never returned. The
outcome becomes refused_ungrounded. Grounded answers are the only ones counted as successful outcomes.
"""

from __future__ import annotations

import re
from typing import Any

_CITE = re.compile(r"\[(\d+)\]")


def verify(answer: str | None, passages: list[dict[str, Any]]) -> tuple[bool, list[int]]:
    if not answer or not passages:
        return False, []
    numbers = [int(n) for n in _CITE.findall(answer)]
    if not numbers:
        return False, []
    if any(n < 1 or n > len(passages) for n in numbers):
        return False, []
    return True, sorted(set(numbers))


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    grounded, used = verify(state.get("answer"), state.get("passages", []))
    if not grounded:
        return {"grounded": False, "answer": None, "citations": [], "outcome": "refused_ungrounded",
                "reason": "no verifiable citation to a retrieved passage"}
    citations = [{"number": n, "doc_id": state["passages"][n - 1]["doc_id"],
                  "title": state["passages"][n - 1]["title"]} for n in used]
    return {"grounded": True, "citations": citations, "outcome": "grounded", "reason": "grounded answer"}
