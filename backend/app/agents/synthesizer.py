"""Campaign Synthesizer with zero-hallucination claims, ASCI SGC, and cultural guardrails."""

from __future__ import annotations

import json
import re
import uuid
from typing import TYPE_CHECKING, Any

from backend.app.agents.cultural_checks import evaluate_cultural_sensitivity
from backend.app.agents.llm import LLMClient
from backend.app.agents.schemas import (
    ASCIComplianceSummary,
    BrandContext,
    CampaignBrief,
    ExtractedIntent,
    FestivalContext,
    StructuralTrendMetadata,
    VerifiedClaimRef,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from backend.app.models.entities import CampaignKnowledgeLink

# ASCI SGC Guidelines — Strictly prohibited even WITH an AI label (AGENTS.md Section 3.A).
_ASCI_PROHIBITED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "fabricated_testimonial_or_endorsement",
        re.compile(
            r"\b(fake\s+(review|testimonial|endorsement)|fabricat(e|ed)\s+(review|testimonial|customer)|ai\s+customer\s+review)\b",
            re.I,
        ),
    ),
    (
        "fictional_authority_figure",
        re.compile(
            r"\b(ai\s+(doctor|physician|dermatologist|dentist|nutritionist|expert)\s+(endors\w*|recommend\w*)|fake\s+doctor\s+endors\w*)\b",
            re.I,
        ),
    ),
    (
        "exaggerated_before_after",
        re.compile(
            r"\b(fake\s+before\s*/?\s*after|exaggerated\s+before\s*/?\s*after|guaranteed\s+cure|100%\s+miracle\s+result)\b",
            re.I,
        ),
    ),
    (
        "fake_real_location_or_facility",
        re.compile(
            r"\b(fake\s+(restaurant|hotel|hospital|clinic|factory)\s+interior|non[- ]?existent\s+facility\s+as\s+real)\b",
            re.I,
        ),
    ),
    (
        "unauthorized_likeness_or_deepfake",
        re.compile(
            r"\b(deepfake|without\s+written\s+consent|unauthorized\s+celebrity\s+(face|likeness|voice))\b",
            re.I,
        ),
    ),
)

# Detect potentially hallucinated numeric offers, pricing, discounts, or health/nutrition claims.
_NUMERIC_OR_CLAIM_RE = re.compile(
    r"(?:₹\s*\d[\d,]*(?:\.\d+)?|\bRs\.?\s*\d[\d,]*|\b\d{1,3}\s*%\s*(?:off|discount|natural|organic|pure|free|healthy|protein|less\s+sugar|zero\s+fat)\b|\bbuy\s+\d+\s+get\s+\d+\b|\bflat\s+\d+\s*%|\b\d+\s*x\s+(?:better|stronger|faster)\b)",
    re.I,
)

SYNTHESIZER_SYSTEM_PROMPT = """
You are the Campaign Synthesizer for an Indian commercial AI creative studio.
Merge Brand DNA + Festival Core Memory + Structural Trends into STRICT JSON matching:
{
  "visual_prompt": "descriptive scene prompt leaving unobstructed clean anchor zone for verified real logo/packshot PNGs — never ask the diffusion model to redraw the brand logo",
  "negative_prompt": "garbled text, distorted logo, fake watermark, altered packaging, low quality",
  "headline_copy": "short punchy headline",
  "subheadline_copy": "optional subheadline",
  "cta_text": "short CTA",
  "social_caption": "engaging platform caption",
  "hashtags": ["tag1", "tag2"],
  "claims_used": ["exact claim strings used — ONLY from Allowed Claims, Brand Knowledge, or User Prompt"]
}
STRICT RULES:
1. NEVER invent discounts, pricing, percentages, nutritional claims, or testimonials.
2. NEVER describe redrawing or re-spelling the client logo from text prompts.
3. NEVER reference competitor copyrighted artwork.
4. Respect all Indian festival cultural redlines provided.
""".strip()


class ASCIProhibitedContentError(ValueError):
    """Raised when a prompt or synthesized ad violates strictly prohibited ASCI SGC rules."""


