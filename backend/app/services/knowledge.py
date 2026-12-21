"""Tenant-isolated brand knowledge chunking and retrieval helpers."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.entities import BrandKnowledgeChunk


def chunk_text(text: str, *, max_chars: int = 800, overlap: int = 100) -> list[str]:
    """Split brand guidelines or claims text into overlapping chunks for RAG."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if max_chars <= overlap:
        raise ValueError("max_chars must be greater than overlap.")
    chunks: list[str] = []
    start = 0
    length = len(cleaned)
    while start < length:
        end = min(start + max_chars, length)
        chunks.append(cleaned[start:end].strip())
        if end >= length:
            break
        start = end - overlap
    return [c for c in chunks if c]


def list_client_knowledge_chunks(
    db: Session,
    client_id: uuid.UUID,
    *,
    source_type: str | None = None,
    limit: int = 100,
) -> list[BrandKnowledgeChunk]:
    """Fetch brand knowledge chunks with a mandatory `client_id` filter."""
    stmt = (
        select(BrandKnowledgeChunk)
        .where(BrandKnowledgeChunk.client_id == client_id)
        .order_by(BrandKnowledgeChunk.created_at.desc())
        .limit(limit)
    )
    if source_type:
        stmt = stmt.where(BrandKnowledgeChunk.source_type == source_type)
    return list(db.scalars(stmt).all())
