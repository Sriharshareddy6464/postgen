"""Application settings with strict 1:1 local-to-AWS parity.

All endpoints, storage targets, queue backends, model filenames, and secrets are
read exclusively from environment variables (`.env.local` locally, AWS Secrets
Manager / SSM Parameter Store in production).
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env.local", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        protected_namespaces=("settings_",),
    )

    # --- Runtime ---
    app_env: Literal["local", "staging", "prod"] = "local"
    app_name: str = "AI Creative Studio Platform"
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = ""

    # --- Auth & Security ---
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    internal_callback_secret: str = ""

    # --- Database & Vector Store (pgvector locally / Amazon RDS PostgreSQL on AWS) ---
    database_url: str = Field(
        default="",
        description="SQLAlchemy PostgreSQL URL using pgvector (psycopg v3 driver).",
    )
    embedding_dim: int = 1536

    # --- Object Storage (MinIO locally / Amazon S3 on AWS) ---
    # Leave S3_ENDPOINT_URL empty/unset on AWS so boto3 uses native Amazon S3 endpoints.
    s3_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None
    aws_region: str = "ap-south-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    s3_bucket_assets: str = "brand-assets"
    s3_bucket_models: str = "client-loras"
    s3_bucket_exports: str = "campaign-outputs"
    s3_bucket_workflows: str = "comfy-workflows"

    # --- Async Queue & Pub/Sub (Redis locally / Amazon SQS + DLQ on AWS) ---
    queue_backend: Literal["redis", "sqs"] = "redis"
    redis_url: str | None = None
    sqs_queue_url: str | None = None
    sqs_dlq_url: str | None = None

    # --- ComfyUI & VRAM-Aware Model Switching ---
    comfyui_base_url: str = ""
    comfyui_mode: Literal["mock", "live"] = "mock"
    worker_concurrency: int = Field(default=1, ge=1, le=8)
    base_model_name: str = "qwen-image-fp8.safetensors"
    preview_model_name: str = "flux2-klein-4b-fp8.safetensors"
    model_quantization: Literal["fp8", "gguf", "fp16", "bf16"] = "fp8"
    vram_mode: Literal["lowvram", "medvram", "highvram"] = "lowvram"
    max_batch_size: int = Field(default=1, ge=1, le=8)

    # --- Commercial License Gating ---
    commercial_license_keys_json: str = "{}"

    # --- LLM & Embeddings ---
    llm_provider: Literal["gemini", "openai", "anthropic", "ollama"] = "gemini"
    llm_model: str = "gemini-2.5-flash"
    llm_api_key: str | None = None
    embedding_provider: Literal["gemini", "openai", "ollama"] = "gemini"
    embedding_model: str = "gemini-embedding-001"
    ollama_base_url: str | None = None

    # --- Safe Browser Trend Agent ---
    browser_agent_backend: Literal["playwright", "firecrawl"] = "playwright"
    firecrawl_api_key: str | None = None
    browser_user_agent: str = "PostGenTrendBot/1.0"
    browser_rate_limit_rps: float = Field(default=0.5, gt=0.0)
    browser_request_timeout_sec: int = Field(default=15, ge=1, le=120)

    # --- Provenance & C2PA (MeitY IT Rules 2026) ---
    c2pa_enabled: bool = False
    c2pa_cert_path: str | None = None
    c2pa_private_key_path: str | None = None

    @field_validator("s3_endpoint_url", "s3_public_endpoint_url", "redis_url", "sqs_queue_url", "sqs_dlq_url", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def commercial_license_keys(self) -> dict[str, dict[str, Any]]:
        """Parse configured paid commercial model licenses from env JSON."""
        raw = self.commercial_license_keys_json.strip() or "{}"
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("COMMERCIAL_LICENSE_KEYS_JSON must be a JSON object.")
        return parsed

    @property
    def langgraph_database_url(self) -> str:
        """Convert SQLAlchemy psycopg URL to plain libpq URI for LangGraph PostgresSaver."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def boto3_s3_kwargs(self, *, use_public_endpoint: bool = False) -> dict[str, Any]:
        """Build kwargs for `boto3.client('s3', ...)` with 1:1 MinIO/S3 parity."""
        kwargs: dict[str, Any] = {"region_name": self.aws_region}
        endpoint = self.s3_public_endpoint_url if use_public_endpoint else self.s3_endpoint_url
        if endpoint:
            kwargs["endpoint_url"] = endpoint
        if self.aws_access_key_id and self.aws_secret_access_key:
            kwargs["aws_access_key_id"] = self.aws_access_key_id
            kwargs["aws_secret_access_key"] = self.aws_secret_access_key
        return kwargs


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
