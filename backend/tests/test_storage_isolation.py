"""Tests for strict multi-tenant S3 key isolation and brand asset validation."""

from __future__ import annotations

import io
import uuid

import pytest
from PIL import Image

from backend.app.models.enums import AssetType
from backend.app.services.storage import (
    AssetValidationError,
    StorageSecurityError,
    assert_client_key_ownership,
    build_campaign_output_key,
    build_client_asset_key,
    sanitize_filename,
    validate_asset_upload,
)


def _make_png_bytes(mode: str = "RGBA", size: tuple[int, int] = (16, 16)) -> bytes:
    buf = io.BytesIO()
    img = Image.new(mode, size)
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.unit
@pytest.mark.compliance
def test_client_asset_key_isolation() -> None:
    client_a = uuid.uuid4()
    client_b = uuid.uuid4()
    key_a = build_client_asset_key(client_a, AssetType.LOGO, "Brand Logo.png")

    assert key_a.startswith(f"clients/{client_a}/logos/")
    assert_client_key_ownership(key_a, client_a)

    with pytest.raises(StorageSecurityError):
        assert_client_key_ownership(key_a, client_b)


@pytest.mark.unit
@pytest.mark.compliance
def test_campaign_output_key_isolation() -> None:
    client_a = uuid.uuid4()
    client_b = uuid.uuid4()
    campaign_id = uuid.uuid4()
    key = build_campaign_output_key(client_a, campaign_id, "1x1_carousel.png")

    assert key == f"campaigns/{client_a}/{campaign_id}/1x1_carousel.png"
    assert_client_key_ownership(key, client_a)

    with pytest.raises(StorageSecurityError):
        assert_client_key_ownership(key, client_b)


@pytest.mark.unit
@pytest.mark.compliance
@pytest.mark.parametrize(
    "bad_key",
    [
        "/clients/abc/logos/x.png",
        "clients/abc/../def/logos/x.png",
        "clients\\abc\\logos\\x.png",
        "clients/abc/logos/x.png\x00.txt",
        "",
    ],
)
def test_assert_client_key_blocks_traversal(bad_key: str) -> None:
    with pytest.raises(StorageSecurityError):
        assert_client_key_ownership(bad_key, uuid.uuid4())


@pytest.mark.unit
def test_sanitize_filename_strips_directories() -> None:
    assert sanitize_filename("../../secret/logo.png") == "logo.png"
    assert sanitize_filename("my packshot (v1).png") == "my_packshot_v1_.png"


@pytest.mark.unit
def test_logo_requires_transparent_png() -> None:
    rgba = _make_png_bytes(mode="RGBA")
    meta = validate_asset_upload(AssetType.LOGO, "logo.png", rgba)
    assert meta["has_alpha"] is True
    assert meta["width"] == 16

    rgb = _make_png_bytes(mode="RGB")
    with pytest.raises(AssetValidationError, match="alpha channel"):
        validate_asset_upload(AssetType.LOGO, "logo.png", rgb)


@pytest.mark.unit
def test_lora_requires_safetensors_extension() -> None:
    meta = validate_asset_upload(AssetType.LORA, "brand_style.safetensors", b"weights")
    assert meta["size_bytes"] == 7

    with pytest.raises(AssetValidationError, match="Unsupported extension"):
        validate_asset_upload(AssetType.LORA, "brand_style.ckpt", b"weights")
