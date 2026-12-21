"""Strict Pydantic v2 contracts for Milestone 3 agents and CampaignBrief output."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ExtractedIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_query: str = Field(min_length=1, max_length=255)
    client_id: uuid.UUID | None = None
    festival_or_event: str | None = Field(default=None, max_length=128)
    region: str = Field(default="Pan-India", max_length=128)
    style_key: str | None = Field(default=None, max_length=100)
    target_platforms: list[str] = Field(default_factory=lambda: ["instagram_feed", "reels", "carousel", "youtube"])
    aspect_ratios: list[str] = Field(default_factory=lambda: ["1:1", "4:5", "9:16", "16:9"])
    explicit_user_offers_or_claims: list[str] = Field(default_factory=list)
    language: str = Field(default="en", max_length=32)
    tone_override: str | None = Field(default=None, max_length=128)
    is_paid_recommendation: bool = False
    uses_ai_influencer_or_likeness: bool = False
    uses_fabricated_realistic_setting: bool = False
    uses_unbuilt_future_product: bool = False


class FestivalContext(BaseModel):
    festival_name: str
    region: str = "Pan-India"
    dates: dict[str, str | int] = Field(default_factory=dict)
    motifs: list[str] = Field(default_factory=list)
    color_palette: list[str] = Field(default_factory=list)
    tone: str = "warm and celebratory"
    cultural_redlines: list[str] = Field(default_factory=list)
    summary_text: str = ""
    cultural_redline_flags: list[str] = Field(default_factory=list)
    requires_cultural_human_review: bool = False


class AnchoredBrandAsset(BaseModel):
    asset_id: str
    asset_type: Literal["logo", "packshot", "lora", "reference"]
    label: str
    s3_key: str


class BrandKnowledgeSnippet(BaseModel):
    chunk_id: str
    source_type: str
    content: str


class BrandContext(BaseModel):
    client_id: uuid.UUID
    client_name: str
    profile_type: Literal["CONTRACTED_CLIENT", "INTERNAL_SPEC"]
    requires_spec_watermark: bool = True
    hex_palette: list[str] = Field(default_factory=list)
    typography_rules: dict[str, str] = Field(default_factory=dict)
    brand_guidelines: str = ""
    allowed_claims: list[str] = Field(default_factory=list)
    disclaimer_text: str | None = None
    anchored_assets: list[AnchoredBrandAsset] = Field(default_factory=list)
    knowledge_snippets: list[BrandKnowledgeSnippet] = Field(default_factory=list)


class StructuralTrendMetadata(BaseModel):
    """Structural-only metadata extracted by the safe browser agent.

    Invariant: NEVER contains competitor image URLs, raw media bytes, or
    copyrighted artwork references.
    """

    model_config = ConfigDict(extra="forbid")

    source: str = "fallback"
    status: Literal["ok", "robots_disallowed", "timeout", "error", "fallback"] = "fallback"
    layout_archetypes: list[str] = Field(default_factory=list)
    color_palette_hex: list[str] = Field(default_factory=list)
    hook_formats: list[str] = Field(default_factory=list)
    caption_tone: str = "festive, concise, action-oriented"
    hashtag_themes: list[str] = Field(default_factory=list)
    notes: str = ""


class VerifiedClaimRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_text: str = Field(min_length=1)
    source: str = Field(
        min_length=1,
        description="Origin tag such as 'brand_vault:allowed_claims', 'brand_vault:<chunk_id>', or 'user_prompt'.",
    )


class ASCIComplianceSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prohibited_hits: list[str] = Field(default_factory=list)
    is_blocked: bool = False
    requires_ai_label: bool = False
    suggested_label: str | None = None
    is_paid_recommendation: bool = False
    sponsored_label: str | None = None
    exempt_reasons: list[str] = Field(default_factory=list)


class CampaignBrief(BaseModel):
    """Validated structured Campaign Brief emitted by the Campaign Synthesizer."""

    model_config = ConfigDict(extra="forbid")

    visual_prompt: str = Field(min_length=10)
    negative_prompt: str = Field(
        default="garbled text, distorted logo, fake watermark, altered packaging, low quality"
    )
    headline_copy: str = Field(min_length=1, max_length=160)
    subheadline_copy: str = Field(default="", max_length=240)
    cta_text: str = Field(default="", max_length=80)
    social_caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[str] = Field(default_factory=list)
    anchored_assets: list[AnchoredBrandAsset] = Field(default_factory=list)

    # Required Milestone 3 compliance & grounding fields:
    asci_disclosure_required: bool
    cultural_redline_flags: list[str] = Field(default_factory=list)
    verified_claims_used: list[VerifiedClaimRef] = Field(default_factory=list)

    stripped_unverified_claims: list[str] = Field(default_factory=list)
    requires_cultural_human_review: bool = False
    requires_spec_watermark: bool = False
    asci_compliance: ASCIComplianceSummary = Field(default_factory=ASCIComplianceSummary)
