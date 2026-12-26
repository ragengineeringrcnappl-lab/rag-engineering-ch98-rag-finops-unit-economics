"""Tenant-scoped vector retrieval on pgvector, plus an in-memory twin for unit tests.

Every search filters on tenant_id, index_name and embedding_model. Vectors from different embedding models are
never compared. The product filter is applied when the product tag is valid. Otherwise the search still covers
only the caller's tenant.
"""

from __future__ import annotations

import math
from typing import Any


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"


class PgRetriever:
    def __init__(self, pool):
        self.pool = pool

    def search(self, *, tenant_id: str, product_id: str | None, index_name: str, embedding_model: str,
               query_vector: list[float], top_k: int) -> list[dict[str, Any]]:
        literal = _vector_literal(query_vector)
        product_clause = "AND product_id = %(product)s" if product_id and product_id != "unattributed" else ""
        sql = f"""SELECT doc_id, title, content, 1 - (embedding <=> %(vec)s::vector) AS score
                  FROM data.chunks
                  WHERE tenant_id = %(tenant)s AND index_name = %(index)s AND embedding_model = %(model)s
                  {product_clause}
                  ORDER BY embedding <=> %(vec)s::vector
                  LIMIT %(k)s"""
        with self.pool.connection() as conn:
            rows = conn.execute(sql, {"vec": literal, "tenant": tenant_id, "index": index_name,
                                      "model": embedding_model, "product": product_id, "k": top_k}).fetchall()
        return [{"doc_id": r["doc_id"], "title": r["title"], "content": r["content"],
                 "score": round(float(r["score"]), 4)} for r in rows]


class MemoryRetriever:
    """Same contract as PgRetriever, over a list of dicts. Used by unit tests."""

    def __init__(self, chunks: list[dict[str, Any]]):
        self.chunks = chunks

    def search(self, *, tenant_id, product_id, index_name, embedding_model, query_vector, top_k):
        def cos(a, b):
            dot = sum(x * y for x, y in zip(a, b))
            na = math.sqrt(sum(x * x for x in a)) or 1.0
            nb = math.sqrt(sum(y * y for y in b)) or 1.0
            return dot / (na * nb)

        candidates = [c for c in self.chunks
                      if c["tenant_id"] == tenant_id and c["index_name"] == index_name
                      and c["embedding_model"] == embedding_model
                      and (not product_id or product_id == "unattributed" or c["product_id"] == product_id)]
        scored = sorted(candidates, key=lambda c: -cos(query_vector, c["vector"]))[:top_k]
        return [{"doc_id": c["doc_id"], "title": c["title"], "content": c["content"],
                 "score": round(cos(query_vector, c["vector"]), 4)} for c in scored]
