"""Attribution agent. Resolves tenant, product and workflow tags against the tenant's registry.

Used by the data plane (LangGraph node `attribution`) and by the telemetry gateway ingestion. A tag the tenant
does not own is replaced by "unattributed" and audited, so tag manipulation is visible. The tenant itself comes
from the verified token, never from a free-text tag.
"""

from __future__ import annotations

from typing import Any

from app.audit.store import AuditStore
from app.db import queries
from app.finops.attribution import resolve_attribution


def resolve(conn, *, request_id: str, actor: str, service_identity: str, tenant_id: str | None,
            product_id: str | None, workflow_id: str | None, registry: dict[str, Any]) -> dict[str, str]:
    result = resolve_attribution(tenant_id=tenant_id, product_id=product_id, workflow_id=workflow_id,
                                 registry=registry)
    if result["attribution_status"] == "tag_rejected":
        AuditStore.record_on(
            conn, request_id=request_id, actor=actor, service_identity=service_identity,
            resource=f"tenant:{tenant_id}", action="attribution.tag_rejected", decision="deny",
            tenant_id=tenant_id, reason=f"claimed product '{product_id}' / workflow '{workflow_id}' not owned by tenant",
        )
    return result


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    with deps.pool.connection() as conn:
        registry = queries.load_registry(conn)
        result = resolve(
            conn, request_id=state["request_id"], actor=state["user_id"], service_identity="data-plane",
            tenant_id=state["tenant_id"], product_id=state.get("product_id"),
            workflow_id=state.get("workflow_id"), registry=registry,
        )
    return {"attribution": result, "product_id": result["product_id"], "workflow_id": result["workflow_id"]}
