"""Ingestion agent (data plane). Chunks, embeds and stores one tenant's corpus, then meters the work.

Chunking uses LangChain's recursive splitter, embeddings use the configured provider. Re-ingesting a document
replaces its chunks (idempotent). The run is metered as one usage record with outcome 'ingested'.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.finops.attribution import build_charge
from app.finops.ledger import write_charge
from app.finops.rates import validate_rate_card
from app.db import queries
from app.ingestion.chunking import chunk_text
from app.llm.budget import approx_tokens


def load_corpus(path: str) -> list[dict[str, Any]]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["documents"]


def ingest_tenant(pool, embedder, corpus: list[dict[str, Any]], tenant_id: str, actor: str,
                  policy_version: str | None, embedding_model: str) -> dict[str, Any]:
    started = time.perf_counter()
    docs = [d for d in corpus if d["tenant_id"] == tenant_id]
    chunks_total = 0
    tokens_total = 0
    with pool.connection() as conn:
        with conn.transaction():
            for doc in docs:
                pieces = chunk_text(doc["text"])
                vectors = embedder.embed_documents(pieces)
                digest = hashlib.sha256(doc["text"].encode("utf-8")).hexdigest()
                conn.execute("DELETE FROM data.documents WHERE doc_id = %s", (doc["doc_id"],))
                conn.execute(
                    """INSERT INTO data.documents (doc_id, tenant_id, product_id, title, content_sha256,
                       chunk_count, embedding_model, index_name) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (doc["doc_id"], tenant_id, doc["product_id"], doc["title"], digest, len(pieces),
                     embedding_model, doc["index_name"]),
                )
                for index, (piece, vector) in enumerate(zip(pieces, vectors)):
                    conn.execute(
                        """INSERT INTO data.chunks (doc_id, chunk_index, tenant_id, product_id, index_name, title,
                           content, embedding, embedding_model) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::vector,%s)""",
                        (doc["doc_id"], index, tenant_id, doc["product_id"], doc["index_name"], doc["title"],
                         piece, "[" + ",".join(f"{x:.6f}" for x in vector) + "]", embedding_model),
                    )
                    tokens_total += approx_tokens(piece)
                chunks_total += len(pieces)
        card_row = queries.active_rate_card(conn)
        card = validate_rate_card(card_row["content"])
        product = docs[0]["product_id"] if docs else "unattributed"
        record = {
            "request_id": f"ingest-{tenant_id}-{int(time.time() * 1000)}",
            "tenant_id": tenant_id, "product_id": product, "workflow_id": "unattributed",
            "attribution_status": "partial", "user_id": actor, "model_id": "gpt-4o-mini",
            "embedding_model": embedding_model, "index_name": "kb-main", "input_tokens": 0, "output_tokens": 0,
            "embedding_units": tokens_total, "rerank_units": 0, "retrieval_count": 0,
            "storage_units": str(round(chunks_total / 1000, 6)), "ingested_chunks": chunks_total,
            "network_bytes": 0, "duration_ms": int((time.perf_counter() - started) * 1000),
            "outcome": "ingested", "occurred_at": datetime.now(timezone.utc),
        }
        plan = build_charge(record, card, policy_version)
        charge = write_charge(conn, plan, actor=actor, service_identity="data-plane", policy_version=policy_version)
    return {"tenant_id": tenant_id, "documents": len(docs), "chunks": chunks_total,
            "embedding_tokens": tokens_total, "usage_id": charge["usage_id"], "total_cost": charge["total_cost"],
            "digest": hashlib.sha256(json.dumps([d["doc_id"] for d in docs]).encode()).hexdigest()[:12]}
