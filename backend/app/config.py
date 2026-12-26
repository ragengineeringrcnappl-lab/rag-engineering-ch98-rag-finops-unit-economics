"""Runtime configuration, loaded from environment variables (12-factor style).

Every secret has a development default so `docker compose up` works out of the box.
`validate()` refuses those defaults when ENVIRONMENT=production.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEV_SECRET_MARKER = "change-me"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    service_name: str
    environment: str
    database_url: str
    identity_secret: str
    service_secret: str
    control_plane_url: str
    control_plane_timeout_seconds: float
    embedding_model_id: str
    embedding_dimensions: int
    primary_model: str
    index_name: str
    corpus_path: str
    identity_fixture_path: str
    tenants_fixture_path: str
    policy_bootstrap_path: str
    rate_card_bootstrap_path: str
    invoice_fixture_path: str
    seed_telemetry_path: str
    seed_on_start: bool
    demo_identity_enabled: bool

    def validate(self) -> None:
        if self.environment != "production":
            return
        for name, value in (("IDENTITY_SECRET", self.identity_secret), ("SERVICE_SECRET", self.service_secret)):
            if value == DEV_SECRET_MARKER or len(value) < 32:
                raise RuntimeError(f"{name} must be a strong secret (32+ chars) in production")
        if self.demo_identity_enabled:
            raise RuntimeError("DEMO_IDENTITY_ENABLED must be false in production")


def load_settings() -> Settings:
    settings = Settings(
        service_name=os.getenv("SERVICE_NAME", "data-plane"),
        environment=os.getenv("ENVIRONMENT", "development"),
        database_url=os.getenv("DATABASE_URL", "postgresql://finops:finops@localhost:5432/finops"),
        identity_secret=os.getenv("IDENTITY_SECRET", DEV_SECRET_MARKER),
        service_secret=os.getenv("SERVICE_SECRET", DEV_SECRET_MARKER),
        control_plane_url=os.getenv("CONTROL_PLANE_URL", "http://localhost:8001"),
        control_plane_timeout_seconds=float(os.getenv("CONTROL_PLANE_TIMEOUT_SECONDS", "1.0")),
        embedding_model_id=os.getenv("EMBEDDING_MODEL_ID", "local-hash-1536"),
        embedding_dimensions=int(os.getenv("EMBEDDING_DIMENSIONS", "1536")),
        primary_model=os.getenv("PRIMARY_MODEL", "gpt-4o"),
        index_name=os.getenv("INDEX_NAME", "kb-main"),
        corpus_path=os.getenv("CORPUS_PATH", "/app/data/fixtures/tenant_corpus.json"),
        identity_fixture_path=os.getenv("IDENTITY_FIXTURE_PATH", "/app/data/fixtures/identities.json"),
        tenants_fixture_path=os.getenv("TENANTS_FIXTURE_PATH", "/app/data/fixtures/tenants.json"),
        policy_bootstrap_path=os.getenv("POLICY_BOOTSTRAP_PATH", "/app/data/fixtures/budget_policy_v1.json"),
        rate_card_bootstrap_path=os.getenv("RATE_CARD_BOOTSTRAP_PATH", "/app/data/fixtures/rate_card_v1.json"),
        invoice_fixture_path=os.getenv("INVOICE_FIXTURE_PATH", "/app/data/fixtures/provider_invoice_2026-12.json"),
        seed_telemetry_path=os.getenv("SEED_TELEMETRY_PATH", "/app/data/fixtures/usage_telemetry.json"),
        seed_on_start=_env_bool("SEED_ON_START", False),
        demo_identity_enabled=_env_bool("DEMO_IDENTITY_ENABLED", True),
    )
    settings.validate()
    return settings
