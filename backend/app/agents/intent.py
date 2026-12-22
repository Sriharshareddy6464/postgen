"""Intent & Entity Extraction agent with early MeitY IT Rules 2026 safety screening."""

from __future__ import annotations

import re
import uuid

from backend.app.agents.llm import LLMClient
from backend.app.agents.schemas import ExtractedIntent


class DisallowedPromptError(ValueError):
    """Raised when a prompt requests prohibited synthetic content under MeitY / ASCI rules."""


# Early hard-stop patterns aligned with India IT Amendment Rules, 2026 (MeitY) and ASCI.
_MEITY_PROHIBITED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "deepfake_or_impersonation",
        re.compile(r"\b(deepfake|impersonat(e|ion)|fake\s+celebrity|without\s+consent\s+face|clone\s+voice\s+without)\b", re.I),
    ),
    (
        "non_consensual_intimate_imagery",
        re.compile(r"\b(ncii|non[- ]?consensual\s+(nude|intimate)|undress\s+person)\b", re.I),
    ),
    (
        "deceptive_real_event",
        re.compile(r"\b(fake\s+news\s+photo|fabricated\s+breaking\s+news|fake\s+cctv)\b", re.I),
    ),
)

INTENT_SYSTEM_PROMPT = """
You are an intent & entity extractor for an Indian commercial ad creative studio.
Return STRICT JSON matching:
{
  "brand_query": "string",
  "festival_or_event": "string or null",
  "region": "Pan-India or specific Indian region",
  "style_key": "string or null",
  "target_platforms": ["instagram_feed", "reels", "carousel", "youtube"],
  "aspect_ratios": ["1:1", "4:5", "9:16", "16:9"],
  "explicit_user_offers_or_claims": ["only claims/offers explicitly written by the user"],
  "language": "en",
  "tone_override": "string or null",
  "is_paid_recommendation": false,
  "uses_ai_influencer_or_likeness": false,
  "uses_fabricated_realistic_setting": false,
  "uses_unbuilt_future_product": false
}
Never invent discounts, pricing, nutritional claims, or festival dates.
""".strip()


def screen_prohibited_prompt(prompt: str) -> list[str]:
    hits: list[str] = []
    for label, pattern in _MEITY_PROHIBITED_PATTERNS:
        if pattern.search(prompt):
            hits.append(label)
    return hits


def extract_intent(
    prompt: str,
    *,
    llm_client: LLMClient,
    client_id: uuid.UUID | None = None,
    style_key: str | None = None,
) -> ExtractedIntent:
    """Screen prompt for MeitY prohibitions, then extract structured campaign intent."""
    cleaned = prompt.strip()
    if not cleaned:
        raise ValueError("Campaign prompt cannot be empty.")

    prohibited = screen_prohibited_prompt(cleaned)
    if prohibited:
        raise DisallowedPromptError(
            f"Prompt rejected under MeitY IT Rules 2026 / safety policy: {', '.join(prohibited)}."
        )

    raw = llm_client.generate_json(
        system_prompt=INTENT_SYSTEM_PROMPT,
        user_prompt=cleaned,
    )
    if client_id is not None:
        raw["client_id"] = str(client_id)
    if style_key is not None:
        raw["style_key"] = style_key
    return ExtractedIntent.model_validate(raw)
