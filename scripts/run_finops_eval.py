"""Evaluation of the running stack. Writes docs/evaluation/finops-eval.json and finops-evaluation.md.

Requires the compose stack (ports 8114 and 8115) and httpx. Run from the project root:
    python scripts/run_finops_eval.py

What it measures (live, on the stack):
  * the fixed workload (backend/data/fixtures/eval_queries.json) asked by real tenant users
  * budget-aware routing actual cost versus fixed premium-model cost for the same token counts
  * grounding quality for answerable and unanswerable questions, by model used
  * breach rate of budget decisions, attribution completeness, unit cost per grounded answer
  * reconciliation variance after period close, and forecast error on a back-test of the telemetry fixture
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.finops.attribution import build_charge, resolve_attribution  # noqa: E402
from app.finops.budget import forecast_spend  # noqa: E402
from app.finops.money import ledger, to_decimal  # noqa: E402
from app.finops.rates import price_model_tokens, validate_rate_card  # noqa: E402

CONTROL = "http://localhost:8114"
DATA = "http://localhost:8115"
PERIOD = "2026-12"
FIX = ROOT / "backend" / "data" / "fixtures"
OUT = ROOT / "docs" / "evaluation"


def token(user: str) -> str:
    r = httpx.post(f"{CONTROL}/v1/auth/login", json={"user_id": user}, timeout=10)
    r.raise_for_status()
    return r.json()["access_token"]


def main() -> None:
    fin = token("fin-lee")
    ortiz = token("fin-ortiz")
    card = validate_rate_card(httpx.get(f"{CONTROL}/v1/rate-cards/active",
                                        headers={"Authorization": f"Bearer {fin}"}, timeout=10).json())
    queries = json.loads((FIX / "eval_queries.json").read_text(encoding="utf-8"))["queries"]

    rows = []
    for q in queries:
        tok = token(q["user_id"])
        r = httpx.post(f"{DATA}/v1/query", timeout=30, headers={"Authorization": f"Bearer {tok}"},
                       json={"question": q["question"], "product_id": q["product_id"], "workflow_id": q["workflow_id"]})
        body = r.json()
        cited = {c["doc_id"] for c in body.get("citations", [])}
        rows.append({
            "id": q["id"], "tenant": q["user_id"], "http": r.status_code, "outcome": body.get("outcome"),
            "model": body.get("model_id"), "input_tokens": body.get("input_tokens", 0),
            "output_tokens": body.get("output_tokens", 0), "cost": body.get("total_cost", "0"),
            "budget_state": (body.get("budget") or {}).get("state"),
            "budget_action": (body.get("budget") or {}).get("action"),
            "attribution": body.get("attribution_status"), "expect_doc": q["expect_doc"],
            "expected_doc_cited": bool(q["expect_doc"] and q["expect_doc"] in cited),
        })

    served = [x for x in rows if x["http"] == 200]
    answerable = [x for x in served if x["expect_doc"]]
    unanswerable = [x for x in served if not x["expect_doc"]]
    decisions = [x for x in rows if x["budget_state"]]
    breach = [x for x in decisions if x["budget_state"] in ("warn", "exhausted")]

    actual = sum((to_decimal(x["cost"]) for x in served), Decimal(0))
    fixed = sum((price_model_tokens(card, "gpt-4o", x["input_tokens"], x["output_tokens"]) for x in served),
                Decimal(0))
    routed = [x for x in served if x["model"] and x["model"] != "gpt-4o"]

    dash = httpx.get(f"{CONTROL}/v1/dashboard/unit-economics", params={"period": PERIOD},
                     headers={"Authorization": f"Bearer {fin}"}, timeout=20).json()

    alloc = httpx.post(f"{CONTROL}/v1/shared-costs/{PERIOD}/allocations",
                       headers={"Authorization": f"Bearer {fin}"}, timeout=20).json()
    recon = httpx.post(f"{CONTROL}/v1/reconciliations/{PERIOD}", headers={"Authorization": f"Bearer {ortiz}"},
                       json={}, timeout=20).json()
    max_variance_pct = max(
        (abs(Decimal(r["variance"])) / Decimal(r["billed"]) * 100 for r in recon["rows"] if Decimal(r["billed"]) > 0),
        default=Decimal(0),
    )

    # Forecast back-test on the synthetic telemetry: forecast at day 15 against the month-end actual.
    tenants = json.loads((FIX / "tenants.json").read_text(encoding="utf-8"))
    registry = {"tenants": {t["tenant_id"]: t for t in tenants["tenants"]},
                "products": {p["product_id"]: {"tenant_id": p["tenant_id"],
                                               "workflows": [w["workflow_id"] for w in p["workflows"]]}
                             for p in tenants["products"]}}
    telemetry = json.loads((FIX / "usage_telemetry.json").read_text(encoding="utf-8"))["records"]
    daily = Counter()
    seen = set()
    for rec in telemetry:
        attr = resolve_attribution(tenant_id=rec["tenant_id"], product_id=rec["product_id"],
                                   workflow_id=rec["workflow_id"], registry=registry)
        key = (attr["tenant_id"], rec["request_id"])
        if key in seen:
            continue
        seen.add(key)
        when = datetime.fromisoformat(rec["occurred_at"])
        plan = build_charge({**rec, **attr, "occurred_at": when}, card, None)
        daily[when.day] += sum(to_decimal(line["cost"]) for line in plan["lines"])
    total_month = sum(daily.values(), Decimal(0))
    cum15 = sum((v for d, v in daily.items() if d <= 15), Decimal(0))
    forecast15 = forecast_spend(cum15, 15, 31)
    forecast_error_pct = abs(forecast15 - total_month) / total_month * 100 if total_month else Decimal(0)

    summary = {
        "period": PERIOD,
        "workload": {"questions": len(rows), "served_200": len(served), "http_codes": dict(Counter(x["http"] for x in rows))},
        "quality": {
            "answerable_served": len(answerable),
            "answerable_expected_doc_cited": sum(1 for x in answerable if x["expected_doc_cited"]),
            "unanswerable_served": len(unanswerable),
            "unanswerable_refused": sum(1 for x in unanswerable if x["outcome"] == "refused_ungrounded"),
            "grounded_by_model": {m: sum(1 for x in served if x["model"] == m and x["outcome"] == "grounded")
                                  for m in sorted({x["model"] for x in served if x["model"]})},
        },
        "routing": {
            "budget_aware_actual_cost": str(ledger(actual)),
            "fixed_premium_cost_same_tokens": str(ledger(fixed)),
            # Only meaningful when routing actually happened. The actual figure includes retrieval,
            # rerank and unit lines; the counterfactual prices model tokens only, so it is not like-for-like.
            "saving_percent": (str(ledger((fixed - actual) / fixed * 100))
                               if routed and fixed else None),
            "routed_answers": len(routed),
            "comparison_note": "actual includes non-model lines; counterfactual is model tokens only",
            "budget_actions": dict(Counter(x["budget_action"] for x in decisions)),
        },
        "breach_rate_percent": str(ledger(Decimal(len(breach)) / Decimal(len(decisions)) * 100)) if decisions else "0",
        "attribution": {
            "workload_attributed_percent": str(ledger(Decimal(sum(1 for x in rows if x["attribution"] == "attributed")) / Decimal(len(rows)) * 100)),
            "period_completeness_percent": dash["attribution"]["attribution_completeness_percent"],
        },
        "unit_economics": dash["unit_economics"],
        "reconciliation": {
            "status_after_close": recon["status"],
            "total_ledger": recon["total_ledger"], "total_billed": recon["total_billed"],
            "total_variance": recon["total_variance"],
            "max_resource_variance_percent_of_billed": str(ledger(max_variance_pct)),
            "shared_allocation_total": alloc.get("allocated_total"),
        },
        "forecast_backtest": {
            "month_end_actual": str(ledger(total_month)),
            "forecast_at_day_15": str(forecast15),
            "error_percent": str(ledger(forecast_error_pct)),
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "finops-eval.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
