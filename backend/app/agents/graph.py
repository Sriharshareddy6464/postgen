"""LangGraph state machine orchestration with mandatory HITL gate.

Invariants (AGENTS.md Section 2.2):
- Deterministic `thread_id == str(campaign_id)`.
- Hard-pause via `interrupt_before=["aspect_ratio_fanout"]` after Batch 1 previews.
- `aspect_ratio_fanout` strictly refuses to execute unless `approval_status == "APPROVED"`,
  `approved_by_user_id` is set, and `approved_at` timestamp is recorded.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypedDict

FANOUT_ASPECT_RATIOS: tuple[str, ...] = ("1:1", "4:5", "9:16", "16:9")
HITL_INTERRUPT_NODE = "aspect_ratio_fanout"


class HITLGateViolationError(PermissionError):
    """Raised whenever code attempts to execute fan-out before explicit human approval."""


class CampaignState(TypedDict, total=False):
    campaign_id: str
    client_id: str
    user_id: str
    prompt: str
    style_key: str
    model_key: str
    model_filename: str
    license_name: str
    client_profile_type: str
    requires_spec_watermark: bool
    trend_urls: list[str]

    # Node outputs
    intent: dict[str, Any]
    festival_ctx: dict[str, Any]
    brand_ctx: dict[str, Any]
    trend_ctx: dict[str, Any]
    brief: dict[str, Any]

    # Batch 1 preview state
    preview_job_id: str
    preview_concepts: list[dict[str, Any]]

    # Mandatory HITL approval fields
    approval_status: str  # "PENDING" | "APPROVED" | "REJECTED" | "CHANGES_REQUESTED"
    approved_concept_id: str
    approved_by_user_id: str
    approved_at: str
    edited_copy: dict[str, Any]
    approval_notes: str

    # Batch 2 production fan-out state
    fanout_job_id: str
    fanout_aspect_ratios: list[str]
    fanout_outputs: list[dict[str, Any]]

    compliance_flags: dict[str, Any]
    status: str
    errors: list[str]


def thread_id_for_campaign(campaign_id: uuid.UUID | str) -> str:
    """Bind LangGraph `thread_id` deterministically to `campaign_id`."""
    return str(campaign_id)


def assert_hitl_approved(state: CampaignState) -> None:
    """Hard runtime guard blocking fan-out unless explicit human approval is present."""
    if state.get("approval_status") != "APPROVED":
        raise HITLGateViolationError(
            "aspect_ratio_fanout blocked: approval_status must be 'APPROVED'."
        )
    if not str(state.get("approved_by_user_id") or "").strip():
        raise HITLGateViolationError(
            "aspect_ratio_fanout blocked: approved_by_user_id is required."
        )
    if not str(state.get("approved_at") or "").strip():
        raise HITLGateViolationError(
            "aspect_ratio_fanout blocked: approved_at timestamp is required."
        )
    if not str(state.get("approved_concept_id") or "").strip():
        raise HITLGateViolationError(
            "aspect_ratio_fanout blocked: approved_concept_id is required."
        )


def make_aspect_ratio_fanout_node(
    enqueue_fanout_fn: Callable[[CampaignState], dict[str, Any]],
) -> Callable[[CampaignState], dict[str, Any]]:
    """Wrap the fan-out enqueue callable with the mandatory HITL gate guard."""

    def _node(state: CampaignState) -> dict[str, Any]:
        assert_hitl_approved(state)
        result = enqueue_fanout_fn(state)
        return {
            **result,
            "fanout_aspect_ratios": list(FANOUT_ASPECT_RATIOS),
            "status": "FANOUT_QUEUED",
        }

    return _node


def build_langgraph(
    *,
    extract_intent_node: Callable[[CampaignState], dict[str, Any]],
    festival_rag_node: Callable[[CampaignState], dict[str, Any]],
    brand_rag_node: Callable[[CampaignState], dict[str, Any]],
    browser_trend_node: Callable[[CampaignState], dict[str, Any]],
    synthesize_brief_node: Callable[[CampaignState], dict[str, Any]],
    enqueue_preview_node: Callable[[CampaignState], dict[str, Any]],
    enqueue_fanout_fn: Callable[[CampaignState], dict[str, Any]],
    checkpointer: Any,
) -> Any:
    """Compile the real LangGraph StateGraph with `interrupt_before=['aspect_ratio_fanout']`."""
    from langgraph.graph import END, START, StateGraph

    def _merge_parallel(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
        merged = dict(left or {})
        merged.update(right or {})
        return merged

    graph = StateGraph(CampaignState)
    graph.add_node("extract_intent", extract_intent_node)
    graph.add_node("festival_rag", festival_rag_node)
    graph.add_node("brand_rag", brand_rag_node)
    graph.add_node("browser_trend_agent", browser_trend_node)
    graph.add_node("synthesize_brief", synthesize_brief_node)
    graph.add_node("enqueue_preview_batch", enqueue_preview_node)
    graph.add_node(HITL_INTERRUPT_NODE, make_aspect_ratio_fanout_node(enqueue_fanout_fn))

    # 1. Intent extraction
    graph.add_edge(START, "extract_intent")
    # 2. Parallel Chained RAG + safe browser trend retrieval
    graph.add_edge("extract_intent", "festival_rag")
    graph.add_edge("extract_intent", "brand_rag")
    graph.add_edge("extract_intent", "browser_trend_agent")
    # 3. Join into Campaign Synthesizer
    graph.add_edge("festival_rag", "synthesize_brief")
    graph.add_edge("brand_rag", "synthesize_brief")
    graph.add_edge("browser_trend_agent", "synthesize_brief")
    # 4. Batch 1 preview enqueue
    graph.add_edge("synthesize_brief", "enqueue_preview_batch")
    # 5. Hard HITL gate before Batch 2 fan-out
    graph.add_edge("enqueue_preview_batch", HITL_INTERRUPT_NODE)
    graph.add_edge(HITL_INTERRUPT_NODE, END)

    _ = _merge_parallel  # Reserved for custom state reducers if expanded in Phase 2.
    return graph.compile(checkpointer=checkpointer, interrupt_before=[HITL_INTERRUPT_NODE])


@dataclass
class StepSnapshot:
    """Checkpoint snapshot mirror used by the lightweight offline pipeline runner."""

    values: dict[str, Any]
    next_nodes: tuple[str, ...] = field(default_factory=tuple)


class DeterministicCampaignRunner:
    """Dependency-injected campaign workflow runner mirroring the LangGraph state machine.

    Uses the exact same node contracts, `thread_id == str(campaign_id)`, and
    `interrupt_before=["aspect_ratio_fanout"]` pause/resume semantics so both
    offline pytest suites and environments without live LangGraph/Postgres can
    exercise the full HITL gate deterministically.
    """

    def __init__(
        self,
        *,
        extract_intent_node: Callable[[CampaignState], dict[str, Any]],
        festival_rag_node: Callable[[CampaignState], dict[str, Any]],
        brand_rag_node: Callable[[CampaignState], dict[str, Any]],
        browser_trend_node: Callable[[CampaignState], dict[str, Any]],
        synthesize_brief_node: Callable[[CampaignState], dict[str, Any]],
        enqueue_preview_node: Callable[[CampaignState], dict[str, Any]],
        enqueue_fanout_fn: Callable[[CampaignState], dict[str, Any]],
    ) -> None:
        self._extract_intent = extract_intent_node
        self._festival_rag = festival_rag_node
        self._brand_rag = brand_rag_node
        self._browser_trend = browser_trend_node
        self._synthesize_brief = synthesize_brief_node
        self._enqueue_preview = enqueue_preview_node
        self._fanout = make_aspect_ratio_fanout_node(enqueue_fanout_fn)
        self._checkpoints: dict[str, StepSnapshot] = {}

    def start(self, initial_state: CampaignState) -> StepSnapshot:
        thread_id = thread_id_for_campaign(initial_state["campaign_id"])
        state: CampaignState = dict(initial_state)  # type: ignore[assignment]
        state.update(self._extract_intent(state))
        state.update(self._festival_rag(state))
        state.update(self._brand_rag(state))
        state.update(self._browser_trend(state))
        state.update(self._synthesize_brief(state))
        state.update(self._enqueue_preview(state))
        state["approval_status"] = "PENDING"
        # Hard pause right before `aspect_ratio_fanout`.
        snapshot = StepSnapshot(values=dict(state), next_nodes=(HITL_INTERRUPT_NODE,))
        self._checkpoints[thread_id] = snapshot
        return snapshot

    def get_state(self, campaign_id: uuid.UUID | str) -> StepSnapshot:
        return self._checkpoints[thread_id_for_campaign(campaign_id)]

    def update_state(self, campaign_id: uuid.UUID | str, updates: dict[str, Any]) -> StepSnapshot:
        thread_id = thread_id_for_campaign(campaign_id)
        snap = self._checkpoints[thread_id]
        merged = {**snap.values, **updates}
        updated = StepSnapshot(values=merged, next_nodes=snap.next_nodes)
        self._checkpoints[thread_id] = updated
        return updated

    def resume_fanout(self, campaign_id: uuid.UUID | str) -> StepSnapshot:
        thread_id = thread_id_for_campaign(campaign_id)
        snap = self._checkpoints[thread_id]
        if HITL_INTERRUPT_NODE not in snap.next_nodes:
            return snap
        state: CampaignState = dict(snap.values)  # type: ignore[assignment]
        state.update(self._fanout(state))
        completed = StepSnapshot(values=dict(state), next_nodes=())
        self._checkpoints[thread_id] = completed
        return completed
