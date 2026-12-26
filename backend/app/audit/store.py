"""Append-only audit trail. The database trigger in db/schema.sql rejects UPDATE and DELETE.

Every charge, every budget enforcement action and every attribution rejection leaves a row with the
policy version and a reason. Rows never contain question text or document content: questions are stored
only as a SHA-256 hash.

`record_on(conn, ...)` writes inside the caller's transaction, so a charge and its audit row commit or
roll back together.
"""

from __future__ import annotations

import hashlib
from typing import Any

from psycopg.types.json import Jsonb


def question_hash(question: str | None) -> str | None:
    return hashlib.sha256(question.encode("utf-8")).hexdigest() if question else None


class AuditStore:
    def __init__(self, pool):
        self.pool = pool

    def record(self, **event: Any) -> None:
        with self.pool.connection() as conn:
            self.record_on(conn, **event)

    @staticmethod
    def record_on(
        conn,
        *,
        request_id: str,
        actor: str,
        service_identity: str,
        resource: str,
        action: str,
        decision: str,
        tenant_id: str | None = None,
        policy_version: str | None = None,
        reason: str | None = None,
        detail: dict | None = None,
    ) -> None:
        conn.execute(
            """INSERT INTO audit.events
               (request_id, actor, tenant_id, service_identity, resource, action, decision,
                policy_version, reason, detail)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (request_id, actor, tenant_id, service_identity, resource, action, decision,
             policy_version, reason, Jsonb(detail or {})),
        )

    def list_events(self, limit: int = 100, tenant_id: str | None = None) -> list[dict]:
        with self.pool.connection() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT * FROM audit.events WHERE tenant_id = %s ORDER BY id DESC LIMIT %s",
                    (tenant_id, limit),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM audit.events ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
        for row in rows:
            row["event_time"] = row["event_time"].isoformat()
        return rows
