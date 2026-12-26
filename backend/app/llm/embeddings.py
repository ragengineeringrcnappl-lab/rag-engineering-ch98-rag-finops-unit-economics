"""Embedding providers behind one LangChain-compatible interface.

* Azure OpenAI `text-embedding-3-large` (flag FF_AZURE_EMBEDDINGS_ENABLED=true). The model is
  requested with `dimensions=1536` so it fits the pgvector HNSW index limit (2000 dims).
* HashingEmbeddings: an offline, deterministic fallback for local runs and tests. It is
  lexical, not semantic, so answers are weaker. Its vectors are never mixed with Azure vectors:
  every row stores `embedding_model` and every search filters on it.
"""

from __future__ import annotations

import hashlib
import math
import os
import re

from langchain_core.embeddings import Embeddings

_TOKEN = re.compile(r"[a-z0-9]+")


class HashingEmbeddings(Embeddings):
    def __init__(self, dimensions: int = 1536):
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        tokens = _TOKEN.findall(text.lower())
        grams = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        vector = [0.0] * self.dimensions
        for gram in grams:
            value = int.from_bytes(hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "big")
            sign = -1.0 if (value >> 63) & 1 else 1.0
            vector[value % self.dimensions] += sign
        norm = math.sqrt(sum(component * component for component in vector)) or 1.0
        return [component / norm for component in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def build_embedder(settings, flags: dict[str, bool]) -> Embeddings:
    if not flags["azure_embeddings_enabled"]:
        return HashingEmbeddings(settings.embedding_dimensions)

    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    if not endpoint or not api_key:
        raise RuntimeError("FF_AZURE_EMBEDDINGS_ENABLED requires AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY")
    if "text-embedding-3" not in settings.embedding_model_id:
        raise RuntimeError("EMBEDDING_MODEL_ID must name the Azure embedding model when Azure embeddings are on")

    from langchain_openai import AzureOpenAIEmbeddings

    return AzureOpenAIEmbeddings(
        azure_endpoint=endpoint,
        api_key=api_key,
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        azure_deployment=os.getenv("AZURE_EMBEDDING_DEPLOYMENT", "text-embedding-3-large"),
        dimensions=settings.embedding_dimensions,
    )
