"""Tests for Brand Vault schema rules, knowledge chunking, and JWT helpers."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from backend.app.config import Settings
from backend.app.models.enums import ClientProfileType, UserRole
from backend.app.schemas.api import ClientCreateRequest
from backend.app.services.auth import (
    AuthConfigError,
    create_access_token,
    decode_access_token,
)
from backend.app.services.knowledge import chunk_text


@pytest.mark.unit
@pytest.mark.compliance
def test_contracted_client_requires_authorization_doc_ref() -> None:
    with pytest.raises(ValidationError, match="authorization_doc_ref"):
        ClientCreateRequest(
            name="Real Brand",
            slug="real-brand",
            profile_type=ClientProfileType.CONTRACTED_CLIENT,
            authorization_doc_ref=None,
        )

    valid = ClientCreateRequest(
        name="Real Brand",
        slug="real-brand",
        profile_type=ClientProfileType.CONTRACTED_CLIENT,
        authorization_doc_ref="MSA-2026-001",
        hex_palette=["#ff0000", "#111"],
    )
    assert valid.hex_palette == ["#FF0000", "#111"]


@pytest.mark.unit
def test_internal_spec_allows_missing_authorization_doc_ref() -> None:
    spec = ClientCreateRequest(
        name="Demo Brand",
        slug="demo-brand",
        profile_type=ClientProfileType.INTERNAL_SPEC,
    )
    assert spec.profile_type == ClientProfileType.INTERNAL_SPEC


@pytest.mark.unit
def test_chunk_text_overlap() -> None:
    text = " ".join([f"word{i}" for i in range(50)])
    chunks = chunk_text(text, max_chars=120, overlap=20)
    assert len(chunks) >= 3
    assert all(len(c) <= 120 for c in chunks)


@pytest.mark.unit
def test_jwt_roundtrip_and_default_secret_rejection() -> None:
    user_id = uuid.uuid4()
    bad_settings = Settings(jwt_secret_key="CHANGE_ME_LOCAL_ONLY")
    with pytest.raises(AuthConfigError):
        create_access_token(
            user_id=user_id,
            email="a@b.com",
            role=UserRole.ADMIN,
            settings=bad_settings,
        )

    good_settings = Settings(jwt_secret_key="unit-test-super-secret-signing-key-2026")
    token, expires_in = create_access_token(
        user_id=user_id,
        email="admin@postgen.local",
        role=UserRole.ADMIN,
        settings=good_settings,
    )
    assert expires_in == 3600
    claims = decode_access_token(token, settings=good_settings)
    assert claims["sub"] == str(user_id)
    assert claims["role"] == "admin"
