"""Multi-tenant Client Brand Vault, Asset, and Brand Knowledge API."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user, require_roles
from backend.app.db.session import get_db
from backend.app.models.entities import BrandKnowledgeChunk, Client, ClientAsset, User
from backend.app.models.enums import AssetType, ClientProfileType, UserRole
from backend.app.schemas.api import (
    BrandKnowledgeChunkResponse,
    ClientAssetResponse,
    ClientCreateRequest,
    ClientResponse,
    ClientUpdateRequest,
    KnowledgeIngestRequest,
    KnowledgeIngestResponse,
)
from backend.app.services.audit import record_audit_log
from backend.app.services.knowledge import chunk_text, list_client_knowledge_chunks
from backend.app.services.storage import (
    AssetValidationError,
    StorageSecurityError,
    StorageService,
    build_client_asset_key,
    get_storage_service,
    validate_asset_upload,
)

router = APIRouter(prefix="/clients", tags=["clients"])


def _get_client_or_404(db: Session, client_id: uuid.UUID) -> Client:
    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found.")
    return client


@router.post("", response_model=ClientResponse, status_code=status.HTTP_201_CREATED)
def create_client(
    body: ClientCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.CREATIVE)),
) -> ClientResponse:
    if db.scalar(select(Client).where(Client.slug == body.slug)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Client slug '{body.slug}' already exists.",
        )
    # Enforce mandatory spec watermark for uncontracted third-party/demo profiles.
    requires_spec_watermark = body.profile_type == ClientProfileType.INTERNAL_SPEC
    client = Client(
        name=body.name.strip(),
        slug=body.slug,
        profile_type=body.profile_type,
        authorization_doc_ref=body.authorization_doc_ref.strip() if body.authorization_doc_ref else None,
        requires_spec_watermark=requires_spec_watermark,
        hex_palette=body.hex_palette,
        typography_rules=body.typography_rules,
        brand_guidelines=body.brand_guidelines,
        allowed_claims=body.allowed_claims,
        disclaimer_text=body.disclaimer_text,
    )
    db.add(client)
    db.flush()
    record_audit_log(
        db,
        actor_user_id=current_user.id,
        client_id=client.id,
        action="client.created",
        resource_type="client",
        resource_id=client.id,
        metadata={
            "profile_type": client.profile_type.value,
            "requires_spec_watermark": client.requires_spec_watermark,
        },
    )
    db.commit()
    db.refresh(client)
    return ClientResponse.model_validate(client)


@router.get("", response_model=list[ClientResponse])
def list_clients(
    profile_type: ClientProfileType | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[ClientResponse]:
    stmt = select(Client).order_by(Client.created_at.desc())
    if not include_inactive:
        stmt = stmt.where(Client.is_active.is_(True))
    if profile_type is not None:
        stmt = stmt.where(Client.profile_type == profile_type)
    clients = db.scalars(stmt).all()
    return [ClientResponse.model_validate(c) for c in clients]


@router.get("/{client_id}", response_model=ClientResponse)
def get_client(
    client_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ClientResponse:
    return ClientResponse.model_validate(_get_client_or_404(db, client_id))


@router.patch("/{client_id}", response_model=ClientResponse)
def update_client(
    client_id: uuid.UUID,
    body: ClientUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.CREATIVE)),
) -> ClientResponse:
    client = _get_client_or_404(db, client_id)
    updates = body.model_dump(exclude_unset=True)

    new_profile_type = updates.get("profile_type", client.profile_type)
    new_auth_ref = updates.get("authorization_doc_ref", client.authorization_doc_ref)
    if new_profile_type == ClientProfileType.CONTRACTED_CLIENT and not (new_auth_ref and str(new_auth_ref).strip()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="authorization_doc_ref is required for CONTRACTED_CLIENT profiles.",
        )

    for field, value in updates.items():
        setattr(client, field, value)

    # Watermark flag is strictly derived from profile type so it cannot be bypassed.
    client.requires_spec_watermark = client.profile_type == ClientProfileType.INTERNAL_SPEC

    record_audit_log(
        db,
        actor_user_id=current_user.id,
        client_id=client.id,
        action="client.updated",
        resource_type="client",
        resource_id=client.id,
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.commit()
    db.refresh(client)
    return ClientResponse.model_validate(client)


@router.post("/{client_id}/assets", response_model=ClientAssetResponse, status_code=status.HTTP_201_CREATED)
async def upload_client_asset(
    client_id: uuid.UUID,
    asset_type: AssetType = Form(...),
    label: str = Form(..., min_length=1, max_length=255),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.CREATIVE)),
    storage: StorageService = Depends(get_storage_service),
) -> ClientAssetResponse:
    _get_client_or_404(db, client_id)
    data = await file.read()
    filename = file.filename or "asset"
    try:
        metadata = validate_asset_upload(asset_type, filename, data)
        s3_key = build_client_asset_key(client_id, asset_type, filename)
    except (AssetValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    bucket = storage.bucket_for_asset_type(asset_type)
    content_type = file.content_type or "application/octet-stream"
    sha256 = storage.upload_bytes(
        bucket,
        s3_key,
        data,
        content_type=content_type,
        client_id=client_id,
    )

    asset = ClientAsset(
        client_id=client_id,
        asset_type=asset_type,
        label=label.strip(),
        s3_key=s3_key,
        mime_type=content_type,
        metadata_json=metadata,
        sha256=sha256,
    )
    db.add(asset)
    db.flush()
    record_audit_log(
        db,
        actor_user_id=current_user.id,
        client_id=client_id,
        action="client_asset.uploaded",
        resource_type="client_asset",
        resource_id=asset.id,
        metadata={"asset_type": asset_type.value, "s3_key": s3_key, "sha256": sha256},
    )
    db.commit()
    db.refresh(asset)

    resp = ClientAssetResponse.model_validate(asset)
    resp.presigned_url = storage.presign_get(bucket, s3_key, client_id=client_id)
    return resp


@router.get("/{client_id}/assets", response_model=list[ClientAssetResponse])
def list_client_assets(
    client_id: uuid.UUID,
    asset_type: AssetType | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
    storage: StorageService = Depends(get_storage_service),
) -> list[ClientAssetResponse]:
    _get_client_or_404(db, client_id)
    stmt = (
        select(ClientAsset)
        .where(ClientAsset.client_id == client_id)
        .order_by(ClientAsset.created_at.desc())
    )
    if asset_type is not None:
        stmt = stmt.where(ClientAsset.asset_type == asset_type)
    assets = db.scalars(stmt).all()
    results: list[ClientAssetResponse] = []
    for asset in assets:
        resp = ClientAssetResponse.model_validate(asset)
        bucket = storage.bucket_for_asset_type(asset.asset_type)
        resp.presigned_url = storage.presign_get(bucket, asset.s3_key, client_id=client_id)
        results.append(resp)
    return results


@router.delete("/{client_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_client_asset(
    client_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.CREATIVE)),
    storage: StorageService = Depends(get_storage_service),
) -> None:
    _get_client_or_404(db, client_id)
    asset = db.scalar(
        select(ClientAsset).where(ClientAsset.id == asset_id, ClientAsset.client_id == client_id)
    )
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client asset not found.")
    bucket = storage.bucket_for_asset_type(asset.asset_type)
    storage.delete(bucket, asset.s3_key, client_id=client_id)
    record_audit_log(
        db,
        actor_user_id=current_user.id,
        client_id=client_id,
        action="client_asset.deleted",
        resource_type="client_asset",
        resource_id=asset.id,
        metadata={"s3_key": asset.s3_key},
    )
    db.delete(asset)
    db.commit()


@router.post(
    "/{client_id}/knowledge/ingest",
    response_model=KnowledgeIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
def ingest_client_knowledge(
    client_id: uuid.UUID,
    body: KnowledgeIngestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.CREATIVE)),
) -> KnowledgeIngestResponse:
    _get_client_or_404(db, client_id)
    if body.max_chunk_chars <= body.overlap_chars:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="max_chunk_chars must be greater than overlap_chars.",
        )
    parts = chunk_text(body.content, max_chars=body.max_chunk_chars, overlap=body.overlap_chars)
    created: list[BrandKnowledgeChunk] = []
    for idx, content in enumerate(parts):
        chunk = BrandKnowledgeChunk(
            client_id=client_id,
            source_type=body.source_type.strip(),
            content=content,
            metadata_json={**body.metadata_json, "chunk_index": idx, "chunk_total": len(parts)},
            embedding=None,  # Embedding generation wired in Milestone 3 RAG pipeline.
        )
        db.add(chunk)
        created.append(chunk)
    db.flush()
    record_audit_log(
        db,
        actor_user_id=current_user.id,
        client_id=client_id,
        action="client_knowledge.ingested",
        resource_type="brand_knowledge_chunk",
        resource_id=client_id,
        metadata={"source_type": body.source_type, "chunks_created": len(created)},
    )
    db.commit()
    for chunk in created:
        db.refresh(chunk)
    return KnowledgeIngestResponse(
        client_id=client_id,
        chunks_created=len(created),
        chunks=[BrandKnowledgeChunkResponse.model_validate(c) for c in created],
    )


@router.get("/{client_id}/knowledge", response_model=list[BrandKnowledgeChunkResponse])
def list_knowledge(
    client_id: uuid.UUID,
    source_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[BrandKnowledgeChunkResponse]:
    _get_client_or_404(db, client_id)
    chunks = list_client_knowledge_chunks(db, client_id, source_type=source_type, limit=limit)
    return [BrandKnowledgeChunkResponse.model_validate(c) for c in chunks]
