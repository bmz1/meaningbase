from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["Settings", "get_settings"]

_API_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[3]

_DEV_JWT_SECRET = "dev_b2b2b_jwt_secret_change_me_in_production_32chars!"
_DEV_DB_PASS_MARKER = "onto_dev_pass"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), str(_API_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "meaningbase API"
    environment: Literal["development", "staging", "production"] = "development"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # Internal PostgreSQL 17 (+ pgvector)
    database_url: str = "postgresql+asyncpg://onto:onto_dev_pass@localhost:5432/semantic_ontology"
    database_url_sync: str = (
        "postgresql+psycopg://onto:onto_dev_pass@localhost:5432/semantic_ontology"
    )

    # Valkey (2-Tier Semantic Cache)
    valkey_url: str = "redis://localhost:6379/0"

    # Sample local target DBs
    sample_postgres_dsn: str = (
        "postgresql://onto_readonly:onto_readonly_pass@localhost:5432/sample_airline"
    )
    sample_clickhouse_host: str = "localhost"
    sample_clickhouse_port: int = 8123
    sample_clickhouse_user: str = "ch_readonly"
    sample_clickhouse_password: SecretStr = SecretStr("ch_readonly_pass")
    sample_clickhouse_database: str = "sample_airline_events"

    # Auth: WorkOS AuthKit (Internal) + Scoped B2B2B JWTs
    workos_client_id: str = ""
    studio_api_token: SecretStr = SecretStr("")
    workos_api_key: SecretStr = SecretStr("")
    b2b2b_jwt_secret: SecretStr = SecretStr(_DEV_JWT_SECRET)
    b2b2b_jwt_issuer: str = "semantic-ontology"
    dsn_encryption_key: SecretStr = SecretStr("")

    # Primary Provider: Google AI Studio (Gemini) — OpenRouter / Anthropic / OpenAI / TypeSafe optional
    gemini_api_key: SecretStr = SecretStr("")
    openrouter_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")
    typesafe_api_key: SecretStr = SecretStr("")
    # Any OpenAI-compatible server (LiteLLM proxy, vLLM, Ollama, LM Studio): base URL incl. /v1.
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: SecretStr = SecretStr("")

    llm_model_sql_gen: str = "google-gla:gemini-4-hydrogen"
    llm_model_draft_ontology: str = "google-gla:gemini-4-hydrogen"
    llm_model_fast: str = "google-gla:gemini-4-hydrogen"
    auto_draft_timeout_seconds: int = Field(default=180, ge=15, le=300)

    # Pluggable Decision API (Default: direct Google Gemini Decisions API; also supports OpenRouter & Jev)
    decision_model: str = "gemini-decision-1"
    decision_provider: Literal["gemini", "openrouter", "typesafe"] = "gemini"

    # Embeddings (Default: direct Google Gemini Embedding 2, 1024-dim MRL)
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 1024
    embedding_provider: Literal["gemini", "openrouter", "openai", "openai_compatible"] = "gemini"

    # Ontology retrieval: hybrid search seeds, subgraph pruning, and verified few-shot examples
    retrieval_top_k: int = Field(default=12, ge=1, le=200)
    retrieval_prune_min_items: int = Field(default=40, ge=1, le=100000)
    golden_examples_k: int = Field(default=3, ge=0, le=20)

    # SQL Execution Guardrails
    default_query_row_limit: int = Field(default=500, ge=1, le=50000)
    max_query_row_limit: int = Field(default=5000, ge=1, le=100000)
    query_timeout_seconds: int = Field(default=15, ge=1, le=300)

    @field_validator("openai_compatible_base_url")
    @classmethod
    def _validate_openai_compatible_base_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            raise ValueError("OPENAI_COMPATIBLE_BASE_URL must start with http:// or https://.")
        return url

    @model_validator(mode="after")
    def _validate_security_and_limits(self) -> "Settings":
        if self.default_query_row_limit > self.max_query_row_limit:
            raise ValueError("default_query_row_limit cannot exceed max_query_row_limit.")

        if self.studio_api_token.get_secret_value() and len(self.studio_api_token.get_secret_value()) < 32:
            raise ValueError("STUDIO_API_TOKEN must contain at least 32 characters.")

        if self.environment != "development":
            jwt_secret = self.b2b2b_jwt_secret.get_secret_value()
            if not jwt_secret or jwt_secret == _DEV_JWT_SECRET or len(jwt_secret) < 32:
                raise ValueError(
                    "B2B2B_JWT_SECRET must be set to a strong (>=32 char) non-default secret "
                    f"in {self.environment}."
                )
            if not self.dsn_encryption_key.get_secret_value():
                raise ValueError(
                    f"DSN_ENCRYPTION_KEY must be set in {self.environment}."
                )
            if _DEV_DB_PASS_MARKER in self.database_url:
                raise ValueError(
                    f"DATABASE_URL cannot use the default development password in {self.environment}."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
