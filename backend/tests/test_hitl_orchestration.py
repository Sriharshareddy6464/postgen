"""Offline tests for LangGraph HITL gate, RBAC, idempotency, tenant isolation, and reconciliation."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest

from backend.app.agents.graph import (
    FANOUT_ASPECT_RATIOS,
    HITL_INTERRUPT_NODE,
    CampaignState,
    DeterministicCampaignRunner,
    HITLGateViolationError,
    assert_hitl_approved,
    thread_id_for_campaign,
)
from backend.app.models.enums import (
    ApprovalStatus,
    BatchType,
    CampaignStatus,
    JobStatus,
    JobType,
    UserRole,
)
from backend.app.services.campaign_service import (
    RolePermissionError,
    TenantAccessError,
    assert_approver_role,
    assert_campaign_tenant,
    batch_type_for_job,
    build_fanout_job_payload,
    build_hitl_audit_metadata,
    compute_job_status_on_failure,
    fanout_idempotency_key,
    next_campaign_status_after_job_complete,
    requires_compliance_acknowledgment,
    utc_now_iso,
    validate_campaign_thread_id,
    verify_internal_secret,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_runner(event_log: list[str], fanout_calls: list[dict[str, Any]]) -> DeterministicCampaignRunner:
    def _intent(state: CampaignState) -> dict[str, Any]:
        event_log.append("intent")
        return {"intent": {"brand_query": "Aura Spice Co.", "festival_or_event": "Christmas"}}

    def _festival(state: CampaignState) -> dict[str, Any]:
        event_log.append("festival_rag")
        return {"festival_ctx": {"festival_name": "Christmas"}}

    def _brand(state: CampaignState) -> dict[str, Any]:
        event_log.append("brand_rag")
        return {"brand_ctx": {"client_id": state["client_id"]}}

    def _trend(state: CampaignState) -> dict[str, Any]:
        event_log.append("browser_trend")
        return {"trend_ctx": {"status": "fallback"}}

    def _synth(state: CampaignState) -> dict[str, Any]:
        event_log.append("synthesize_brief")
        return {"brief": {"headline_copy": "Warm Festive Wishes"}}

    def _preview(state: CampaignState) -> dict[str, Any]:
        event_log.append("enqueue_preview")
        return {
            "preview_job_id": "job-preview-1",
            "preview_concepts": [
                {"concept_id": "prev-1", "s3_key": f"campaigns/{state['client_id']}/{state['campaign_id']}/preview_1.png"}
            ],
            "status": "AWAITING_APPROVAL",
        }

    def _fanout(state: CampaignState) -> dict[str, Any]:
        event_log.append("fanout_enqueued")
        payload = {"campaign_id": state["campaign_id"], "ratios": list(FANOUT_ASPECT_RATIOS)}
        fanout_calls.append(payload)
        return {"fanout_job_id": "job-fanout-1"}

    return DeterministicCampaignRunner(
        extract_intent_node=_intent,
        festival_rag_node=_festival,
        brand_rag_node=_brand,
        browser_trend_node=_trend,
        synthesize_brief_node=_synth,
        enqueue_preview_node=_preview,
        enqueue_fanout_fn=_fanout,
    )


@pytest.mark.unit
@pytest.mark.compliance
def test_hitl_hard_pause_audit_ordering_and_idempotent_resume() -> None:
    campaign_id = uuid.uuid4()
    client_id = uuid.uuid4()
    reviewer_id = uuid.uuid4()
    concept_id = uuid.uuid4()
    event_log: list[str] = []
    fanout_calls: list[dict[str, Any]] = []

    runner = _make_runner(event_log, fanout_calls)
    snap = runner.start(
        CampaignState(
            campaign_id=str(campaign_id),
            client_id=str(client_id),
            user_id=str(uuid.uuid4()),
            prompt="Create Christmas poster for Aura Spice Co.",
            style_key="festive_3d",
            model_key="qwen-image",
        )
    )

    # Hard pause right before aspect_ratio_fanout.
    assert snap.next_nodes == (HITL_INTERRUPT_NODE,)
    assert snap.values["approval_status"] == "PENDING"
    assert len(fanout_calls) == 0

    # Unapproved resume MUST fail closed.
    with pytest.raises(HITLGateViolationError, match="APPROVED"):
        runner.resume_fanout(campaign_id)
    assert len(fanout_calls) == 0

    # Missing user_id / timestamp MUST fail closed even if status is APPROVED.
    with pytest.raises(HITLGateViolationError, match="approved_by_user_id"):
        assert_hitl_approved({"approval_status": "APPROVED", "approved_concept_id": str(concept_id)})

    # Immutable audit log recorded BEFORE resuming past interrupt_before.
    approved_at = utc_now_iso()
    audit_meta = build_hitl_audit_metadata(
        user_id=reviewer_id,
        selected_preview_id=concept_id,
        decision=ApprovalStatus.APPROVED,
        compliance_acknowledged=True,
        notes="Approved for all social ratios.",
        timestamp_iso=approved_at,
    )
    event_log.append("audit_logged")
    assert audit_meta["user_id"] == str(reviewer_id)
    assert audit_meta["selected_preview_id"] == str(concept_id)
    assert audit_meta["decision"] == "APPROVED"
    assert audit_meta["timestamp"] == approved_at

    runner.update_state(
        campaign_id,
        {
            "approval_status": "APPROVED",
            "approved_concept_id": str(concept_id),
            "approved_by_user_id": str(reviewer_id),
            "approved_at": approved_at,
        },
    )
    resumed = runner.resume_fanout(campaign_id)
    assert resumed.next_nodes == ()
    assert resumed.values["status"] == "FANOUT_QUEUED"
    assert resumed.values["fanout_aspect_ratios"] == ["1:1", "4:5", "9:16", "16:9"]
    assert len(fanout_calls) == 1
    assert event_log.index("audit_logged") < event_log.index("fanout_enqueued")

    # Duplicate resume is idempotent and does NOT double-enqueue fan-out.
    runner.resume_fanout(campaign_id)
    assert len(fanout_calls) == 1


@pytest.mark.unit
@pytest.mark.compliance
def test_rbac_restricts_approval_to_reviewer_and_admin() -> None:
    assert_approver_role(UserRole.ADMIN)
    assert_approver_role(UserRole.REVIEWER)
    with pytest.raises(RolePermissionError):
        assert_approver_role(UserRole.CREATIVE)


@pytest.mark.unit
@pytest.mark.compliance
def test_tenant_and_deterministic_thread_isolation() -> None:
    campaign_id = uuid.uuid4()
    client_a = uuid.uuid4()
    client_b = uuid.uuid4()

    assert thread_id_for_campaign(campaign_id) == str(campaign_id)
    validate_campaign_thread_id(campaign_id, str(campaign_id))
    with pytest.raises(TenantAccessError):
        validate_campaign_thread_id(campaign_id, str(uuid.uuid4()))

    assert_campaign_tenant(client_a, client_a)
    with pytest.raises(TenantAccessError):
        assert_campaign_tenant(client_a, client_b)


@pytest.mark.unit
@pytest.mark.compliance
def test_fanout_payload_and_idempotency_key_include_all_four_ratios() -> None:
    campaign_id = uuid.uuid4()
    client_id = uuid.uuid4()
    concept_id = uuid.uuid4()
    reviewer_id = uuid.uuid4()
    job_id = uuid.uuid4()

    req = build_fanout_job_payload(
        job_id=job_id,
        campaign_id=campaign_id,
        client_id=client_id,
        thread_id=thread_id_for_campaign(campaign_id),
        selected_concept_id=concept_id,
        reference_s3_key=f"campaigns/{client_id}/{campaign_id}/preview_1.png",
        seed=101,
        style_key="festive_3d",
        model_key="qwen-image",
        model_filename="qwen-image-fp8.safetensors",
        license_name="Apache 2.0",
        client_profile_type="CONTRACTED_CLIENT",
        requires_spec_watermark=False,
        asci_disclosure_required=True,
        disclosure_label="Visual created using AI",
        sponsored_label=None,
        prompt="Warm festive poster",
        negative_prompt="distorted logo",
        logo_s3_key=None,
        packshot_s3_key=None,
        approved_by_user_id=reviewer_id,
        approved_at_iso=utc_now_iso(),
    )
    assert req.idempotency_key == fanout_idempotency_key(campaign_id, concept_id)
    assert req.payload["aspect_ratios"] == ["1:1", "4:5", "9:16", "16:9"]
    assert req.payload["langgraph_thread_id"] == str(campaign_id)
    assert req.payload["approved_by_user_id"] == str(reviewer_id)


@pytest.mark.unit
@pytest.mark.compliance
def test_internal_callback_secret_and_reconciliation_transitions() -> None:
    assert verify_internal_secret(None, "prod-secret-xyz") is False
    assert verify_internal_secret("wrong", "prod-secret-xyz") is False
    assert verify_internal_secret("CHANGE_ME_LOCAL_ONLY", "CHANGE_ME_LOCAL_ONLY") is False
    assert verify_internal_secret("prod-secret-xyz", "prod-secret-xyz") is True

    assert next_campaign_status_after_job_complete(JobType.GENERATE_CONCEPT_PREVIEWS) == CampaignStatus.AWAITING_APPROVAL
    assert next_campaign_status_after_job_complete(JobType.ASPECT_RATIO_FANOUT) == CampaignStatus.COMPLETED
    assert batch_type_for_job(JobType.GENERATE_CONCEPT_PREVIEWS) == BatchType.PREVIEW
    assert batch_type_for_job(JobType.ASPECT_RATIO_FANOUT) == BatchType.FANOUT
    assert compute_job_status_on_failure(is_dlq=False) == (JobStatus.FAILED, None)
    assert compute_job_status_on_failure(is_dlq=True) == (JobStatus.DLQ, CampaignStatus.FAILED)

    assert requires_compliance_acknowledgment({"requires_cultural_human_review": True}, {}) is True
    assert requires_compliance_acknowledgment({}, {"asci_disclosure_required": True}) is True
    assert requires_compliance_acknowledgment({}, {}) is False


@pytest.mark.unit
@pytest.mark.compliance
def test_campaigns_router_static_guards() -> None:
    src = (REPO_ROOT / "backend" / "app" / "api" / "campaigns.py").read_text(encoding="utf-8")
    assert "require_roles(UserRole.ADMIN, UserRole.REVIEWER)" in src
    assert "for_update=True" in src
    assert "idempotent_replay=True" in src
    assert src.index('action="campaign.hitl_approved"') < src.index("queue.enqueue(fanout_req.payload")
    assert "thread_id_for_campaign(campaign_id)" in src
