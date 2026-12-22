"""Campaign CRUD, mandatory HITL approval/rejection, and tenant-scoped SSE/WS streams."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import redis.asyncio as aioredis
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agents.graph import FANOUT_ASPECT_RATIOS, thread_id_for_campaign
from backend.app.api.deps import get_current_user, require_roles
from backend.app.config import get_settings
from backend.app.db.session import get_db
from backend.app.models.entities import (
    Campaign,
    CampaignApproval,
    CampaignConcept,
    Client,
    ClientAsset,
    Job,
    ModelRegistry,
    StylePreset,
    User,
)
from backend.app.models.enums import (
    ApprovalStatus,
    AssetType,
    CampaignStatus,
    JobStatus,
    JobType,
    UserRole,
)
from backend.app.schemas.campaigns import (
    CampaignApprovalResponse,
    CampaignApproveRequest,
    CampaignApproveResponse,
    CampaignConceptResponse,
    CampaignCreateRequest,
    CampaignRejectRequest,
    CampaignRejectResponse,
    CampaignResponse,
)
from backend.app.services.audit import record_audit_log
from backend.app.services.campaign_service import (
    TenantAccessError,
    assert_campaign_tenant,
    build_fanout_job_payload,
    build_hitl_audit_metadata,
    fanout_idempotency_key,
    preview_idempotency_key,
    requires_compliance_acknowledgment,
    utc_now_iso,
)
from backend.app.services.events import EventBus, campaign_channel, get_event_bus
from backend.app.services.license_guard import LicenseComplianceError, enforce_commercial_license
from backend.app.services.queue import QueueClient, get_queue_client
from backend.app.services.storage import StorageService, get_storage_service

router = APIRouter(tags=["campaigns"])


def _load_campaign_for_tenant(
    db: Session,
    campaign_id: uuid.UUID,
    client_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Campaign:
    stmt = select(Campaign).where(Campaign.id == campaign_id)
    if for_update:
        stmt = stmt.with_for_update()
    campaign = db.scalar(stmt)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found.")
    try:
        assert_campaign_tenant(campaign.client_id, client_id)
    except TenantAccessError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return campaign


def _serialize_campaign(
    campaign: Campaign,
    storage: StorageService,
) -> CampaignResponse:
    settings = get_settings()
    concepts = [
        CampaignConceptResponse.model_validate(c).model_copy(
            update={
                "presigned_url": storage.presign_get(
                    settings.s3_bucket_exports,
                    c.s3_key,
                    client_id=campaign.client_id,
                )
            }
        )
        for c in campaign.concepts
    ]
    approvals = [CampaignApprovalResponse.model_validate(a) for a in campaign.approvals]
    return CampaignResponse(
        id=campaign.id,
        client_id=campaign.client_id,
        created_by=campaign.created_by,
        prompt=campaign.prompt,
        style_key=campaign.style_key,
        model_key=campaign.model_key,
        status=campaign.status,
        langgraph_thread_id=campaign.langgraph_thread_id,
        extracted_intent_json=campaign.extracted_intent_json,
        campaign_brief_json=campaign.campaign_brief_json,
        cultural_flags_json=campaign.cultural_flags_json,
        asci_flags_json=campaign.asci_flags_json,
        concepts=concepts,
        approvals=approvals,
        created_at=campaign.created_at,
        updated_at=campaign.updated_at,
    )


@router.post("/campaigns", response_model=CampaignResponse, status_code=status.HTTP_201_CREATED)
def create_campaign(
    body: CampaignCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.CREATIVE)),
    queue: QueueClient = Depends(get_queue_client),
    events: EventBus = Depends(get_event_bus),
    storage: StorageService = Depends(get_storage_service),
) -> CampaignResponse:
    client = db.scalar(select(Client).where(Client.id == body.client_id, Client.is_active.is_(True)))
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active client not found.")

    style = db.scalar(
        select(StylePreset).where(StylePreset.style_key == body.style_key, StylePreset.is_active.is_(True))
    )
    if style is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Active style preset '{body.style_key}' not found.",
        )

    selected_model_key = body.model_key or style.default_model_key
    model = db.scalar(select(ModelRegistry).where(ModelRegistry.model_key == selected_model_key))
    if model is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model '{selected_model_key}' not found in registry.",
        )
    try:
        enforce_commercial_license(model, client.profile_type)
    except LicenseComplianceError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    campaign_id = uuid.uuid4()
    thread_id = thread_id_for_campaign(campaign_id)

    requires_ai_label = any(
        (
            body.uses_ai_influencer_or_likeness,
            body.uses_fabricated_realistic_setting,
            body.uses_unbuilt_future_product,
            body.is_paid_recommendation,
        )
    )
    sponsored_label = f"Sponsored by {client.name}" if body.is_paid_recommendation else None
    disclosure_label = "Visual/Audio created using AI" if requires_ai_label else None

    campaign = Campaign(
        id=campaign_id,
        client_id=client.id,
        created_by=current_user.id,
        prompt=body.prompt.strip(),
        style_key=style.style_key,
        model_key=model.model_key,
        status=CampaignStatus.PREVIEW_QUEUED,
        langgraph_thread_id=thread_id,
        extracted_intent_json={
            "brand_query": client.name,
            "style_key": style.style_key,
            "trend_urls": body.trend_urls,
            "is_paid_recommendation": body.is_paid_recommendation,
            "uses_ai_influencer_or_likeness": body.uses_ai_influencer_or_likeness,
            "uses_fabricated_realistic_setting": body.uses_fabricated_realistic_setting,
            "uses_unbuilt_future_product": body.uses_unbuilt_future_product,
        },
        campaign_brief_json={
            "visual_prompt": f"{style.prompt_prefix} {body.prompt.strip()} {style.prompt_suffix}".strip(),
            "negative_prompt": "garbled text, distorted logo, fake watermark, altered packaging, low quality",
        },
        cultural_flags_json={"requires_cultural_human_review": False, "cultural_redline_flags": []},
        asci_flags_json={
            "asci_disclosure_required": requires_ai_label,
            "disclosure_label": disclosure_label,
            "sponsored_label": sponsored_label,
        },
    )
    db.add(campaign)
    db.flush()

    logo_asset = db.scalar(
        select(ClientAsset)
        .where(ClientAsset.client_id == client.id, ClientAsset.asset_type == AssetType.LOGO)
        .order_by(ClientAsset.created_at.desc())
        .limit(1)
    )
    packshot_asset = db.scalar(
        select(ClientAsset)
        .where(ClientAsset.client_id == client.id, ClientAsset.asset_type == AssetType.PACKSHOT)
        .order_by(ClientAsset.created_at.desc())
        .limit(1)
    )

    preview_job_id = uuid.uuid4()
    idem_key = preview_idempotency_key(campaign.id)
    job_payload = {
        "job_id": str(preview_job_id),
        "idempotency_key": idem_key,
        "job_type": JobType.GENERATE_CONCEPT_PREVIEWS.value,
        "campaign_id": str(campaign.id),
        "client_id": str(client.id),
        "langgraph_thread_id": thread_id,
        "prompt": campaign.campaign_brief_json["visual_prompt"],
        "negative_prompt": campaign.campaign_brief_json["negative_prompt"],
        "style_key": style.style_key,
        "workflow_template": style.workflow_template,
        "model_key": model.model_key,
        "model_filename": model.model_filename,
        "license_name": model.license_name,
        "client_profile_type": client.profile_type.value,
        "requires_spec_watermark": client.requires_spec_watermark,
        "asci_disclosure_required": requires_ai_label,
        "disclosure_label": disclosure_label or "Visual created using AI",
        "sponsored_label": sponsored_label,
        "logo_s3_key": logo_asset.s3_key if logo_asset else None,
        "packshot_s3_key": packshot_asset.s3_key if packshot_asset else None,
        "seeds": [101, 202, 303],
    }

    job = Job(
        id=preview_job_id,
        campaign_id=campaign.id,
        client_id=client.id,
        job_type=JobType.GENERATE_CONCEPT_PREVIEWS,
        status=JobStatus.QUEUED,
        idempotency_key=idem_key,
        payload_json=job_payload,
    )
    db.add(job)
    record_audit_log(
        db,
        actor_user_id=current_user.id,
        client_id=client.id,
        action="campaign.created",
        resource_type="campaign",
        resource_id=campaign.id,
        metadata={
            "langgraph_thread_id": thread_id,
            "style_key": style.style_key,
            "model_key": model.model_key,
            "preview_job_id": str(preview_job_id),
        },
    )
    db.commit()

    queue.enqueue(job_payload, deduplication_id=idem_key)
    events.publish(
        campaign.id,
        "campaign.preview_queued",
        {"campaign_id": str(campaign.id), "job_id": str(preview_job_id), "status": campaign.status.value},
    )
    db.refresh(campaign)
    return _serialize_campaign(campaign, storage)


@router.get("/campaigns", response_model=list[CampaignResponse])
def list_campaigns(
    client_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
    storage: StorageService = Depends(get_storage_service),
) -> list[CampaignResponse]:
    campaigns = db.scalars(
        select(Campaign)
        .where(Campaign.client_id == client_id)
        .order_by(Campaign.created_at.desc())
    ).all()
    return [_serialize_campaign(c, storage) for c in campaigns]


@router.get("/campaigns/{campaign_id}", response_model=CampaignResponse)
def get_campaign(
    campaign_id: uuid.UUID,
    client_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
    storage: StorageService = Depends(get_storage_service),
) -> CampaignResponse:
    campaign = _load_campaign_for_tenant(db, campaign_id, client_id)
    return _serialize_campaign(campaign, storage)


@router.post("/campaigns/{campaign_id}/approve", response_model=CampaignApproveResponse)
def approve_campaign(
    campaign_id: uuid.UUID,
    body: CampaignApproveRequest,
    db: Session = Depends(get_db),
    reviewer: User = Depends(require_roles(UserRole.ADMIN, UserRole.REVIEWER)),
    queue: QueueClient = Depends(get_queue_client),
    events: EventBus = Depends(get_event_bus),
) -> CampaignApproveResponse:
    campaign = _load_campaign_for_tenant(db, campaign_id, body.client_id, for_update=True)

    # Idempotency check: duplicate approve for the same preview returns existing state without double-enqueue.
    existing_approval = db.scalar(
        select(CampaignApproval)
        .where(
            CampaignApproval.campaign_id == campaign.id,
            CampaignApproval.approval_status == ApprovalStatus.APPROVED,
        )
        .order_by(CampaignApproval.created_at.desc())
        .limit(1)
    )
    if existing_approval is not None:
        if existing_approval.concept_id != body.selected_preview_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Campaign has already been approved with a different preview concept.",
            )
        existing_job = db.scalar(
            select(Job).where(
                Job.idempotency_key == fanout_idempotency_key(campaign.id, body.selected_preview_id)
            )
        )
        if existing_job is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approved campaign is missing its fan-out job record.",
            )
        return CampaignApproveResponse(
            campaign_id=campaign.id,
            client_id=campaign.client_id,
            status=campaign.status,
            langgraph_thread_id=campaign.langgraph_thread_id,
            approval=CampaignApprovalResponse.model_validate(existing_approval),
            fanout_job_id=existing_job.id,
            fanout_aspect_ratios=list(FANOUT_ASPECT_RATIOS),
            idempotent_replay=True,
        )

    concept = db.scalar(
        select(CampaignConcept).where(
            CampaignConcept.id == body.selected_preview_id,
            CampaignConcept.campaign_id == campaign.id,
        )
    )
    if concept is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected preview concept not found for this campaign.",
        )

    if (
        requires_compliance_acknowledgment(campaign.cultural_flags_json, campaign.asci_flags_json)
        and not body.compliance_acknowledged
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="compliance_acknowledged=true is required for campaigns with cultural or ASCI disclosure flags.",
        )

    client = db.get(Client, campaign.client_id)
    model = db.scalar(select(ModelRegistry).where(ModelRegistry.model_key == campaign.model_key))
    if client is None or model is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Client or model missing.")

    approved_at_iso = utc_now_iso()
    for c in campaign.concepts:
        c.is_winner = c.id == concept.id

    approval = CampaignApproval(
        campaign_id=campaign.id,
        concept_id=concept.id,
        approval_status=ApprovalStatus.APPROVED,
        user_id=reviewer.id,
        notes=body.notes,
        edited_copy_json=body.edited_copy,
        compliance_acknowledged=body.compliance_acknowledged,
    )
    db.add(approval)
    db.flush()

    # Mandatory ordering: write immutable audit_logs BEFORE enqueueing/resuming past interrupt_before.
    record_audit_log(
        db,
        actor_user_id=reviewer.id,
        client_id=campaign.client_id,
        action="campaign.hitl_approved",
        resource_type="campaign",
        resource_id=campaign.id,
        metadata=build_hitl_audit_metadata(
            user_id=reviewer.id,
            selected_preview_id=concept.id,
            decision=ApprovalStatus.APPROVED,
            compliance_acknowledged=body.compliance_acknowledged,
            notes=body.notes,
            timestamp_iso=approved_at_iso,
        ),
    )

    logo_asset = db.scalar(
        select(ClientAsset)
        .where(ClientAsset.client_id == client.id, ClientAsset.asset_type == AssetType.LOGO)
        .order_by(ClientAsset.created_at.desc())
        .limit(1)
    )
    packshot_asset = db.scalar(
        select(ClientAsset)
        .where(ClientAsset.client_id == client.id, ClientAsset.asset_type == AssetType.PACKSHOT)
        .order_by(ClientAsset.created_at.desc())
        .limit(1)
    )

    fanout_job_id = uuid.uuid4()
    fanout_req = build_fanout_job_payload(
        job_id=fanout_job_id,
        campaign_id=campaign.id,
        client_id=campaign.client_id,
        thread_id=campaign.langgraph_thread_id,
        selected_concept_id=concept.id,
        reference_s3_key=concept.s3_key,
        seed=concept.seed,
        style_key=campaign.style_key,
        model_key=model.model_key,
        model_filename=model.model_filename,
        license_name=model.license_name,
        client_profile_type=client.profile_type.value,
        requires_spec_watermark=client.requires_spec_watermark,
        asci_disclosure_required=bool(campaign.asci_flags_json.get("asci_disclosure_required")),
        disclosure_label=campaign.asci_flags_json.get("disclosure_label"),
        sponsored_label=campaign.asci_flags_json.get("sponsored_label"),
        prompt=str(campaign.campaign_brief_json.get("visual_prompt", campaign.prompt)),
        negative_prompt=str(campaign.campaign_brief_json.get("negative_prompt", "")),
        logo_s3_key=logo_asset.s3_key if logo_asset else None,
        packshot_s3_key=packshot_asset.s3_key if packshot_asset else None,
        approved_by_user_id=reviewer.id,
        approved_at_iso=approved_at_iso,
    )

    fanout_job = Job(
        id=fanout_job_id,
        campaign_id=campaign.id,
        client_id=campaign.client_id,
        job_type=JobType.ASPECT_RATIO_FANOUT,
        status=JobStatus.QUEUED,
        idempotency_key=fanout_req.idempotency_key,
        payload_json=fanout_req.payload,
    )
    db.add(fanout_job)
    campaign.status = CampaignStatus.FANOUT_QUEUED
    db.commit()
    db.refresh(approval)

    # Enqueue only AFTER approval + audit log are durably committed.
    queue.enqueue(fanout_req.payload, deduplication_id=fanout_req.idempotency_key)
    events.publish(
        campaign.id,
        "campaign.approved",
        {
            "campaign_id": str(campaign.id),
            "selected_preview_id": str(concept.id),
            "approved_by": str(reviewer.id),
            "fanout_job_id": str(fanout_job_id),
            "aspect_ratios": list(FANOUT_ASPECT_RATIOS),
        },
    )
    return CampaignApproveResponse(
        campaign_id=campaign.id,
        client_id=campaign.client_id,
        status=campaign.status,
        langgraph_thread_id=campaign.langgraph_thread_id,
        approval=CampaignApprovalResponse.model_validate(approval),
        fanout_job_id=fanout_job_id,
        fanout_aspect_ratios=list(FANOUT_ASPECT_RATIOS),
        idempotent_replay=False,
    )


@router.post("/campaigns/{campaign_id}/reject", response_model=CampaignRejectResponse)
def reject_campaign(
    campaign_id: uuid.UUID,
    body: CampaignRejectRequest,
    db: Session = Depends(get_db),
    reviewer: User = Depends(require_roles(UserRole.ADMIN, UserRole.REVIEWER)),
    events: EventBus = Depends(get_event_bus),
) -> CampaignRejectResponse:
    campaign = _load_campaign_for_tenant(db, campaign_id, body.client_id, for_update=True)
    if body.decision == ApprovalStatus.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Use /approve endpoint for APPROVED decisions.",
        )

    decision_time = utc_now_iso()
    approval = CampaignApproval(
        campaign_id=campaign.id,
        concept_id=body.selected_preview_id,
        approval_status=body.decision,
        user_id=reviewer.id,
        notes=body.notes,
        edited_copy_json={},
        compliance_acknowledged=False,
    )
    db.add(approval)
    db.flush()
    record_audit_log(
        db,
        actor_user_id=reviewer.id,
        client_id=campaign.client_id,
        action="campaign.hitl_rejected",
        resource_type="campaign",
        resource_id=campaign.id,
        metadata=build_hitl_audit_metadata(
            user_id=reviewer.id,
            selected_preview_id=body.selected_preview_id,
            decision=body.decision,
            compliance_acknowledged=False,
            notes=body.notes,
            timestamp_iso=decision_time,
        ),
    )
    campaign.status = CampaignStatus.CHANGES_REQUESTED
    db.commit()
    db.refresh(approval)

    events.publish(
        campaign.id,
        "campaign.changes_requested",
        {"campaign_id": str(campaign.id), "decision": body.decision.value, "notes": body.notes},
    )
    return CampaignRejectResponse(
        campaign_id=campaign.id,
        client_id=campaign.client_id,
        status=campaign.status,
        approval=CampaignApprovalResponse.model_validate(approval),
    )


@router.get("/campaigns/{campaign_id}/stream")
async def stream_campaign_events(
    campaign_id: uuid.UUID,
    client_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> StreamingResponse:
    """Server-Sent Events endpoint: sends authoritative DB snapshot first, then ephemeral Redis events."""
    campaign = _load_campaign_for_tenant(db, campaign_id, client_id)
    settings = get_settings()

    snapshot_payload = {
        "event": "campaign.snapshot",
        "campaign_id": str(campaign.id),
        "timestamp": datetime.now(UTC).isoformat(),
        "data": {"status": campaign.status.value, "langgraph_thread_id": campaign.langgraph_thread_id},
    }

    async def _event_gen() -> AsyncIterator[str]:
        yield f"data: {json.dumps(snapshot_payload)}\n\n"
        if not settings.redis_url:
            return
        client = aioredis.from_url(settings.redis_url, decode_responses=True)
        pubsub = client.pubsub()
        await pubsub.subscribe(campaign_channel(campaign_id))
        try:
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
                if msg and msg.get("type") == "message":
                    yield f"data: {msg['data']}\n\n"
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.05)
        finally:
            await pubsub.unsubscribe(campaign_channel(campaign_id))
            await pubsub.aclose()
            await client.aclose()

    return StreamingResponse(_event_gen(), media_type="text/event-stream")


@router.websocket("/ws/campaigns/{campaign_id}")
async def ws_campaign_events(
    websocket: WebSocket,
    campaign_id: uuid.UUID,
    client_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
) -> None:
    """WebSocket progress stream strictly scoped to `client_id` ownership."""
    campaign = db.scalar(select(Campaign).where(Campaign.id == campaign_id))
    if campaign is None or campaign.client_id != client_id:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    await websocket.send_json(
        {
            "event": "campaign.snapshot",
            "campaign_id": str(campaign.id),
            "timestamp": datetime.now(UTC).isoformat(),
            "data": {"status": campaign.status.value, "langgraph_thread_id": campaign.langgraph_thread_id},
        }
    )

    settings = get_settings()
    if not settings.redis_url:
        await websocket.close(code=1000)
        return

    client = aioredis.from_url(settings.redis_url, decode_responses=True)
    pubsub = client.pubsub()
    await pubsub.subscribe(campaign_channel(campaign_id))
    try:
        while True:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=5.0)
            if msg and msg.get("type") == "message":
                await websocket.send_text(str(msg["data"]))
            await asyncio.sleep(0.05)
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(campaign_channel(campaign_id))
        await pubsub.aclose()
        await client.aclose()
