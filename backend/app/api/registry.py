"""Model Registry (with license gating) and Style Preset API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user
from backend.app.db.session import get_db
from backend.app.models.entities import ModelRegistry, StylePreset, User
from backend.app.schemas.api import (
    ModelRegistryResponse,
    ModelValidationRequest,
    ModelValidationResponse,
    StylePresetResponse,
)
from backend.app.services.license_guard import (
    LicenseComplianceError,
    enforce_commercial_license,
    evaluate_model_commercial_status,
)

router = APIRouter(tags=["registry"])


@router.get("/models", response_model=list[ModelRegistryResponse])
def list_models(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[ModelRegistryResponse]:
    models = db.scalars(
        select(ModelRegistry).order_by(ModelRegistry.is_default.desc(), ModelRegistry.model_key.asc())
    ).all()
    results: list[ModelRegistryResponse] = []
    for model in models:
        effective_allowed, reason = evaluate_model_commercial_status(model)
        results.append(
            ModelRegistryResponse(
                id=model.id,
                model_key=model.model_key,
                display_name=model.display_name,
                model_filename=model.model_filename,
                license_name=model.license_name,
                commercial_allowed=model.commercial_allowed,
                requires_license_key=model.requires_license_key,
                effective_commercial_allowed=effective_allowed,
                eligibility_reason=reason,
                min_vram_gb=model.min_vram_gb,
                task_type=model.task_type,
                is_default=model.is_default,
                env_override_key=model.env_override_key,
            )
        )
    return results


@router.post("/models/{model_key}/validate", response_model=ModelValidationResponse)
def validate_model_for_client(
    model_key: str,
    body: ModelValidationRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ModelValidationResponse:
    model = db.scalar(select(ModelRegistry).where(ModelRegistry.model_key == model_key))
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Model '{model_key}' not found.")
    try:
        enforce_commercial_license(model, body.client_profile_type)
        _, reason = evaluate_model_commercial_status(model)
        return ModelValidationResponse(
            model_key=model.model_key,
            client_profile_type=body.client_profile_type,
            allowed=True,
            reason=reason,
        )
    except LicenseComplianceError as exc:
        return ModelValidationResponse(
            model_key=model.model_key,
            client_profile_type=body.client_profile_type,
            allowed=False,
            reason=str(exc),
        )


@router.get("/styles", response_model=list[StylePresetResponse])
def list_styles(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[StylePresetResponse]:
    styles = db.scalars(
        select(StylePreset).where(StylePreset.is_active.is_(True)).order_by(StylePreset.label.asc())
    ).all()
    return [StylePresetResponse.model_validate(s) for s in styles]
