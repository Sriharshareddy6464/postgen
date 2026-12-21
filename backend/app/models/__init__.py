"""ORM model registry exported for Alembic metadata discovery.

Uses PEP 562 lazy attribute loading so importing `backend.app.models.enums`
in lightweight contexts does not eagerly require `sqlalchemy`/`pgvector`.
"""

from __future__ import annotations

from typing import Any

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

_ENTITY_NAMES = {
    "AuditLog",
    "BrandKnowledgeChunk",
    "Campaign",
    "CampaignApproval",
    "CampaignConcept",
    "CampaignKnowledgeLink",
    "Client",
    "ClientAsset",
    "FestivalKnowledge",
    "Job",
    "ModelRegistry",
    "StylePreset",
    "User",
}


def __getattr__(name: str) -> Any:
    if name in _ENTITY_NAMES:
        from backend.app.models import entities

        return getattr(entities, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "ApprovalStatus",
    "AssetType",
    "AuditLog",
    "BatchType",
    "BrandKnowledgeChunk",
    "Campaign",
    "CampaignApproval",
    "CampaignConcept",
    "CampaignKnowledgeLink",
    "CampaignStatus",
    "Client",
    "ClientAsset",
    "ClientProfileType",
    "FestivalKnowledge",
    "Job",
    "JobStatus",
    "JobType",
    "ModelRegistry",
    "ModelTaskType",
    "StylePreset",
    "User",
    "UserRole",
]
