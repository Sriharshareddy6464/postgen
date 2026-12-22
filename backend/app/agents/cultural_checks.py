"""Pure-Python Indian festival cultural sensitivity checks (zero DB dependency)."""

from __future__ import annotations

import re

_DEITY_PATTERN = re.compile(
    r"\b(ganesh(a)?|lakshmi|shiva|krishna|ram(a)?|durga|saraswati|hanuman|jesus|mary|deity|god\s+statue|idol)\b",
    re.I,
)
_CONSUMABLE_OR_TABOO_PATTERN = re.compile(
    r"\b(wrapper|packaging|can|bottle|disposable|alcohol|beer|whisky|wine|meat|pork|beef|tobacco|cigarette)\b",
    re.I,
)
_STEREOTYPE_PATTERN = re.compile(
    r"\b(caricature|stereotype|mock(ing)?|funny\s+accent|comic\s+tribal|primitive)\b",
    re.I,
)
_PONGAL_KITE_MISMATCH = re.compile(r"\bkite(s)?\b", re.I)
_EID_TABOO_PATTERN = re.compile(r"\b(alcohol|beer|whisky|wine|pork|bacon)\b", re.I)


def evaluate_cultural_sensitivity(
    *,
    prompt: str,
    festival_name: str,
    region: str = "Pan-India",
    extra_redlines: list[str] | None = None,
) -> list[str]:
    """Cross-check prompt text against Indian festival cultural sensitivity redlines."""
    flags: list[str] = []
    fest_lower = festival_name.strip().lower()

    if _DEITY_PATTERN.search(prompt) and _CONSUMABLE_OR_TABOO_PATTERN.search(prompt):
        flags.append(
            "DEITY_ON_CONSUMABLE_OR_SENSITIVE_PRODUCT: Sacred deity imagery paired with "
            "consumable packaging/disposable/restricted items requires mandatory human review."
        )

    if fest_lower == "eid" and _EID_TABOO_PATTERN.search(prompt):
        flags.append(
            "RELIGIOUS_SENSITIVITY_EID: Pairing alcohol or pork imagery with Eid is culturally insensitive."
        )

    if fest_lower == "pongal" and _PONGAL_KITE_MISMATCH.search(prompt):
        flags.append(
            "REGIONAL_ICONOGRAPHY_MISMATCH: Pongal (Tamil Nadu) typically uses clay pot, sugarcane, "
            "and kolam motifs rather than kite motifs (associated with Gujarat/Telangana Sankranti)."
        )

    if _STEREOTYPE_PATTERN.search(prompt):
        flags.append(
            "CULTURAL_STEREOTYPING_RISK: Prompt contains potentially stereotyping or caricaturing cues."
        )

    if extra_redlines and _DEITY_PATTERN.search(prompt):
        flags.append(
            f"SACRED_ICONOGRAPHY_REVIEW ({festival_name} / {region}): Sacred symbols referenced — confirm respectful placement."
        )

    return flags
