"""Authenticated internal worker reconciliation endpoints (DB-backed source of truth)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.db.session import get_db
from backend.app.models.entities import Campaign, CampaignConcept, Job
from backend.app.models.enums import JobStatus
from backend.app.schemas.campaigns import (
    WorkerJobCompleteRequest,
    WorkerJobFailRequest,
    WorkerJobReconcileResponse,
)
from backend.app.services.audit import record_audit_log
from backend.app.services.campaign_service import (
    batch_type_for_job,
    compute_job_status_on_failure,
    next_campaign_status_after_job_complete,
    verify_internal_secret,
)
from backend.app.services.events import EventBus, get_event_bus
from backend.app.services.storage import StorageSecurityError, assert_client_key_ownership

router = APIRouter(prefix="/internal/jobs", tags=["internal"])


def require_internal_secret(
    x_internal_secret: str | None = Header(default=None, alias="X-Internal-Secret"),
) -> None:
    if not verify_internal_secret(x_internal_secret, get_settings().internal_callback_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or unconfigured internal callback secret.",
        )


@router.post(
    "/{job_id}/complete",
    response_model=WorkerJobReconcileResponse,
    dependencies=[Depends(require_internal_secret)],
)
def reconcile_job_complete(
    job_id: uuid.UUID,
    body: WorkerJobCompleteRequest,
    db: Session = Depends(get_db),
    events: EventBus = Depends(get_event_bus),
) -> WorkerJobReconcileResponse:
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    if job.client_id != body.client_id or job.campaign_id != body.campaign_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Callback client_id/campaign_id mismatch.",
        )

    campaign = db.scalar(select(Campaign).where(Campaign.id == job.campaign_id).with_for_update())
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found.")

    # Validate every reported asset key belongs strictly to the owning client_id.
    for out in body.outputs:
        try:
            assert_client_key_ownership(out.s3_key, job.client_id)
        except StorageSecurityError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    # Idempotency: if already marked succeeded, return current DB state without duplicating concepts.
    if job.status == JobStatus.SUCCEEDED:
        return WorkerJobReconcileResponse(
            job_id=job.id,
            job_status=job.status,
            campaign_id=campaign.id,
            campaign_status=campaign.status,
            concepts_recorded=0,
        )

    batch_type = batch_type_for_job(body.job_type)
    recorded = 0
    for out in body.outputs:
        existing_concept = db.scalar(
            select(CampaignConcept).where(
                CampaignConcept.campaign_id == campaign.id,
                CampaignConcept.s3_key == out.s3_key,
            )
        )
        if existing_concept is None:
            db.add(
                CampaignConcept(
                    campaign_id=campaign.id,
                    batch_type=batch_type,
                    aspect_ratio=out.aspect_ratio,
                    style_key=body.style_key,
                    model_key=body.model_key,
                    seed=out.seed,
                    prompt_used=body.prompt_used,
                    s3_key=out.s3_key,
                    disclosure_label=out.disclosure_label,
                    spec_watermark_applied=out.spec_watermark_applied,
                    provenance_embedded=out.provenance_embedded,
                )
            )
            recorded += 1

    job.status = JobStatus.SUCCEEDED
    job.result_json = {"outputs": [o.model_dump() for o in body.outputs]}
    campaign.status = next_campaign_status_after_job_complete(body.job_type)

    record_audit_log(
        db,
        client_id=campaign.client_id,
        action="worker.job_reconciled",
        resource_type="job",
        resource_id=job.id,
        metadata={
            "job_type": body.job_type.value,
            "campaign_status": campaign.status.value,
            "concepts_recorded": recorded,
        },
    )
    db.commit()

    events.publish(
        campaign.id,
        "campaign.status_updated",
        {"campaign_id": str(campaign.id), "status": campaign.status.value, "job_id": str(job.id)},
    )
    return WorkerJobReconcileResponse(
        job_id=job.id,
        job_status=job.status,
        campaign_id=campaign.id,
        campaign_status=campaign.status,
        concepts_recorded=recorded,
    )


@router.post(
    "/{job_id}/fail",
    response_model=WorkerJobReconcileResponse,
    dependencies=[Depends(require_internal_secret)],
)
def reconcile_job_fail(
    job_id: uuid.UUID,
    body: WorkerJobFailRequest,
    db: Session = Depends(get_db),
    events: EventBus = Depends(get_event_bus),
) -> WorkerJobReconcileResponse:
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    if job.client_id != body.client_id or job.campaign_id != body.campaign_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Callback client_id/campaign_id mismatch.",
        )

    campaign = db.scalar(select(Campaign).where(Campaign.id == job.campaign_id).with_for_update())
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found.")

    job_status, maybe_campaign_status = compute_job_status_on_failure(is_dlq=body.is_dlq)
    job.status = job_status
    job.attempts = body.attempts
    job.error_message = body.error_message
    if maybe_campaign_status is not None:
        campaign.status = maybe_campaign_status

    record_audit_log(
        db,
        client_id=campaign.client_id,
        action="worker.job_failed",
        resource_type="job",
        resource_id=job.id,
        metadata={"is_dlq": body.is_dlq, "attempts": body.attempts, "error": body.error_message[:500]},
    )
    db.commit()

    events.publish(
        campaign.id,
        "campaign.status_updated",
        {"campaign_id": str(campaign.id), "status": campaign.status.value, "job_id": str(job.id)},
    )
    return WorkerJobReconcileResponse(
        job_id=job.id,
        job_status=job.status,
        campaign_id=campaign.id,
        campaign_status=campaign.status,
        concepts_recorded=0,
    )