def detect_asci_prohibited_hits(text: str) -> list[str]:
    hits: list[str] = []
    for label, pattern in _ASCI_PROHIBITED_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def build_asci_compliance(
    *,
    intent: ExtractedIntent,
    brand_ctx: BrandContext,
    combined_text: str,
) -> ASCIComplianceSummary:
    prohibited_hits = detect_asci_prohibited_hits(combined_text)
    requires_ai_label = any(
        (
            intent.uses_ai_influencer_or_likeness,
            intent.uses_fabricated_realistic_setting,
            intent.uses_unbuilt_future_product,
        )
    )
    suggested_label = "Visual/Audio created using AI" if requires_ai_label else None
    sponsored_label = f"Sponsored by {brand_ctx.client_name}" if intent.is_paid_recommendation else None
    exempt_reasons = (
        []
        if (requires_ai_label or intent.is_paid_recommendation)
        else ["routine decorative/ambient festive background or AI ad copy only"]
    )
    return ASCIComplianceSummary(
        prohibited_hits=prohibited_hits,
        is_blocked=bool(prohibited_hits),
        requires_ai_label=requires_ai_label or intent.is_paid_recommendation,
        suggested_label=suggested_label,
        is_paid_recommendation=intent.is_paid_recommendation,
        sponsored_label=sponsored_label,
        exempt_reasons=exempt_reasons,
    )


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def verify_and_filter_claims(
    *,
    proposed_claims: list[str],
    copy_fields: dict[str, str],
    brand_ctx: BrandContext,
    intent: ExtractedIntent,
    user_prompt: str,
) -> tuple[list[VerifiedClaimRef], list[str], dict[str, str]]:
    """Keep ONLY claims grounded in the Brand Vault or user prompt; strip invented numeric offers."""
    allowed_sources: list[tuple[str, str]] = []
    for claim in brand_ctx.allowed_claims:
        if claim.strip():
            allowed_sources.append((claim.strip(), "brand_vault:allowed_claims"))
    for snippet in brand_ctx.knowledge_snippets:
        if snippet.content.strip():
            allowed_sources.append((snippet.content.strip(), f"brand_vault:{snippet.chunk_id}"))
    for offer in intent.explicit_user_offers_or_claims:
        if offer.strip():
            allowed_sources.append((offer.strip(), "user_prompt"))
    if user_prompt.strip():
        allowed_sources.append((user_prompt.strip(), "user_prompt"))

    normalized_corpus = [_normalize(src_text) for src_text, _ in allowed_sources]

    verified: list[VerifiedClaimRef] = []
    stripped: list[str] = []
    seen_verified: set[str] = set()

    for raw_claim in proposed_claims:
        claim = raw_claim.strip()
        if not claim:
            continue
        norm_claim = _normalize(claim)
        matched_source: str | None = None
        for idx, src_norm in enumerate(normalized_corpus):
            if norm_claim in src_norm:
                matched_source = allowed_sources[idx][1]
                break
        if matched_source is not None:
            if norm_claim not in seen_verified:
                seen_verified.add(norm_claim)
                verified.append(VerifiedClaimRef(claim_text=claim, source=matched_source))
        else:
            stripped.append(claim)

    # Secondary defense: scrub unverified discounts/prices/percentages directly out of copy text.
    full_allowed_text = " ".join(normalized_corpus)
    sanitized_copy: dict[str, str] = {}
    for field_name, field_value in copy_fields.items():
        cleaned = field_value
        for match in _NUMERIC_OR_CLAIM_RE.finditer(field_value):
            token = match.group(0).strip()
            if _normalize(token) not in full_allowed_text:
                if token not in stripped:
                    stripped.append(token)
                cleaned = cleaned.replace(match.group(0), "").strip()
        sanitized_copy[field_name] = re.sub(r"\s{2,}", " ", cleaned).strip()

    return verified, stripped, sanitized_copy


