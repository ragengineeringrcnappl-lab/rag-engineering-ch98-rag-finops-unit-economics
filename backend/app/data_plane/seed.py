"""Demo seeding for an empty database. Loads the synthetic usage telemetry and the tenant corpus once.

Only runs when SEED_ON_START=true and the tables are empty, so restarts never duplicate usage. Duplicate
telemetry inside the fixture is de-duplicated by the ledger, which is the point of the demo.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from app.agents import ingestion_agent, telemetry_agent


def seed(pool, settings, embedder) -> dict:
    report: dict = {"telemetry": None, "ingestion": []}
    with pool.connection() as conn:
        usage_rows = conn.execute("SELECT COUNT(*) AS n FROM finops.usage_records").fetchone()["n"]
        docs_rows = conn.execute("SELECT COUNT(*) AS n FROM data.documents").fetchone()["n"]
        policy_row = conn.execute("SELECT version FROM finops.policies WHERE status = 'active'").fetchone()
    policy_version = policy_row["version"] if policy_row else None

    if usage_rows == 0 and Path(settings.seed_telemetry_path).exists():
        raw = json.loads(Path(settings.seed_telemetry_path).read_text(encoding="utf-8"))["records"]
        records = [{**r, "occurred_at": datetime.fromisoformat(r["occurred_at"])} for r in raw]
        report["telemetry"] = telemetry_agent.ingest(pool, "seed:telemetry", {"platform_engineer"}, "platform",
                                                     records, policy_version)
    if docs_rows == 0 and Path(settings.corpus_path).exists():
        corpus = ingestion_agent.load_corpus(settings.corpus_path)
        for tenant_id in sorted({d["tenant_id"] for d in corpus}):
            report["ingestion"].append(
                ingestion_agent.ingest_tenant(pool, embedder, corpus, tenant_id, "seed:ingestion",
                                              policy_version, settings.embedding_model_id))
    return report
