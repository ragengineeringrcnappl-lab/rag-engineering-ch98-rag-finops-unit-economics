"""Routing agent (security owner approves routes; the budget engine uses them).

Returns the approved, index-compatible lower-cost model for a request, or None. It never changes the
index, the embedding model or the access check. It only chooses which generator answers.
"""

from __future__ import annotations

from app.db import queries
from app.finops.routing import select_route


def route_for(conn, *, model_id: str, embedding_model: str, index_name: str) -> str | None:
    return select_route(queries.routes(conn), model_id, embedding_model, index_name)


def list_routes(conn) -> list[dict]:
    return queries.routes(conn)


def upsert_route(conn, route: dict, actor: str) -> None:
    conn.execute(
        """INSERT INTO finops.model_routes (primary_model, fallback_model, embedding_model, index_name, approved, approved_by)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (primary_model, fallback_model) DO UPDATE SET
             embedding_model = EXCLUDED.embedding_model, index_name = EXCLUDED.index_name,
             approved = EXCLUDED.approved, approved_by = EXCLUDED.approved_by""",
        (route["primary_model"], route["fallback_model"], route["embedding_model"], route["index_name"],
         route["approved"], actor if route["approved"] else None),
    )
