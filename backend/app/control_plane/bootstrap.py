"""Loads the synthetic fixtures into the database on first start. Every insert is idempotent (ON CONFLICT DO NOTHING).

Each bootstrap step writes an audit row, so the origin of the initial policy and rate card is on record.
"""

from __future__ import annotations

import json
from pathlib import Path

from psycopg.types.json import Jsonb

from app.audit.store import AuditStore
from app.finops.budget import validate_policy
from app.finops.rates import validate_rate_card


def bootstrap(pool, settings, audit: AuditStore) -> None:
    tenants = json.loads(Path(settings.tenants_fixture_path).read_text(encoding="utf-8"))
    policy = validate_policy(json.loads(Path(settings.policy_bootstrap_path).read_text(encoding="utf-8")))
    card = validate_rate_card(json.loads(Path(settings.rate_card_bootstrap_path).read_text(encoding="utf-8")))
    invoice = json.loads(Path(settings.invoice_fixture_path).read_text(encoding="utf-8"))
    with pool.connection() as conn:
        with conn.transaction():
            for t in tenants["tenants"]:
                conn.execute("INSERT INTO finops.tenants (tenant_id, name, plan, status) VALUES (%s,%s,%s,%s) "
                             "ON CONFLICT (tenant_id) DO NOTHING",
                             (t["tenant_id"], t["name"], t["plan"], t["status"]))
            conn.execute("INSERT INTO finops.tenants (tenant_id, name, plan, status) VALUES "
                         "('unattributed','Unattributed usage (no valid tenant)','n/a','active') "
                         "ON CONFLICT (tenant_id) DO NOTHING")
            conn.execute("INSERT INTO finops.tenants (tenant_id, name, plan, status) VALUES "
                         "('platform','Platform operations','internal','active') ON CONFLICT (tenant_id) DO NOTHING")
            for p in tenants["products"]:
                conn.execute("INSERT INTO finops.products (product_id, tenant_id, name) VALUES (%s,%s,%s) "
                             "ON CONFLICT (product_id) DO NOTHING", (p["product_id"], p["tenant_id"], p["name"]))
                for w in p["workflows"]:
                    conn.execute("INSERT INTO finops.workflows (workflow_id, product_id, name) VALUES (%s,%s,%s) "
                                 "ON CONFLICT (product_id, workflow_id) DO NOTHING",
                                 (w["workflow_id"], p["product_id"], w["name"]))
            conn.execute("INSERT INTO finops.products (product_id, tenant_id, name) VALUES "
                         "('unattributed','unattributed','Unattributed') ON CONFLICT (product_id) DO NOTHING")
            for b in tenants["budgets"]:
                conn.execute("INSERT INTO finops.budgets (tenant_id, period, amount, updated_by) VALUES (%s,%s,%s,'system:bootstrap') "
                             "ON CONFLICT (tenant_id, period) DO NOTHING", (b["tenant_id"], b["period"], b["amount"]))
            for r in tenants["routes"]:
                conn.execute("INSERT INTO finops.model_routes (primary_model, fallback_model, embedding_model, index_name, approved, approved_by) "
                             "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (primary_model, fallback_model) DO NOTHING",
                             (r["primary_model"], r["fallback_model"], r["embedding_model"], r["index_name"],
                              r["approved"], r["approved_by"]))
            for s in tenants["shared_pools"]:
                conn.execute("INSERT INTO finops.shared_pools (period, amount, description) VALUES (%s,%s,%s) "
                             "ON CONFLICT (period) DO NOTHING", (s["period"], s["amount"], s["description"]))
            existing_policy = conn.execute("SELECT 1 FROM finops.policies WHERE status='active'").fetchone()
            if existing_policy is None:
                conn.execute("INSERT INTO finops.policies (version, status, content, created_by, approved_by) "
                             "VALUES (%s,'active',%s,'system:bootstrap','system:bootstrap') ON CONFLICT (version) DO NOTHING",
                             (policy["version"], Jsonb(policy)))
                AuditStore.record_on(conn, request_id=f"bootstrap-{policy['version']}", actor="system:bootstrap",
                                     service_identity="control-plane", resource=f"policy:{policy['version']}",
                                     action="policy.bootstrap", decision="allow", policy_version=policy["version"],
                                     reason="initial active budget policy")
            existing_card = conn.execute("SELECT 1 FROM finops.rate_cards WHERE status='active'").fetchone()
            if existing_card is None:
                conn.execute("INSERT INTO finops.rate_cards (version, status, content, created_by) "
                             "VALUES (%s,'active',%s,'system:bootstrap') ON CONFLICT (version) DO NOTHING",
                             (card["version"], Jsonb(card)))
                AuditStore.record_on(conn, request_id=f"bootstrap-{card['version']}", actor="system:bootstrap",
                                     service_identity="control-plane", resource=f"rate_card:{card['version']}",
                                     action="rate_card.bootstrap", decision="allow", reason="initial active rate card")
            if conn.execute("SELECT 1 FROM finops.provider_invoice_lines WHERE period=%s", (invoice["period"],)).fetchone() is None:
                for line in invoice["lines"]:
                    conn.execute("INSERT INTO finops.provider_invoice_lines (period, line_id, resource_type, billed_amount, currency) "
                                 "VALUES (%s,%s,%s,%s,%s)", (invoice["period"], line["line_id"], line["resource_type"],
                                                             line["billed_amount"], line["currency"]))