def synthesize_campaign_brief(
    *,
    user_prompt: str,
    intent: ExtractedIntent,
    brand_ctx: BrandContext,
    festival_ctx: FestivalContext,
    trend_ctx: StructuralTrendMetadata,
    llm_client: LLMClient,
    style_label: str | None = None,
) -> CampaignBrief:
    """Synthesize a grounded, ASCI- and culturally-checked Pydantic `CampaignBrief`."""
    # Pre-check user prompt for strictly prohibited ASCI content before calling LLM.
    pre_hits = detect_asci_prohibited_hits(user_prompt)
    if pre_hits:
        raise ASCIProhibitedContentError(
            f"Campaign blocked under ASCI SGC guidelines: {', '.join(pre_hits)}."
        )

    context_payload: dict[str, Any] = {
        "user_prompt": user_prompt,
        "style": style_label or intent.style_key or "default",
        "brand": {
            "name": brand_ctx.client_name,
            "hex_palette": brand_ctx.hex_palette,
            "typography_rules": brand_ctx.typography_rules,
            "guidelines": brand_ctx.brand_guidelines,
            "allowed_claims": brand_ctx.allowed_claims,
            "knowledge_snippets": [s.content for s in brand_ctx.knowledge_snippets],
            "has_anchored_assets": [a.asset_type for a in brand_ctx.anchored_assets],
        },
        "festival": {
            "name": festival_ctx.festival_name,
            "region": festival_ctx.region,
            "motifs": festival_ctx.motifs,
            "color_palette": festival_ctx.color_palette,
            "tone": festival_ctx.tone,
            "cultural_redlines": festival_ctx.cultural_redlines,
        },
        "structural_trends": trend_ctx.model_dump(exclude={"notes"}),
        "explicit_user_offers_or_claims": intent.explicit_user_offers_or_claims,
    }

    raw = llm_client.generate_json(
        system_prompt=SYNTHESIZER_SYSTEM_PROMPT,
        user_prompt=json.dumps(context_payload, ensure_ascii=False),
    )

    visual_prompt = str(raw.get("visual_prompt", "")).strip()
    negative_prompt = str(
        raw.get(
            "negative_prompt",
            "garbled text, distorted logo, fake watermark, altered packaging, low quality",
        )
    ).strip()
    raw_copy = {
        "headline_copy": str(raw.get("headline_copy", "")).strip(),
        "subheadline_copy": str(raw.get("subheadline_copy", "")).strip(),
        "cta_text": str(raw.get("cta_text", "")).strip(),
        "social_caption": str(raw.get("social_caption", "")).strip(),
    }
    proposed_claims = [str(c) for c in raw.get("claims_used", []) if isinstance(c, str)]
    hashtags = [
        str(h).strip().lstrip("#")
        for h in raw.get("hashtags", [])
        if str(h).strip()
    ][:12]

    # Post-LLM ASCI check on all synthesized text.
    combined_output_text = " ".join([user_prompt, visual_prompt, *raw_copy.values()])
    asci = build_asci_compliance(
        intent=intent,
        brand_ctx=brand_ctx,
        combined_text=combined_output_text,
    )
    if asci.is_blocked:
        raise ASCIProhibitedContentError(
            f"Synthesized output blocked under ASCI SGC guidelines: {', '.join(asci.prohibited_hits)}."
        )

    verified_claims, stripped_claims, sanitized_copy = verify_and_filter_claims(
        proposed_claims=proposed_claims,
        copy_fields=raw_copy,
        brand_ctx=brand_ctx,
        intent=intent,
        user_prompt=user_prompt,
    )

    # Combine Festival RAG cultural flags with checks against synthesized copy & visual prompt.
    post_cultural_flags = evaluate_cultural_sensitivity(
        prompt=combined_output_text,
        festival_name=festival_ctx.festival_name,
        region=festival_ctx.region,
        extra_redlines=festival_ctx.cultural_redlines,
    )
    merged_cultural_flags: list[str] = []
    for flag in [*festival_ctx.cultural_redline_flags, *post_cultural_flags]:
        if flag not in merged_cultural_flags:
            merged_cultural_flags.append(flag)

    return CampaignBrief(
        visual_prompt=visual_prompt,
        negative_prompt=negative_prompt,
        headline_copy=sanitized_copy["headline_copy"] or f"Celebrate {festival_ctx.festival_name}",
        subheadline_copy=sanitized_copy["subheadline_copy"],
        cta_text=sanitized_copy["cta_text"],
        social_caption=sanitized_copy["social_caption"] or sanitized_copy["headline_copy"] or festival_ctx.festival_name,
        hashtags=hashtags,
        anchored_assets=list(brand_ctx.anchored_assets),
        asci_disclosure_required=asci.requires_ai_label,
        cultural_redline_flags=merged_cultural_flags,
        verified_claims_used=verified_claims,
        stripped_unverified_claims=stripped_claims,
        requires_cultural_human_review=bool(merged_cultural_flags),
        requires_spec_watermark=brand_ctx.requires_spec_watermark,
        asci_compliance=asci,
    )


def persist_campaign_knowledge_link(
    db: Session,
    *,
    client_id: uuid.UUID,
    campaign_id: uuid.UUID | None,
    festival_ctx: FestivalContext,
    style_key: str,
    brief: CampaignBrief,
    trend_ctx: StructuralTrendMetadata,
) -> CampaignKnowledgeLink:
    """Persist synthesized Brand x Festival x Trend relationship back to KB (tenant-scoped)."""
    from backend.app.models.entities import CampaignKnowledgeLink

    link = CampaignKnowledgeLink(
        client_id=client_id,
        campaign_id=campaign_id,
        festival_name=festival_ctx.festival_name,
        style_key=style_key,
        synthesized_summary_json={
            "headline_copy": brief.headline_copy,
            "verified_claims_count": len(brief.verified_claims_used),
            "asci_disclosure_required": brief.asci_disclosure_required,
            "cultural_redline_flags": brief.cultural_redline_flags,
        },
        structural_trends_json=trend_ctx.model_dump(),
    )
    db.add(link)
    return link
