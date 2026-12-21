"""Pydantic v2 schemas for Auth, Client Brand Vault, Assets, Knowledge, and Registry."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.models.enums import AssetType, ClientProfileType, ModelTaskType, UserRole


# --- Auth ---
class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class UserCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=255)
    role: UserRole = UserRole.CREATIVE


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


# --- Clients / Brand Vault ---
class ClientCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9][a-z0-9-]*$")
    profile_type: ClientProfileType = ClientProfileType.INTERNAL_SPEC
    authorization_doc_ref: str | None = Field(default=None, max_length=512)
    hex_palette: list[str] = Field(default_factory=list)
    typography_rules: dict[str, Any] = Field(default_factory=dict)
    brand_guidelines: str = ""
    allowed_claims: list[str] = Field(default_factory=list)
    disclaimer_text: str | None = None

    @field_validator("hex_palette")
    @classmethod
    def _validate_hex_colors(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for color in values:
            item = color.strip().upper()
            if len(item) not in {4, 7} or not item.startswith("#"):
                raise ValueError(f"Invalid hex color: {color}")
            normalized.append(item)
        return normalized

    @model_validator(mode="after")
    def _require_contract_authorization(self) -> ClientCreateRequest:
        if self.profile_type == ClientProfileType.CONTRACTED_CLIENT and not (
            self.authorization_doc_ref and self.authorization_doc_ref.strip()
        ):
            raise ValueError(
                "authorization_doc_ref is required for CONTRACTED_CLIENT profiles."
            )
        return self


class ClientUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    profile_type: ClientProfileType | None = None
    authorization_doc_ref: str | None = Field(default=None, max_length=512)
    hex_palette: list[str] | None = None
    typography_rules: dict[str, Any] | None = None
    brand_guidelines: str | None = None
    allowed_claims: list[str] | None = None
    disclaimer_text: str | None = None
    is_active: bool | None = None


class ClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    profile_type: ClientProfileType
    authorization_doc_ref: str | None
    requires_spec_watermark: bool
    hex_palette: list[str]
    typography_rules: dict[str, Any]
    brand_guidelines: str
    allowed_claims: list[str]
    disclaimer_text: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


# --- Client Assets ---
class ClientAssetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    client_id: uuid.UUID
    asset_type: AssetType
    label: str
    s3_key: str
    mime_type: str
    metadata_json: dict[str, Any]
    sha256: str
    presigned_url: str | None = None
    created_at: datetime


# --- Brand Knowledge ---
class KnowledgeIngestRequest(BaseModel):
    source_type: str = Field(min_length=2, max_length=64)
    content: str = Field(min_length=5, max_length=50000)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    max_chunk_chars: int = Field(default=800, ge=100, le=4000)
    overlap_chars: int = Field(default=100, ge=0, le=1000)


class BrandKnowledgeChunkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    client_id: uuid.UUID
    source_type: str
    content: str
    metadata_json: dict[str, Any]
    created_at: datetime


class KnowledgeIngestResponse(BaseModel):
    client_id: uuid.UUID
    chunks_created: int
    chunks: list[BrandKnowledgeChunkResponse]


# --- Model Registry & Style Presets ---
class ModelRegistryResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    id: uuid.UUID
    model_key: str
    display_name: str
    model_filename: str
    license_name: str
    commercial_allowed: bool
    requires_license_key: bool
    effective_commercial_allowed: bool
    eligibility_reason: str
    min_vram_gb: int
    task_type: ModelTaskType
    is_default: bool
    env_override_key: str | None


class ModelValidationRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    client_profile_type: ClientProfileType


class ModelValidationResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_key: str
    client_profile_type: ClientProfileType
    allowed: bool
    reason: str


class StylePresetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    style_key: str
    label: str
    description: str
    workflow_template: str
    lora_s3_key: str | None
    prompt_prefix: str
    prompt_suffix: str
    default_model_key: str
    is_active: bool


# --- Health ---
class HealthResponse(BaseModel):
    status: str
    service: str = "postgen-backend"


class ReadinessResponse(BaseModel):
    status: str
    checks: dict[str, bool]
