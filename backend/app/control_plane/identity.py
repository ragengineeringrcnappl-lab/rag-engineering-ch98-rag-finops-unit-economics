"""Demo identity provider. Issues HMAC-signed tokens for synthetic users listed in identities.json.

In production, replace this with OIDC (for example Microsoft Entra ID) and keep the claim names.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.security.tokens import issue_token

TOKEN_TTL_SECONDS = 3600


def load_identities(path: str) -> dict[str, dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {item["user_id"]: item for item in data["identities"]}


def token_for(identity: dict, secret: str) -> str:
    return issue_token(
        {"sub": identity["user_id"], "name": identity["name"], "tenant_id": identity["tenant_id"],
         "roles": identity["roles"]},
        secret,
        TOKEN_TTL_SECONDS,
    )
