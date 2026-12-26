"""Identity agent (data plane). Reads the verified token claims and checks that the role may ask questions.

Platform roles (finops, finance, auditor, engineer) cannot ask tenant questions. They use the dashboards.
"""

from __future__ import annotations

from typing import Any

QUESTION_ROLES = {"end_user", "tenant_admin", "product_manager"}


async def run(state: dict[str, Any], deps) -> dict[str, Any]:
    claims = state["claims"]
    roles = set(claims.get("roles", []))
    tenant = claims.get("tenant_id", "")
    update = {"tenant_id": tenant, "user_id": claims.get("sub", ""), "roles": sorted(roles)}
    if tenant == "platform" or not (roles & QUESTION_ROLES):
        update.update({"halt": True, "outcome": "denied", "http_status": 403, "reason": "ROLE_NOT_PERMITTED"})
    return update
