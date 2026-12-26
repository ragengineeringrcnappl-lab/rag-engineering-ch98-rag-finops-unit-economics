"""Lower-cost routing. A route is used only when the security owner has approved it AND it is compatible.

Compatible means the fallback model reads the same embedding space and the same index as the primary:
the same embedding_model and the same index_name. Retrieval happens before generation, so a route that
changed the embedder or the index would change which passages are visible. Those routes are refused.
"""

from __future__ import annotations

from typing import Any


def is_compatible(route: dict[str, Any], primary: str, embedding_model: str, index_name: str) -> bool:
    return (
        route["primary_model"] == primary
        and route["fallback_model"] != primary
        and route["embedding_model"] == embedding_model
        and route["index_name"] == index_name
    )


def select_route(routes: list[dict[str, Any]], primary: str, embedding_model: str, index_name: str) -> str | None:
    """Return the fallback model of the first approved, compatible route, or None."""
    for route in sorted(routes, key=lambda r: r["fallback_model"]):
        if route["approved"] and is_compatible(route, primary, embedding_model, index_name):
            return route["fallback_model"]
    return None
