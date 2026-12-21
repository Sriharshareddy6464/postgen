"""Domain enums shared across ORM models, schemas, and compliance guards."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    CREATIVE = "creative"
    REVIEWER = "reviewer"


class ClientProfileType(StrEnum):
    CONTRACTED_CLIENT = "CONTRACTED_CLIENT"
    INTERNAL_SPEC = "INTERNAL_SPEC"


class AssetType(StrEnum):
    LOGO = "logo"
    PACKSHOT = "packshot"
    LORA = "lora"
    REFERENCE = "reference"


class ModelTaskType(StrEnum):
    POSTER = "poster"
    PHOTOREAL = "photoreal"
    STYLE = "style"
    VIDEO = "video"


class CampaignStatus(StrEnum):
    DRAFT = "DRAFT"
    RESEARCHING = "RESEARCHING"
    PREVIEW_QUEUED = "PREVIEW_QUEUED"
    PREVIEW_GENERATING = "PREVIEW_GENERATING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    FANOUT_QUEUED = "FANOUT_QUEUED"
    FANOUT_GENERATING = "FANOUT_GENERATING"
    COMPLETED = "COMPLETED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    BLOCKED_COMPLIANCE = "BLOCKED_COMPLIANCE"
    FAILED = "FAILED"


class BatchType(StrEnum):
    PREVIEW = "PREVIEW"
    FANOUT = "FANOUT"


class ApprovalStatus(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"


class JobType(StrEnum):
    GENERATE_CONCEPT_PREVIEWS = "GENERATE_CONCEPT_PREVIEWS"
    ASPECT_RATIO_FANOUT = "ASPECT_RATIO_FANOUT"
    GENERATE_SHORT_VIDEO = "GENERATE_SHORT_VIDEO"


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    DLQ = "DLQ"
