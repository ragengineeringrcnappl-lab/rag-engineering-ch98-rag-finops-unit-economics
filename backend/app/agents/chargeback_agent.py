"""Chargeback agent (finance controller). Builds the period export for one tenant or all tenants."""

from __future__ import annotations

from app.db import queries
from app.finops.chargeback import build_chargeback_csv


def export_csv(conn, period: str, tenant_id: str | None = None) -> str:
    return build_chargeback_csv(period, queries.cost_rows(conn, period, tenant_id))
