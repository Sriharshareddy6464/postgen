"""Transactional campaign orchestration, idempotent HITL approval, and worker reconciliation."""

from __future__ import annotations

import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from backend.app.agents.graph import FANOUT_ASPECT_RATIOS, thread_id_for_campaign
from backend.app.models.enums import (
    ApprovalStatus,
    BatchType,
    CampaignStatus,
    JobStatus,
    JobType,
    UserRole,
)

APPROVER_ROLES = frozenset({UserRole.ADMIN, UserRole.REVIEWER})


class TenantAccessError(PermissionError):
    """Raised on cross-tenant campaign/job/stream access."""


class RolePermissionError(PermissionError):
    """Raised when a user lacks reviewer/admin permission for HITL approval or rejection."""


class CampaignConflictError(RuntimeError):
    """Raised on conflicting state transitions (e.g., approving a different preview after fan-out)."""


class ComplianceAckRequiredError(ValueError):
    """Raised when cultural or ASCI flags exist and `compliance_acknowledged` is False."""


def verify_internal_secret(header_secret: str | None, configured_secret: str) -> bool:
    """Constant-time verification of `X-Internal-Secret` rejecting default placeholders."""
    expected = configured_secret.strip()
    if not expected or expected == "CHANGE_ME_LOCAL_ONLY":
        return False
    if not header_secret:
        return False
    return hmac.compare_digest(header_secret.strip(), expected)


def assert_campaign_tenant(campaign_client_id: uuid.UUID, request_client_id: uuid.UUID) -> None:
    if campaign_client_id != request_client_id:
        raise TenantAccessError("Campaign does not belong to the specified client_id.")


def assert_approver_role(role: UserRole) -> None:
    if role not in APPROVER_ROLES:
        raise RolePermissionError("Only 'reviewer' or 'admin' roles may approve or reject campaigns.")


def requires_compliance_acknowledgment(
    cultural_flags: dict[str, Any] | None,
    asci_flags: dict[str, Any] | None,
) -> bool:
    cultural = cultural_flags or {}
    asci = asci_flags or {}
    return bool(
        cultural.get("requires_cultural_human_review")
        or cultural.get("cultural_redline_flags")
        or asci.get("asci_disclosure_required")
    )


def fanout_idempotency_key(campaign_id: uuid.UUID, concept_id: uuid.UUID) -> str:
    return f"fanout:{campaign_id}:{concept_id}"


def preview_idempotency_key(campaign_id: uuid.UUID) -> str:
    return f"preview:{campaign_id}"


def build_hitl_audit_metadata(
    *,
    user_id: uuid.UUID,
    selected_preview_id: uuid.UUID | None,
    decision: ApprovalStatus,
    compliance_acknowledged: bool,
    notes: str,
    timestamp_iso: str,
) -> dict[str, Any]:
    return {
        "user_id": str(user_id),
        "selected_preview_id": str(selected_preview_id) if selected_preview_id else None,
        "decision": decision.value,
        "compliance_acknowledged": compliance_acknowledged,
        "notes": notes,
        "timestamp": timestamp_iso,
    }


@dataclass(frozen=True)
class FanoutEnqueuePayload:
    job_id: uuid.UUID
    idempotency_key: str
    payload: dict[str, Any]


def build_fanout_job_payload(
    *,
    job_id: uuid.UUID,
    campaign_id: uuid.UUID,
    client_id: uuid.UUID,
    thread_id: str,
    selected_concept_id: uuid.UUID,
    reference_s3_key: str,
    seed: int,
    style_key: str,
    model_key: str,
    model_filename: str,
    license_name: str,
    client_profile_type: str,
    requires_spec_watermark: bool,
    asci_disclosure_required: bool,
    disclosure_label: str | None,
    sponsored_label: str | None,
    prompt: str,
    negative_prompt: str,
    logo_s3_key: str | None,
    packshot_s3_key: str | None,
    approved_by_user_id: uuid.UUID,
    approved_at_iso: str,
) -> FanoutEnqueuePayload:
    idem_key = fanout_idempotency_key(campaign_id, selected_concept_id)
    payload: dict[str, Any] = {
        "job_id": str(job_id),
        "idempotency_key": idem_key,
        "job_type": JobType.ASPECT_RATIO_FANOUT.value,
        "campaign_id": str(campaign_id),
        "client_id": str(client_id),
        "langgraph_thread_id": thread_id,
        "selected_concept_id": str(selected_concept_id),
        "reference_s3_key": reference_s3_key,
        "seed": seed,
        "aspect_ratios": list(FANOUT_ASPECT_RATIOS),
        "style_key": style_key,
        "model_key": model_key,
        "model_filename": model_filename,
        "license_name": license_name,
        "client_profile_type": client_profile_type,
        "requires_spec_watermark": requires_spec_watermark,
        "asci_disclosure_required": asci_disclosure_required,
        "disclosure_label": disclosure_label or "Visual created using AI",
        "sponsored_label": sponsored_label,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "logo_s3_key": logo_s3_key,
        "packshot_s3_key": packshot_s3_key,
        "approved_by_user_id": str(approved_by_user_id),
        "approved_at": approved_at_iso,
    }
    return FanoutEnqueuePayload(job_id=job_id, idempotency_key=idem_key, payload=payload)


def next_campaign_status_after_job_complete(job_type: JobType) -> CampaignStatus:
    if job_type == JobType.GENERATE_CONCEPT_PREVIEWS:
        return CampaignStatus.AWAITING_APPROVAL
    if job_type == JobType.ASPECT_RATIO_FANOUT:
        return CampaignStatus.COMPLETED
    return CampaignStatus.COMPLETED


def batch_type_for_job(job_type: JobType) -> BatchType:
    if job_type == JobType.GENERATE_CONCEPT_PREVIEWS:
        return BatchType.PREVIEW
    return BatchType.FANOUT


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def validate_campaign_thread_id(campaign_id: uuid.UUID, thread_id: str) -> None:
    expected = thread_id_for_campaign(campaign_id)
    if thread_id != expected:
        raise TenantAccessError(
            f"Thread ID mismatch: expected deterministic thread_id '{expected}', got '{thread_id}'."
        )


def compute_job_status_on_failure(*, is_dlq: bool) -> tuple[JobStatus, CampaignStatus | None]:
    if is_dlq:
        return JobStatus.DLQ, CampaignStatus.FAILED
    return JobStatus.FAILED, None
