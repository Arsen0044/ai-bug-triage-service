from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_env: str = "development"
    app_name: str = "AI Bug Triage Service"
    app_version: str = "2.0.0"
    log_level: str = "INFO"

    # Database (PostgreSQL 16 + pgvector)
    database_url: str = "postgresql+asyncpg://triage:triage_secret@localhost:5432/bug_triage"

    # OpenAI API
    openai_api_key: str = ""
    openai_embedding_model: str = "text-embedding-3-small"
    openai_embedding_dimensions: int = 1536
    openai_triage_model: str = "gpt-4o-mini"

    # Sentry
    sentry_client_secret: str = "SENTRY_SECRET"
    sentry_api_token: str = ""
    sentry_org_slug: str = "demo-org"
    sentry_base_url: str = "https://sentry.io/api/0"

    # Asana
    asana_access_token: str = ""
    asana_project_gid: str = ""
    asana_webhook_secret: str = ""
    asana_hitl_tag_name: str = "[HITL: Перевірити]"
    asana_team_lead_email: str = "teamlead@company.com"
    asana_base_url: str = "https://app.asana.com/api/1.0"

    # Calamari
    calamari_api_key: str = ""
    calamari_base_url: str = "https://company.calamari.io/api"

    # Mathematical model parameters (Section 2.2)
    alpha_semantic: float = Field(default=0.70, ge=0.0, le=1.0)
    theta_dedup_threshold: float = Field(default=0.88, ge=0.0, le=1.0)
    beta_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    tau_confidence_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    weight_llm_severity: float = Field(default=0.50, ge=0.0, le=1.0)
    weight_users: float = Field(default=0.30, ge=0.0, le=1.0)
    weight_prod_env: float = Field(default=0.20, ge=0.0, le=1.0)
    top_k_frames: int = Field(default=10, ge=1, le=50)

    # HTTP client resilience
    http_timeout_seconds: float = Field(default=10.0, gt=0.0)
    http_max_retries: int = Field(default=2, ge=0, le=5)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
