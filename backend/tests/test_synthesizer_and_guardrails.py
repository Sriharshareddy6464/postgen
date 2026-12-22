"""Offline mocked tests for Intent Extraction, Cultural Checks, and Campaign Synthesizer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import uuid

import pytest

from backend.app.agents.cultural_checks import evaluate_cultural_sensitivity
from backend.app.agents.intent import DisallowedPromptError, extract_intent
from backend.app.agents.llm import LLMClient
from backend.app.agents.schemas import (
    AnchoredBrandAsset,
    BrandContext,
    CampaignBrief,
    ExtractedIntent,
    FestivalContext,
    StructuralTrendMetadata,
)
from backend.app.agents.synthesizer import (
    ASCIProhibitedContentError,
    synthesize_campaign_brief,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class MockLLMClient(LLMClient):
    def __init__(self, response: dict[str, Any]) -> None:
        self._response = response

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        return dict(self._response)


def _sample_brand_ctx() -> BrandContext:
    return BrandContext(
        client_id=uuid.uuid4(),
        client_name="Aura Spice Co.",
        profile_type="CONTRACTED_CLIENT",
        requires_spec_watermark=False,
        hex_palette=["#8B1E1E", "#E6A100"],
        allowed_claims=["Single-origin roasted Indian spices", "No artificial colors added"],
        anchored_assets=[
            AnchoredBrandAsset(
                asset_id=str(uuid.uuid4()),
                asset_type="logo",
                label="Aura Logo PNG",
                s3_key="clients/demo/logos/aura.png",
            )
        ],
    )


def _sample_festival_ctx(name: str = "Christmas", flags: list[str] | None = None) -> FestivalContext:
    return FestivalContext(
        festival_name=name,
        region="Pan-India",
        motifs=["fairy lights", "pine tree", "stars"],
        color_palette=["#B22222", "#FFD700"],
        tone="warm and joyful",
        cultural_redline_flags=flags or [],
        requires_cultural_human_review=bool(flags),
    )


@pytest.mark.unit
@pytest.mark.compliance
def test_synthesizer_emits_strict_campaign_brief_and_strips_hallucinations() -> None:
    mock_llm = MockLLMClient(
        {
            "visual_prompt": "Warm Christmas tabletop scene with fairy lights and clean center stage for anchored packshot",
            "negative_prompt": "garbled text, distorted logo",
            "headline_copy": "Warm Festive Flavors — 50% OFF Today!",
            "subheadline_copy": "Single-origin roasted Indian spices",
            "cta_text": "Shop Now for ₹99",
            "social_caption": "Bring home cozy Christmas flavors crafted with no artificial colors added.",
            "hashtags": ["#ChristmasWarmth", "FestiveCooking"],
            "claims_used": [
                "Single-origin roasted Indian spices",
                "100% organic doctor-approved",
                "Flat 50% OFF",
            ],
        }
    )
    intent = ExtractedIntent(
        brand_query="Aura Spice Co.",
        festival_or_event="Christmas",
        style_key="festive_3d",
        uses_ai_influencer_or_likeness=True,
    )
    brief = synthesize_campaign_brief(
        user_prompt="Create Christmas poster for Aura Spice Co.",
        intent=intent,
        brand_ctx=_sample_brand_ctx(),
        festival_ctx=_sample_festival_ctx(),
        trend_ctx=StructuralTrendMetadata(status="fallback"),
        llm_client=mock_llm,
    )

    assert isinstance(brief, CampaignBrief)
    assert brief.asci_disclosure_required is True
    assert brief.asci_compliance.suggested_label == "Visual/Audio created using AI"

    verified_texts = [c.claim_text for c in brief.verified_claims_used]
    assert "Single-origin roasted Indian spices" in verified_texts
    assert "100% organic doctor-approved" not in verified_texts
    assert "Flat 50% OFF" not in verified_texts

    assert "50% OFF" not in brief.headline_copy
    assert "₹99" not in brief.cta_text
    assert brief.stripped_unverified_claims
    assert len(brief.anchored_assets) == 1


@pytest.mark.unit
@pytest.mark.compliance
def test_synthesizer_allows_explicit_user_prompt_offer() -> None:
    mock_llm = MockLLMClient(
        {
            "visual_prompt": "Clean festive poster with warm lighting and open anchor zone for product packshot",
            "headline_copy": "Festive Joy — 20% OFF",
            "social_caption": "Enjoy 20% OFF this Christmas.",
            "claims_used": ["20% OFF"],
        }
    )
    intent = ExtractedIntent(
        brand_query="Aura Spice Co.",
        festival_or_event="Christmas",
        explicit_user_offers_or_claims=["20% OFF"],
    )
    brief = synthesize_campaign_brief(
        user_prompt="Create Christmas poster with 20% OFF offer",
        intent=intent,
        brand_ctx=_sample_brand_ctx(),
        festival_ctx=_sample_festival_ctx(),
        trend_ctx=StructuralTrendMetadata(status="fallback"),
        llm_client=mock_llm,
    )
    assert brief.asci_disclosure_required is False
    assert any(c.claim_text == "20% OFF" and c.source == "user_prompt" for c in brief.verified_claims_used)
    assert "20% OFF" in brief.headline_copy


@pytest.mark.unit
@pytest.mark.compliance
def test_synthesizer_blocks_asci_prohibited_content() -> None:
    mock_llm = MockLLMClient({"visual_prompt": "should not be called"})
    with pytest.raises(ASCIProhibitedContentError, match="fictional_authority_figure"):
        synthesize_campaign_brief(
            user_prompt="Create an ad with an AI doctor endorsing this spice mix",
            intent=ExtractedIntent(brand_query="Aura Spice Co.", festival_or_event="Diwali"),
            brand_ctx=_sample_brand_ctx(),
            festival_ctx=_sample_festival_ctx("Diwali"),
            trend_ctx=StructuralTrendMetadata(status="fallback"),
            llm_client=mock_llm,
        )


@pytest.mark.unit
@pytest.mark.compliance
def test_intent_blocks_meity_deepfake_request() -> None:
    mock_llm = MockLLMClient({})
    with pytest.raises(DisallowedPromptError, match="deepfake_or_impersonation"):
        extract_intent("Make a deepfake celebrity poster", llm_client=mock_llm)


@pytest.mark.unit
@pytest.mark.compliance
def test_cultural_redline_flags_propagate_to_brief() -> None:
    flags = evaluate_cultural_sensitivity(
        prompt="Place Ganesha idol directly on disposable food wrapper packaging",
        festival_name="Ganesh Chaturthi",
    )
    assert any("DEITY_ON_CONSUMABLE" in f for f in flags)

    mock_llm = MockLLMClient(
        {
            "visual_prompt": "Festive Ganesh Chaturthi ambient scene with marigold flowers and brass lamps",
            "headline_copy": "Warm Festive Wishes",
            "social_caption": "Celebrating auspicious beginnings.",
            "claims_used": [],
        }
    )
    brief = synthesize_campaign_brief(
        user_prompt="Ganesh Chaturthi festive post",
        intent=ExtractedIntent(brand_query="Aura Spice Co.", festival_or_event="Ganesh Chaturthi"),
        brand_ctx=_sample_brand_ctx(),
        festival_ctx=_sample_festival_ctx("Ganesh Chaturthi", flags=flags),
        trend_ctx=StructuralTrendMetadata(status="fallback"),
        llm_client=mock_llm,
    )
    assert brief.requires_cultural_human_review is True
    assert brief.cultural_redline_flags == flags

    eid_flags = evaluate_cultural_sensitivity(prompt="Eid poster with beer bottle", festival_name="Eid")
    assert any("RELIGIOUS_SENSITIVITY_EID" in f for f in eid_flags)

    pongal_flags = evaluate_cultural_sensitivity(prompt="Pongal banner with bright kites", festival_name="Pongal")
    assert any("REGIONAL_ICONOGRAPHY_MISMATCH" in f for f in pongal_flags)


@pytest.mark.unit
@pytest.mark.compliance
def test_brand_rag_requires_mandatory_client_id() -> None:
    source = (REPO_ROOT / "backend" / "app" / "agents" / "brand_rag.py").read_text(encoding="utf-8")
    assert "client_id: uuid.UUID," in source
    assert "BrandKnowledgeChunk.client_id == client_id" in source
    assert "ClientAsset.client_id == client_id" in source
    assert "Client.id == client_id" in source
