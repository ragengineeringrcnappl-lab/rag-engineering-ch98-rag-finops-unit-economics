"""Shared test fixtures. No database or network access is needed for unit tests.

FakeConn imitates the few SQL statements the ledger and audit code run: the ON CONFLICT insert for usage
records, cost-line inserts, audit inserts, and transactions that commit or roll back as a unit.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.finops.attribution import build_charge
from app.finops.rates import validate_rate_card

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures"
CARD = validate_rate_card(json.loads((FIXTURES / "rate_card_v1.json").read_text(encoding="utf-8")))
TENANTS = json.loads((FIXTURES / "tenants.json").read_text(encoding="utf-8"))
POLICY = json.loads((FIXTURES / "budget_policy_v1.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)


def registry() -> dict[str, Any]:
    return {
        "tenants": {t["tenant_id"]: t for t in TENANTS["tenants"]},
        "products": {p["product_id"]: {"tenant_id": p["tenant_id"],
                                       "workflows": [w["workflow_id"] for w in p["workflows"]]}
                     for p in TENANTS["products"]},
    }


def usage(**overrides: Any) -> dict[str, Any]:
    record = {
        "request_id": "req-test-1", "tenant_id": "tn-acme", "product_id": "prod-insights",
        "workflow_id": "wf-qa", "user_id": "end-acme", "model_id": "gpt-4o",
        "embedding_model": "local-hash-1536", "index_name": "kb-main", "input_tokens": 1000,
        "output_tokens": 500, "embedding_units": 30, "rerank_units": 3, "retrieval_count": 1,
        "storage_units": 0, "ingested_chunks": 0, "network_bytes": 0, "duration_ms": 200,
        "outcome": "grounded", "attribution_status": "attributed", "occurred_at": NOW,
    }
    record.update(overrides)
    return record


def charge(**overrides: Any) -> dict[str, Any]:
    return build_charge(usage(**overrides), CARD, policy_version=POLICY["version"])


class FakeResult:
    def __init__(self, rows: list[dict[str, Any]]):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeStore:
    def __init__(self):
        self.usage: dict[tuple, dict] = {}
        self.lines: list[dict] = []
        self.audit: list[tuple] = []
        self.rolled_back = 0
        self.committed = 0


class FakeConn:
    """Stages writes inside transaction() and commits them only when the block exits cleanly."""

    def __init__(self, store: FakeStore | None = None, fail_on_line: int | None = None):
        self.store = store or FakeStore()
        self.fail_on_line = fail_on_line
        self._staged_usage: dict[tuple, dict] = {}
        self._staged_lines: list[dict] = []
        self._staged_audit: list[tuple] = []
        self._line_count = 0

    @contextmanager
    def transaction(self):
        try:
            yield self
        except Exception:
            self._reset()
            self.store.rolled_back += 1
            raise
        else:
            self.store.usage.update(self._staged_usage)
            self.store.lines.extend(self._staged_lines)
            self.store.audit.extend(self._staged_audit)
            self.store.committed += 1
            self._reset()

    def _reset(self):
        self._staged_usage, self._staged_lines, self._staged_audit = {}, [], []
        self._line_count = 0

    def execute(self, sql: str, params: Any = None) -> FakeResult:
        text = " ".join(sql.split())
        if text.startswith("INSERT INTO finops.usage_records"):
            key = (params["tenant_id"], params["request_id"])
            if key in self.store.usage or key in self._staged_usage:
                return FakeResult([])  # ON CONFLICT DO NOTHING
            self._staged_usage[key] = dict(params)
            return FakeResult([{"usage_id": params["usage_id"]}])
        if text.startswith("SELECT usage_id, fingerprint FROM finops.usage_records"):
            key = (params[0], params[1])
            row = self.store.usage.get(key) or self._staged_usage.get(key)
            return FakeResult([{"usage_id": row["usage_id"], "fingerprint": row["fingerprint"]}] if row else [])
        if text.startswith("INSERT INTO finops.cost_lines"):
            self._line_count += 1
            if self.fail_on_line is not None and self._line_count == self.fail_on_line:
                raise RuntimeError("simulated database failure during cost line insert")
            self._staged_lines.append(dict(params))
            return FakeResult([])
        if text.startswith("INSERT INTO audit.events"):
            self._staged_audit.append(tuple(params))
            return FakeResult([])
        raise AssertionError(f"FakeConn does not handle: {text[:80]}")
