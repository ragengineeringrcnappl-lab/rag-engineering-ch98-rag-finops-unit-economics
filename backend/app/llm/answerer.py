"""Answer generation. Two implementations share one async interface:

* ExtractiveAnswerer (default, offline): returns the sentences that best match the question, cited as [n].
  It returns an empty answer when no sentence shares a content term with the question, so the grounding
  gate refuses instead of citing an unrelated sentence.
* AzureChatAnswerer (flag FF_AZURE_CHAT_ENABLED=true): an Azure OpenAI chat deployment through LangChain.
  It is instructed to answer only from the numbered sources and to say so when they do not contain the answer.
"""

from __future__ import annotations

import os
import re
from typing import Protocol

from app.llm.budget import truncate_to_tokens

STOPWORDS = {
    "the", "and", "for", "are", "what", "which", "how", "does", "with", "from", "that", "this",
    "can", "who", "when", "where", "need", "must", "have", "has", "not", "you", "your", "about",
    "long", "many", "much", "after", "before", "under", "into", "their", "they", "will", "there",
}
SYSTEM_PROMPT = (
    "You answer questions for customers of a multi-tenant SaaS product. Use only the numbered sources. "
    "Cite sources inline as [n]. If the sources do not contain the answer, reply that you cannot "
    "find it in the sources you can access. Never guess or use outside knowledge."
)
_WORD = re.compile(r"[a-z0-9]+")


class Answerer(Protocol):
    model_id: str

    async def answer(self, question: str, passages: list[dict], max_output_tokens: int) -> str: ...


class ExtractiveAnswerer:
    model_id = "extractive-local"

    async def answer(self, question: str, passages: list[dict], max_output_tokens: int) -> str:
        if not passages:
            return ""
        terms = {t for t in _WORD.findall(question.lower()) if len(t) > 2 and t not in STOPWORDS}
        candidates: list[tuple[int, int, str, int]] = []
        for number, passage in enumerate(passages, start=1):
            for sentence in re.split(r"(?<=[.!?])\s+", passage["content"]):
                sentence = sentence.strip()
                if not sentence:
                    continue
                overlap = len(terms & set(_WORD.findall(sentence.lower())))
                candidates.append((overlap, -number, sentence, number))
        candidates.sort(reverse=True)
        if not any(c[0] > 0 for c in candidates):
            return ""
        picked = [c for c in candidates[:2] if c[0] > 0]
        text = " ".join(f"{sentence} [{number}]" for _, _, sentence, number in picked)
        return truncate_to_tokens(text, max_output_tokens)


class AzureChatAnswerer:
    def __init__(self):
        from langchain_openai import AzureChatOpenAI

        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        api_key = os.getenv("AZURE_OPENAI_API_KEY")
        if not endpoint or not api_key:
            raise RuntimeError("FF_AZURE_CHAT_ENABLED requires AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY")
        self.model_id = os.getenv("AZURE_CHAT_DEPLOYMENT", "gpt-4o-mini")
        self._llm = AzureChatOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            azure_deployment=self.model_id,
            temperature=0,
        )

    async def answer(self, question: str, passages: list[dict], max_output_tokens: int) -> str:
        from langchain_core.messages import HumanMessage, SystemMessage

        if not passages:
            return ""
        sources = "\n\n".join(f"[{n}] {p['title']}: {p['content']}" for n, p in enumerate(passages, start=1))
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"Question: {question}\n\nSources:\n{sources}"),
        ]
        response = await self._llm.bind(max_tokens=max_output_tokens).ainvoke(messages)
        return str(response.content)


def build_answerer(flags: dict[str, bool]) -> Answerer:
    if flags["azure_chat_enabled"]:
        return AzureChatAnswerer()
    return ExtractiveAnswerer()
