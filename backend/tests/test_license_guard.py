"""Tests for commercial model license gating (AGENTS.md Section 3.C)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app.config import Settings
from backend.app.models.enums import ClientProfileType
from backend.app.services.license_guard import (
    LicenseComplianceError,
    enforce_commercial_license,
    evaluate_model_commercial_status,
)


def _mock_model(*, model_key: str, license_name: str, commercial_allowed: bool) -> SimpleNamespace:
    return SimpleNamespace(
        model_key=model_key,
        license_name=license_name,
        commercial_allowed=commercial_allowed,
    )


@pytest.mark.unit
@pytest.mark.compliance
def test_apache_default_allowed_for_contracted_client() -> None:
    model = _mock_model(model_key="qwen-image", license_name="Apache 2.0", commercial_allowed=True)
    settings = Settings(commercial_license_keys_json="{}")
    allowed, reason = evaluate_model_commercial_status(model, settings=settings)
    assert allowed is True
    assert "Apache 2.0" in reason
    enforce_commercial_license(model, ClientProfileType.CONTRACTED_CLIENT, settings=settings)


@pytest.mark.unit
@pytest.mark.compliance
def test_non_commercial_model_blocked_for_contracted_client() -> None:
    model = _mock_model(
        model_key="flux2-dev",
        license_name="FLUX Non-Commercial License",
        commercial_allowed=False,
    )
    settings = Settings(commercial_license_keys_json="{}")
    with pytest.raises(LicenseComplianceError, match="COMMERCIAL_ALLOWED=false"):
        enforce_commercial_license(model, ClientProfileType.CONTRACTED_CLIENT, settings=settings)


@pytest.mark.unit
@pytest.mark.compliance
def test_non_commercial_model_allowed_with_active_license() -> None:
    model = _mock_model(
        model_key="flux2-dev",
        license_name="FLUX Non-Commercial License",
        commercial_allowed=False,
    )
    future_date = (datetime.now(UTC) + timedelta(days=30)).date().isoformat()
    settings = Settings(
        commercial_license_keys_json=json.dumps(
            {"flux2-dev": {"license_id": "BFL-2026-999", "expires_at": future_date}}
        )
    )
    enforce_commercial_license(model, ClientProfileType.CONTRACTED_CLIENT, settings=settings)


@pytest.mark.unit
@pytest.mark.compliance
def test_non_commercial_model_blocked_with_expired_license() -> None:
    model = _mock_model(
        model_key="flux2-dev",
        license_name="FLUX Non-Commercial License",
        commercial_allowed=False,
    )
    past_date = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    settings = Settings(
        commercial_license_keys_json=json.dumps(
            {"flux2-dev": {"license_id": "BFL-2025-001", "expires_at": past_date}}
        )
    )
    with pytest.raises(LicenseComplianceError):
        enforce_commercial_license(model, ClientProfileType.CONTRACTED_CLIENT, settings=settings)


@pytest.mark.unit
@pytest.mark.compliance
def test_non_commercial_model_allowed_for_internal_spec() -> None:
    model = _mock_model(
        model_key="flux2-dev",
        license_name="FLUX Non-Commercial License",
        commercial_allowed=False,
    )
    settings = Settings(commercial_license_keys_json="{}")
    enforce_commercial_license(model, ClientProfileType.INTERNAL_SPEC, settings=settings)
