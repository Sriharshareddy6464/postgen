"""Festival Core Memory RAG with Indian cultural sensitivity checking."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agents.cultural_checks import evaluate_cultural_sensitivity
from backend.app.agents.embeddings import EmbeddingProvider
from backend.app.agents.schemas import FestivalContext
from backend.app.models.entities import FestivalKnowledge


def retrieve_festival_context(
    db: Session,
    *,
    festival_query: str | None,
    prompt: str,
    region: str = "Pan-India",
    embedding_provider: EmbeddingProvider | None = None,
) -> FestivalContext:
    """Retrieve festival motifs, palettes, tones, and redlines from `festival_knowledge`."""
    if not festival_query or not festival_query.strip():
        return FestivalContext(
            festival_name="General Campaign",
            region=region,
            summary_text="No specific festival detected; using neutral celebratory campaign cues.",
        )

    query_text = festival_query.strip()
    record: FestivalKnowledge | None = None

    # 1. Vector similarity lookup when embedding provider is configured.
    if embedding_provider is not None:
        query_vec = embedding_provider.embed_text(f"{query_text} festival India {region}")
        stmt = (
            select(FestivalKnowledge)
            .where(FestivalKnowledge.embedding.is_not(None))
            .order_by(FestivalKnowledge.embedding.cosine_distance(query_vec))
            .limit(1)
        )
        record = db.scalar(stmt)

    # 2. Deterministic case-insensitive match fallback (e.g., freshly seeded DB without vectors).
    if record is None:
        record = db.scalar(
            select(FestivalKnowledge)
            .where(FestivalKnowledge.festival_name.ilike(f"%{query_text}%"))
            .limit(1)
        )

    if record is None:
        flags = evaluate_cultural_sensitivity(prompt=prompt, festival_name=query_text, region=region)
        return FestivalContext(
            festival_name=query_text,
            region=region,
            summary_text=f"Festival '{query_text}' not yet indexed in Core Memory; review cultural motifs carefully.",
            cultural_redline_flags=flags,
            requires_cultural_human_review=bool(flags),
        )

    flags = evaluate_cultural_sensitivity(
        prompt=prompt,
        festival_name=record.festival_name,
        region=record.region,
        extra_redlines=list(record.cultural_redlines_json or []),
    )
    return FestivalContext(
        festival_name=record.festival_name,
        region=record.region,
        dates=dict(record.dates_json or {}),
        motifs=list(record.motifs_json or []),
        color_palette=list(record.color_palette_json or []),
        tone=record.tone,
        cultural_redlines=list(record.cultural_redlines_json or []),
        summary_text=record.summary_text,
        cultural_redline_flags=flags,
        requires_cultural_human_review=bool(flags),
    )
