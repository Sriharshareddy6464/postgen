"""Worker configuration with strict 1:1 local-to-AWS parity.

Kept self-contained so the `worker` container builds independently of `backend`.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env.local", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        protected_namespaces=("settings_",),
    )

    app_env: Literal["local", "staging", "prod"] = "local"
    log_level: str = "INFO"

    # Database
    database_url: str = ""

    # Object Storage (MinIO locally / Amazon S3 on AWS)
    s3_endpoint_url: str | None = None
    aws_region: str = "ap-south-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    s3_bucket_assets: str = "brand-assets"
    s3_bucket_models: str = "client-loras"
    s3_bucket_exports: str = "campaign-outputs"
    s3_bucket_workflows: str = "comfy-workflows"

    # Queue Backend
    queue_backend: Literal["redis", "sqs"] = "redis"
    redis_url: str | None = None
    sqs_queue_url: str | None = None
    sqs_dlq_url: str | None = None

    # ComfyUI & VRAM-Aware Switching
    comfyui_base_url: str = ""
    comfyui_mode: Literal["mock", "live"] = "mock"
    base_model_name: str = "qwen-image-fp8.safetensors"
    preview_model_name: str = "flux2-klein-4b-fp8.safetensors"
    model_quantization: Literal["fp8", "gguf", "fp16", "bf16"] = "fp8"
    vram_mode: Literal["lowvram", "medvram", "highvram"] = "lowvram"
    max_batch_size: int = Field(default=1, ge=1, le=8)
    workflows_dir: str = "backend/app/workflows"

    # Worker Polling & Retries (default concurrency=1 prevents GPU OOMs)
    worker_concurrency: int = Field(default=1, ge=1, le=8)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    comfyui_poll_interval_sec: float = Field(default=1.0, gt=0.0, le=10.0)
    comfyui_timeout_sec: float = Field(default=180.0, ge=5.0, le=900.0)
    internal_callback_secret: str = ""
    backend_callback_url: str = ""

    # Provenance / C2PA
    c2pa_enabled: bool = False
    c2pa_cert_path: str | None = None
    c2pa_private_key_path: str | None = None

    @field_validator("s3_endpoint_url", "redis_url", "sqs_queue_url", "sqs_dlq_url", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    def boto3_s3_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"region_name": self.aws_region}
        if self.s3_endpoint_url:
            kwargs["endpoint_url"] = self.s3_endpoint_url
        if self.aws_access_key_id and self.aws_secret_access_key:
            kwargs["aws_access_key_id"] = self.aws_access_key_id
            kwargs["aws_secret_access_key"] = self.aws_secret_access_key
        return kwargs


@lru_cache(maxsize=1)
def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()
