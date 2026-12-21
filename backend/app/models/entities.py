"""SQLAlchemy 2.0 ORM models for the AI Creative Studio Platform.

Multi-tenant invariant: Every tenant-owned entity (`client_assets`,
`brand_knowledge_chunks`, `campaign_knowledge_links`, `campaigns`, `jobs`)
carries a non-nullable, indexed `client_id` foreign key.
"""

from __future__ import annotations

import uuid
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.config import get_settings
from backend.app.db.base import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from backend.app.models.enums import (
    ApprovalStatus,
    AssetType,
    BatchType,
    CampaignStatus,
    ClientProfileType,
    JobStatus,
    JobType,
    ModelTaskType,
    UserRole,
)

EMBEDDING_DIM = get_settings().embedding_dim


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", native_enum=False),
        default=UserRole.CREATIVE,
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Client(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "clients"

    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    profile_type: Mapped[ClientProfileType] = mapped_column(
        Enum(ClientProfileType, name="client_profile_type", native_enum=False),
        default=ClientProfileType.INTERNAL_SPEC,
        nullable=False,
    )
    authorization_doc_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    requires_spec_watermark: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    hex_palette: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    typography_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    brand_guidelines: Mapped[str] = mapped_column(Text, default="", nullable=False)
    allowed_claims: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    disclaimer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    assets: Mapped[list[ClientAsset]] = relationship(back_populates="client", cascade="all, delete-orphan")
    knowledge_chunks: Mapped[list[BrandKnowledgeChunk]] = relationship(
        back_populates="client", cascade="all, delete-orphan"
    )
    campaigns: Mapped[list[Campaign]] = relationship(back_populates="client", cascade="all, delete-orphan")


class ClientAsset(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "client_assets"
    __table_args__ = (
        Index("ix_client_assets_client_type", "client_id", "asset_type"),
        UniqueConstraint("s3_key", name="uq_client_assets_s3_key"),
    )

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    asset_type: Mapped[AssetType] = mapped_column(
        Enum(AssetType, name="asset_type", native_enum=False), nullable=False
    )
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    s3_key: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    client: Mapped[Client] = relationship(back_populates="assets")


class FestivalKnowledge(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "festival_knowledge"
    __table_args__ = (
        UniqueConstraint("festival_name", "region", name="uq_festival_name_region"),
        Index(
            "ix_festival_knowledge_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    festival_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    region: Mapped[str] = mapped_column(String(128), nullable=False, default="Pan-India")
    dates_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    motifs_json: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    color_palette_json: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    tone: Mapped[str] = mapped_column(String(255), nullable=False, default="warm and celebratory")
    cultural_redlines_json: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)


class BrandKnowledgeChunk(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "brand_knowledge_chunks"
    __table_args__ = (
        Index("ix_brand_knowledge_client_source", "client_id", "source_type"),
        Index(
            "ix_brand_knowledge_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)

    client: Mapped[Client] = relationship(back_populates="knowledge_chunks")


class CampaignKnowledgeLink(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Persists synthesized Brand x Festival x Structural Trend relationships."""

    __tablename__ = "campaign_knowledge_links"
    __table_args__ = (Index("ix_campaign_kb_links_client_festival", "client_id", "festival_name"),)

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True
    )
    festival_name: Mapped[str] = mapped_column(String(128), nullable=False)
    style_key: Mapped[str] = mapped_column(String(100), nullable=False)
    synthesized_summary_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    structural_trends_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)


class ModelRegistry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "model_registry"

    model_key: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    model_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    license_name: Mapped[str] = mapped_column(String(128), nullable=False)
    commercial_allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_license_key: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    min_vram_gb: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    task_type: Mapped[ModelTaskType] = mapped_column(
        Enum(ModelTaskType, name="model_task_type", native_enum=False), nullable=False
    )
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    env_override_key: Mapped[str | None] = mapped_column(String(128), nullable=True)


class StylePreset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "style_presets"

    style_key: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    workflow_template: Mapped[str] = mapped_column(String(255), nullable=False)
    lora_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    prompt_prefix: Mapped[str] = mapped_column(Text, default="", nullable=False)
    prompt_suffix: Mapped[str] = mapped_column(Text, default="", nullable=False)
    default_model_key: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Campaign(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "campaigns"
    __table_args__ = (Index("ix_campaigns_client_status", "client_id", "status"),)

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    style_key: Mapped[str] = mapped_column(String(100), nullable=False)
    model_key: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[CampaignStatus] = mapped_column(
        Enum(CampaignStatus, name="campaign_status", native_enum=False),
        default=CampaignStatus.DRAFT,
        nullable=False,
    )
    langgraph_thread_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    extracted_intent_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    campaign_brief_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    cultural_flags_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    asci_flags_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    client: Mapped[Client] = relationship(back_populates="campaigns")
    concepts: Mapped[list[CampaignConcept]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )
    approvals: Mapped[list[CampaignApproval]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )


class CampaignConcept(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "campaign_concepts"
    __table_args__ = (Index("ix_campaign_concepts_campaign_batch", "campaign_id", "batch_type"),)

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    batch_type: Mapped[BatchType] = mapped_column(
        Enum(BatchType, name="batch_type", native_enum=False), nullable=False
    )
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False)
    style_key: Mapped[str] = mapped_column(String(100), nullable=False)
    model_key: Mapped[str] = mapped_column(String(100), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prompt_used: Mapped[str] = mapped_column(Text, nullable=False, default="")
    s3_key: Mapped[str] = mapped_column(String(512), nullable=False)
    is_winner: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    disclosure_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    spec_watermark_applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    provenance_embedded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    campaign: Mapped[Campaign] = relationship(back_populates="concepts")


class CampaignApproval(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "campaign_approvals"
    __table_args__ = (Index("ix_campaign_approvals_campaign_status", "campaign_id", "approval_status"),)

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    concept_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaign_concepts.id", ondelete="SET NULL"), nullable=True
    )
    approval_status: Mapped[ApprovalStatus] = mapped_column(
        Enum(ApprovalStatus, name="approval_status", native_enum=False), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    edited_copy_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    compliance_acknowledged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    campaign: Mapped[Campaign] = relationship(back_populates="approvals")


class Job(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_client_status", "client_id", "status"),)

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_type: Mapped[JobType] = mapped_column(
        Enum(JobType, name="job_type", native_enum=False), nullable=False
    )
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, name="job_status", native_enum=False),
        default=JobStatus.QUEUED,
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class AuditLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_client_action", "client_id", "action"),)

    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    client_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
