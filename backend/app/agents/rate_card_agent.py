"""Rate card agent (FinOps analyst and finance controller). Owns the versioned unit prices.

A new card is a draft until activated. Activation retires the previous active card. Records ingested after
activation are priced with the new card; earlier records keep the rate_version they were written with.
"""

from __future__ import annotations

from typing import Any

from app.db import queries
from app.finops.rates import validate_rate_card


def create(conn, content: dict[str, Any], actor: str, activate: bool) -> dict[str, Any]:
    card = validate_rate_card(content)
    existing = conn.execute("SELECT 1 FROM finops.rate_cards WHERE version = %s", (card["version"],)).fetchone()
    if existing:
        raise ValueError(f"rate card version '{card['version']}' already exists")
    queries.insert_rate_card(conn, card["version"], card, actor, activate)
    return {"version": card["version"], "status": "active" if activate else "draft"}


def active(conn) -> dict[str, Any] | None:
    card = queries.active_rate_card(conn)
    if card is None:
        return None
    return validate_rate_card(card["content"])


def listing(conn) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT version, status, created_by, created_at FROM finops.rate_cards ORDER BY created_at").fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out
