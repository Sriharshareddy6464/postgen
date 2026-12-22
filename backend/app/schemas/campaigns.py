"""Pydantic v2 schemas for Campaigns, HITL Approval/Rejection, and Worker Reconciliation."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.app.models.enums import ApprovalStatus, BatchType, CampaignStatus, JobStatus, JobType


class CampaignCreateRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    client_id: uuid.UUID
    prompt: str = Field(min_length=5, max_length=2000)
    style_key: str = Field(min_length=2, max_length=100)
    model_key: str | None = Field(default=None, max_length=100)
    trend_urls: list[str] = Field(default_factory=list, max_length=3)
    is_paid_recommendation: bool = False
    uses_ai_influencer_or_likeness: bool = False
    uses_fabricated_realistic_setting: bool = False
    uses_unbuilt_future_product: bool = False


class CampaignConceptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: uuid.UUID
    campaign_id: uuid.UUID
    batch_type: BatchType
    aspect_ratio: str
    style_key: str
    model_key: str
    seed: int
    prompt_used: str
    s3_key: str
    presigned_url: str | None = None
    is_winner: bool
    disclosure_label: str | None
    spec_watermark_applied: bool
    provenance_embedded: bool
    created_at: datetime


class CampaignApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    campaign_id: uuid.UUID
    concept_id: uuid.UUID | None
    approval_status: ApprovalStatus
    user_id: uuid.UUID
    notes: str
    edited_copy_json: dict[str, Any]
    compliance_acknowledged: bool
    created_at: datetime


class CampaignResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: uuid.UUID
    client_id: uuid.UUID
    created_by: uuid.UUID | None
    prompt: str
    style_key: str
    model_key: str
    status: CampaignStatus
    langgraph_thread_id: str
    extracted_intent_json: dict[str, Any]
    campaign_brief_json: dict[str, Any]
    cultural_flags_json: dict[str, Any]
    asci_flags_json: dict[str, Any]
    concepts: list[CampaignConceptResponse] = Field(default_factory=list)
    approvals: list[CampaignApprovalResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class CampaignApproveRequest(BaseModel):
    client_id: uuid.UUID
    selected_preview_id: uuid.UUID
    notes: str = Field(default="", max_length=2000)
    edited_copy: dict[str, Any] = Field(default_factory=dict)
    compliance_acknowledged: bool = False


class CampaignApproveResponse(BaseModel):
    campaign_id: uuid.UUID
    client_id: uuid.UUID
    status: CampaignStatus
    langgraph_thread_id: str
    approval: CampaignApprovalResponse
    fanout_job_id: uuid.UUID
    fanout_aspect_ratios: list[str]
    idempotent_replay: bool = False


class CampaignRejectRequest(BaseModel):
    client_id: uuid.UUID
    selected_preview_id: uuid.UUID | None = None
    decision: ApprovalStatus = ApprovalStatus.CHANGES_REQUESTED
    notes: str = Field(min_length=1, max_length=2000)


class CampaignRejectResponse(BaseModel):
    campaign_id: uuid.UUID
    client_id: uuid.UUID
    status: CampaignStatus
    approval: CampaignApprovalResponse


# --- Internal Worker Reconciliation Schemas ---
class WorkerRenderedOutputItem(BaseModel):
    aspect_ratio: str = Field(min_length=3, max_length=16)
    s3_key: str = Field(min_length=1, max_length=512)
    seed: int = Field(ge=0)
    sha256: str = Field(default="", max_length=64)
    disclosure_label: str | None = None
    spec_watermark_applied: bool = False
    provenance_embedded: bool = True


class WorkerJobCompleteRequest(BaseModel):
    job_type: JobType
    campaign_id: uuid.UUID
    client_id: uuid.UUID
    style_key: str = "minimalist_vector"
    model_key: str = "qwen-image"
    prompt_used: str = ""
    outputs: list[WorkerRenderedOutputItem] = Field(min_length=1)


class WorkerJobFailRequest(BaseModel):
    job_type: JobType
    campaign_id: uuid.UUID
    client_id: uuid.UUID
    error_message: str = Field(min_length=1, max_length=4000)
    attempts: int = Field(default=1, ge=1)
    is_dlq: bool = False


class WorkerJobReconcileResponse(BaseModel):
    job_id: uuid.UUID
    job_status: JobStatus
    campaign_id: uuid.UUID
    campaign_status: CampaignStatus
    concepts_recorded: int = 0
