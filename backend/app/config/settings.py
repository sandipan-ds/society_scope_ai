"""Application configuration loaded from environment variables / .env.

Env files are read from both the repo root (`../.env`, e.g. shared API keys)
and `backend/.env` (app-specific config); the backend file wins on conflicts.
Paths are resolved relative to the current working directory, which is the
repo root for scripts and `backend/` for the running app/tests.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = Field(default="Society Scope AI")
    app_version: str = Field(default="0.1.0")
    app_env: str = Field(default="local")

    jwt_secret_key: str = Field(default="change-me-in-prod")
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=60)

    allow_dev_password_placeholders: bool = Field(default=True)
    jwt_issuer: str = Field(default="society-scope-ai")
    jwt_audience: str = Field(default="society-scope-api")
    cors_allowed_origins: list[str] = Field(
        default=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "null",
        ]
    )
    max_upload_bytes: int = Field(default=10 * 1024 * 1024)
    rate_limit_enabled: bool = Field(default=True)
    rate_limit_login_per_min: int = Field(default=15)
    rate_limit_chat_per_min: int = Field(default=40)
    rate_limit_upload_per_min: int = Field(default=10)

    upload_dir: str = Field(default="data/uploads")
    chroma_dir: str = Field(default="data/chroma")
    sample_docs_dir: str = Field(default="data/sample_docs")
    app_state_dir: str = Field(default="data/app_state")
    evidence_dir: str = Field(default="data/evidence")
    models_dir: str = Field(default="data/models")
    members_data_file: str = Field(
        default="data/members_data/Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx"
    )

    # Base recurring maintenance charge per month, before fines (docs/04_DB_SCHEMA.md).
    base_maintenance_charge: float = Field(default=3500.0)

    # ONNX embedding threads. Keep 1 at runtime (deterministic query-time
    # floating point). scripts/reembed_multilingual.py raises it for bulk
    # ingestion throughput — stored vectors are constants afterwards.
    embedding_num_threads: int = Field(default=1)

    # LLM. Used ONLY for public document answers — private account data is
    # never sent to any LLM. Provider: "openrouter" | "nim" | "ollama".
    # Deployment chain (provider=nim): NIM primary -> NIM fallback ->
    # OpenRouter free models -> deterministic composer.
    llm_enabled: bool = Field(default=True)
    llm_provider: str = Field(default="openrouter")
    openrouter_api_key: str = Field(default="", validation_alias="OPENROUTER_API_KEY_1")
    openrouter_base_url: str = Field(
        default="https://openrouter.ai/api/v1", validation_alias="OPENROUTER_BASE_URL"
    )
    llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("OPENROUTER_MODEL", "OPENROUTER_RUBRIC_MODEL"),
    )
    nim_api_key: str = Field(default="", validation_alias="NVIDIA_NIM_KEY_1")
    nim_base_url: str = Field(
        default="https://integrate.api.nvidia.com/v1", validation_alias="NVIDIA_NIM_BASE_URL"
    )
    nim_model: str = Field(default="", validation_alias="NVIDIA_NIM_MODEL")
    nim_fallback_model: str = Field(
        default="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        validation_alias="NVIDIA_NIM_FALLBACK_MODEL",
    )
    openrouter_free_models: list[str] = Field(
        default=[
            "google/gemma-4-26b-a4b-it:free",
            "google/gemma-4-31b-it:free",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        ]
    )
    ollama_base_url: str = Field(default="http://localhost:11434/v1")
    ollama_model: str = Field(default="")

    # Notifications. With no provider credentials set, messages go to the dev
    # outbox (data/app_state/outbox.jsonl) — full demo without real sending.
    smtp_host: str = Field(default="")
    smtp_port: int = Field(default=587)
    smtp_user: str = Field(default="")
    smtp_password: str = Field(default="")
    smtp_from: str = Field(default="")
    twilio_sid: str = Field(default="")
    twilio_token: str = Field(default="")
    twilio_from: str = Field(default="")

    # Society Google Calendar & Google Meet integration (OAuth 2.0).
    society_email: str = Field(default="mycoopsoc@gmail.com")
    society_timezone: str = Field(default="Asia/Kolkata")
    google_calendar_enabled: bool = Field(default=True)
    google_calendar_id: str = Field(default="primary")
    google_client_secret_file: str = Field(default="data/app_state/google_client_secret.json")
    google_token_file: str = Field(default="data/app_state/google_calendar_token.json")

    def _resolve(self, raw: str) -> Path:
        path = Path(raw)
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[3] / path
        return path

    @property
    def upload_path(self) -> Path:
        return self._resolve(self.upload_dir)

    @property
    def chroma_path(self) -> Path:
        return self._resolve(self.chroma_dir)

    @property
    def sample_docs_path(self) -> Path:
        return self._resolve(self.sample_docs_dir)

    @property
    def app_state_path(self) -> Path:
        return self._resolve(self.app_state_dir)

    @property
    def evidence_path(self) -> Path:
        return self._resolve(self.evidence_dir)

    @property
    def models_path(self) -> Path:
        return self._resolve(self.models_dir)

    @property
    def members_data_path(self) -> Path:
        path = self._resolve(self.members_data_file)
        if not path.exists():
            raise FileNotFoundError(f"Members data workbook not found: {path}")
        return path

    @property
    def google_client_secret_path(self) -> Path:
        return self._resolve(self.google_client_secret_file)

    @property
    def google_token_path(self) -> Path:
        return self._resolve(self.google_token_file)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_runtime_security(settings: Settings | None = None) -> None:
    """Fail fast in staging/prod if insecure development defaults remain active."""
    s = settings or get_settings()
    if s.app_env.strip().lower() not in ("prod", "production", "staging"):
        return
    if s.allow_dev_password_placeholders:
        raise RuntimeError("allow_dev_password_placeholders must be false outside local/test.")
    if s.jwt_secret_key == "change-me-in-prod" or len(s.jwt_secret_key) < 32:
        raise RuntimeError("jwt_secret_key must be rotated to a >=32-char secret outside local/test.")
