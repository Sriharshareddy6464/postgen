"""Local Client Brand Vault RAG with mandatory `client_id` tenant isolation."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agents.embeddings import EmbeddingProvider
from backend.app.agents.schemas import AnchoredBrandAsset, BrandContext, BrandKnowledgeSnippet
from backend.app.models.entities import BrandKnowledgeChunk, Client, ClientAsset


class ClientNotFoundError(LookupError):
    """Raised when the requested tenant client does not exist or is inactive."""


def retrieve_brand_context(
    db: Session,
    *,
    client_id: uuid.UUID,
    query: str,
    embedding_provider: EmbeddingProvider | None = None,
    top_k: int = 5,
) -> BrandContext:
    """Fetch brand DNA, anchored assets, and RAG chunks strictly scoped to `client_id`.

    Security invariant: `client_id` is a mandatory keyword-only argument and is
    applied to every SQL query (`clients`, `client_assets`, `brand_knowledge_chunks`).
    """
    client = db.scalar(select(Client).where(Client.id == client_id, Client.is_active.is_(True)))
    if client is None:
        raise ClientNotFoundError(f"Active client '{client_id}' not found.")

    assets = db.scalars(
        select(ClientAsset)
        .where(ClientAsset.client_id == client_id)
        .order_by(ClientAsset.created_at.desc())
    ).all()

    chunks: list[BrandKnowledgeChunk] = []
    if embedding_provider is not None and query.strip():
        query_vec = embedding_provider.embed_text(query)
        chunks = list(
            db.scalars(
                select(BrandKnowledgeChunk)
                .where(
                    BrandKnowledgeChunk.client_id == client_id,
                    BrandKnowledgeChunk.embedding.is_not(None),
                )
                .order_by(BrandKnowledgeChunk.embedding.cosine_distance(query_vec))
                .limit(top_k)
            ).all()
        )

    if not chunks:
        chunks = list(
            db.scalars(
                select(BrandKnowledgeChunk)
                .where(BrandKnowledgeChunk.client_id == client_id)
                .order_by(BrandKnowledgeChunk.created_at.desc())
                .limit(top_k)
            ).all()
        )

    return BrandContext(
        client_id=client.id,
        client_name=client.name,
        profile_type=client.profile_type.value,  # type: ignore[arg-type]
        requires_spec_watermark=client.requires_spec_watermark,
        hex_palette=list(client.hex_palette or []),
        typography_rules={str(k): str(v) for k, v in (client.typography_rules or {}).items()},
        brand_guidelines=client.brand_guidelines or "",
        allowed_claims=list(client.allowed_claims or []),
        disclaimer_text=client.disclaimer_text,
        anchored_assets=[
            AnchoredBrandAsset(
                asset_id=str(asset.id),
                asset_type=asset.asset_type.value,  # type: ignore[arg-type]
                label=asset.label,
                s3_key=asset.s3_key,
            )
            for asset in assets
        ],
        knowledge_snippets=[
            BrandKnowledgeSnippet(
                chunk_id=str(chunk.id),
                source_type=chunk.source_type,
                content=chunk.content,
            )
            for chunk in chunks
        ],
    )
