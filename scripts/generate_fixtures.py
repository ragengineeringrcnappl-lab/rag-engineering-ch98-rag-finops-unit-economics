"""Generates the synthetic usage telemetry and the synthetic provider invoice for period 2026-12.

Deterministic (seeded). Run from the project root:
    python scripts/generate_fixtures.py

Outputs (SYNTHETIC):
  backend/data/fixtures/usage_telemetry.json        metered events, including duplicates, missing and rejected tags
  backend/data/fixtures/provider_invoice_2026-12.json   provider invoice lines built from the same fixtures
                                                    with a small, declared rounding variance per line

The invoice is generated from the same prices, so it is a consistency fixture, not independent evidence.
Reconciliation tests inject their own variance and duplicates to show the checks fail when they should.
"""

from __future__ import annotations

import json
import random
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.finops.attribution import build_charge, resolve_attribution  # noqa: E402
from app.finops.money import ledger, to_decimal  # noqa: E402
from app.finops.rates import validate_rate_card  # noqa: E402

FIX = ROOT / "backend" / "data" / "fixtures"
PERIOD = "2026-12"
RNG = random.Random(98)


def load(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def stamp(day: int) -> str:
    base = datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(days=day - 1, hours=RNG.randint(0, 22),
                                                                  minutes=RNG.randint(0, 59))
    return base.isoformat()


def record(idx: int, tenant, product, workflow, user, model, emb, day, inp, out, outcome="grounded",
           retrieval=1, duration=None):
    return {
        "request_id": f"req-{PERIOD}-{idx:04d}",
        "tenant_id": tenant,
        "product_id": product,
        "workflow_id": workflow,
        "user_id": user,
        "model_id": model,
        "embedding_model": "local-hash-1536",
        "index_name": "kb-main",
        "input_tokens": inp,
        "output_tokens": out,
        "embedding_units": RNG.randint(18, 40),
        "rerank_units": 3 if retrieval else 0,
        "retrieval_count": retrieval,
        "storage_units": "0",
        "ingested_chunks": 0,
        "network_bytes": RNG.randint(3500, 6500),
        "duration_ms": duration if duration is not None else RNG.randint(140, 260),
        "outcome": outcome,
        "occurred_at": stamp(day),
    }


def build_records() -> list[dict]:
    records: list[dict] = []
    idx = 0

    # tn-acme: 210 metered questions on the premium model (the budget is tight enough to warn near month end).
    acme_users = ["ten-acme-admin", "pm-acme", "end-acme"]
    for _ in range(210):
        idx += 1
        workflow = "wf-qa" if RNG.random() < 0.7 else "wf-summary"
        outcome = "grounded" if RNG.random() < 0.9 else "refused_ungrounded"
        records.append(record(idx, "tn-acme", "prod-insights", workflow, RNG.choice(acme_users), "gpt-4o",
                              None, RNG.randint(1, 26), RNG.randint(300, 420), RNG.randint(80, 120), outcome))
    # Edge cases for attribution, all within tn-acme's sequence.
    records[9] = dict(records[9], product_id=None)                     # missing product tag -> partial
    records[41] = dict(records[41], product_id=None, workflow_id=None)  # both tags missing -> partial
    records[77] = dict(records[77], product_id="prod-hrhelp", workflow_id="wf-policy-qa")  # other tenant's product
    records.append(dict(records[120], tenant_id=None))                  # no tenant at all -> unattributed
    records.append(dict(records[10]))                                    # exact duplicate of records[10]
    records.append(dict(records[50]))                                    # exact duplicate of records[50]
    records.append(dict(records[120]))                                   # duplicate of records[120] (tn-acme)

    # tn-brightpath: 20 questions on the economy model.
    for _ in range(20):
        idx += 1
        records.append(record(idx, "tn-brightpath", "prod-hrhelp", "wf-policy-qa", "end-brightpath",
                              "gpt-4o-mini", None, RNG.randint(1, 26), RNG.randint(250, 350), RNG.randint(60, 100)))

    # tn-cobalt: 8 long dispatch questions. Together they pass the 0.05 budget, so the tenant starts exhausted.
    for _ in range(8):
        idx += 1
        records.append(record(idx, "tn-cobalt", "prod-ops-kb", "wf-dispatch-qa", "end-cobalt", "gpt-4o",
                              None, RNG.randint(1, 26), 1500, 400))

    # tn-delta: history from before the suspension.
    for _ in range(3):
        idx += 1
        records.append(record(idx, "tn-delta", "prod-retail-kb", "wf-store-qa", "end-delta", "gpt-4o-mini",
                              None, RNG.randint(1, 10), 200, 60))

    # Records that are not in the ledger yet because they arrived as duplicates keep their own ids.
    return records


def main() -> None:
    card = validate_rate_card(load("rate_card_v1.json"))
    registry = {
        "tenants": {t["tenant_id"]: t for t in load("tenants.json")["tenants"]},
        "products": {
            p["product_id"]: {"tenant_id": p["tenant_id"], "workflows": [w["workflow_id"] for w in p["workflows"]]}
            for p in load("tenants.json")["products"]
        },
    }
    records = build_records()

    # Price the unique records to build the invoice. Duplicates collapse on (tenant_id, request_id).
    totals: dict[str, Decimal] = {}
    seen: set[tuple] = set()
    for rec in records:
        attr = resolve_attribution(tenant_id=rec["tenant_id"], product_id=rec["product_id"],
                                   workflow_id=rec["workflow_id"], registry=registry)
        key = (attr["tenant_id"], rec["request_id"])
        if key in seen:
            continue
        seen.add(key)
        occurred = datetime.fromisoformat(rec["occurred_at"])
        plan = build_charge({**rec, **attr, "occurred_at": occurred, "attribution_status": attr["attribution_status"]},
                            card, policy_version="budget-policy-2026-12-v1")
        for line in plan["lines"]:
            totals[line["resource_type"]] = totals.get(line["resource_type"], Decimal(0)) + to_decimal(line["cost"])

    pool = to_decimal(load("tenants.json")["shared_pools"][0]["amount"])
    totals["shared_platform"] = pool

    invoice = []
    for n, resource in enumerate(sorted(totals), start=1):
        billed = ledger(totals[resource] * Decimal("1.002"))  # +0.2 percent declared rounding variance
        if resource == "shared_platform":
            billed = pool
        invoice.append({"line_id": f"INV-{PERIOD}-{n:04d}", "resource_type": resource,
                        "billed_amount": str(billed), "currency": "USD"})

    (FIX / "usage_telemetry.json").write_text(json.dumps({
        "_notice": "SYNTHETIC usage telemetry for 2026-12. Includes duplicates, missing tags, a rejected tag and an "
                   "unattributed record on purpose.",
        "period": PERIOD,
        "records": records,
    }, indent=2) + "\n", encoding="utf-8")
    (FIX / "provider_invoice_2026-12.json").write_text(json.dumps({
        "_notice": "SYNTHETIC provider invoice. Built from the synthetic fixtures with +0.2 percent variance.",
        "period": PERIOD,
        "currency": "USD",
        "lines": invoice,
    }, indent=2) + "\n", encoding="utf-8")
    print(f"records={len(records)} unique_keys={len(seen)} resources={sorted(totals)}")


if __name__ == "__main__":
    main()
