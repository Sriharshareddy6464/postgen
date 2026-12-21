"""S3/MinIO object storage service with strict multi-tenant key isolation.

Strict 1:1 local-to-AWS parity: uses `boto3` with `S3_ENDPOINT_URL` configured
for MinIO locally and unset on AWS so native Amazon S3 endpoints are used.
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Any

import boto3
from botocore.exceptions import ClientError
from PIL import Image, UnidentifiedImageError

from backend.app.config import Settings, get_settings
from backend.app.models.enums import AssetType

_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")

_ASSET_FOLDER_MAP: dict[AssetType, str] = {
    AssetType.LOGO: "logos",
    AssetType.PACKSHOT: "packshots",
    AssetType.LORA: "loras",
    AssetType.REFERENCE: "references",
}

ALLOWED_EXTENSIONS: dict[AssetType, set[str]] = {
    AssetType.LOGO: {".png"},
    AssetType.PACKSHOT: {".png"},
    AssetType.LORA: {".safetensors"},
    AssetType.REFERENCE: {".png", ".jpg", ".jpeg", ".webp"},
}

MAX_UPLOAD_BYTES: dict[AssetType, int] = {
    AssetType.LOGO: 10 * 1024 * 1024,          # 10 MB
    AssetType.PACKSHOT: 25 * 1024 * 1024,      # 25 MB
    AssetType.LORA: 512 * 1024 * 1024,         # 512 MB
    AssetType.REFERENCE: 20 * 1024 * 1024,     # 20 MB
}


class StorageSecurityError(ValueError):
    """Raised on path traversal or cross-tenant object key access."""


class AssetValidationError(ValueError):
    """Raised when uploaded brand assets fail type, size, or transparency checks."""


def sanitize_filename(filename: str) -> str:
    """Strip directory components and unsafe characters from an uploaded filename."""
    if not filename or "\x00" in filename or "\\" in filename:
        raise StorageSecurityError("Invalid filename.")
    name = PurePosixPath(filename).name
    if name in {"", ".", ".."} or ".." in name:
        raise StorageSecurityError("Path traversal detected in filename.")
    cleaned = _SAFE_SEGMENT_RE.sub("_", name).strip("._")
    if not cleaned:
        raise StorageSecurityError("Filename contains no valid characters.")
    return cleaned


def build_client_asset_key(client_id: uuid.UUID, asset_type: AssetType, filename: str) -> str:
    """Build a strictly tenant-prefixed S3 key for a client asset."""
    safe_name = sanitize_filename(filename)
    folder = _ASSET_FOLDER_MAP[asset_type]
    unique_prefix = uuid.uuid4().hex[:12]
    return f"clients/{client_id}/{folder}/{unique_prefix}_{safe_name}"


def build_campaign_output_key(
    client_id: uuid.UUID,
    campaign_id: uuid.UUID,
    filename: str,
) -> str:
    """Build a strictly tenant-prefixed S3 key for generated campaign outputs."""
    safe_name = sanitize_filename(filename)
    return f"campaigns/{client_id}/{campaign_id}/{safe_name}"


def assert_client_key_ownership(s3_key: str, client_id: uuid.UUID) -> None:
    """Verify an S3 key has no traversal and belongs strictly to `client_id`."""
    if not s3_key or "\x00" in s3_key or "\\" in s3_key or s3_key.startswith("/"):
        raise StorageSecurityError("Malformed S3 key.")
    parts = s3_key.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise StorageSecurityError("Path traversal detected in S3 key.")
    allowed_prefixes = (f"clients/{client_id}/", f"campaigns/{client_id}/")
    if not s3_key.startswith(allowed_prefixes):
        raise StorageSecurityError("Cross-tenant object key access denied.")


def validate_transparent_png(data: bytes) -> dict[str, Any]:
    """Validate that image bytes represent a valid PNG carrying an alpha channel."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img_format = (img.format or "").upper()
            if img_format != "PNG":
                raise AssetValidationError("Logos and packshots must be PNG files.")
            mode = img.mode
            has_alpha = mode in {"RGBA", "LA"} or (mode == "P" and "transparency" in img.info)
            if not has_alpha:
                raise AssetValidationError(
                    "Logos and packshots must be transparent PNGs (alpha channel required)."
                )
            width, height = img.size
            return {"width": width, "height": height, "mode": mode, "has_alpha": True}
    except UnidentifiedImageError as exc:
        raise AssetValidationError("Uploaded file is not a valid image.") from exc


def validate_asset_upload(
    asset_type: AssetType,
    filename: str,
    data: bytes,
) -> dict[str, Any]:
    """Validate upload extension, max size, and PNG transparency when required."""
    safe_name = sanitize_filename(filename)
    ext = PurePosixPath(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS[asset_type]:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS[asset_type]))
        raise AssetValidationError(f"Unsupported extension '{ext}' for {asset_type.value}. Allowed: {allowed}")
    if len(data) == 0:
        raise AssetValidationError("Uploaded file is empty.")
    max_bytes = MAX_UPLOAD_BYTES[asset_type]
    if len(data) > max_bytes:
        raise AssetValidationError(
            f"File exceeds maximum size of {max_bytes // (1024 * 1024)} MB for {asset_type.value}."
        )
    meta: dict[str, Any] = {"size_bytes": len(data), "original_filename": safe_name}
    if asset_type in {AssetType.LOGO, AssetType.PACKSHOT}:
        meta.update(validate_transparent_png(data))
    return meta


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class StorageService:
    """Thin `boto3` S3/MinIO wrapper maintaining 1:1 local-to-AWS parity."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = boto3.client("s3", **self.settings.boto3_s3_kwargs())
        self._public_client = (
            boto3.client("s3", **self.settings.boto3_s3_kwargs(use_public_endpoint=True))
            if self.settings.s3_public_endpoint_url
            else self._client
        )

    def bucket_for_asset_type(self, asset_type: AssetType) -> str:
        if asset_type == AssetType.LORA:
            return self.settings.s3_bucket_models
        return self.settings.s3_bucket_assets

    def upload_bytes(
        self,
        bucket: str,
        s3_key: str,
        data: bytes,
        *,
        content_type: str,
        client_id: uuid.UUID | None = None,
    ) -> str:
        if client_id is not None:
            assert_client_key_ownership(s3_key, client_id)
        sha256 = compute_sha256(data)
        self._client.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=data,
            ContentType=content_type,
            Metadata={"sha256": sha256},
        )
        return sha256

    def download_bytes(
        self,
        bucket: str,
        s3_key: str,
        *,
        client_id: uuid.UUID | None = None,
    ) -> bytes:
        if client_id is not None:
            assert_client_key_ownership(s3_key, client_id)
        response = self._client.get_object(Bucket=bucket, Key=s3_key)
        return response["Body"].read()

    def exists(
        self,
        bucket: str,
        s3_key: str,
        *,
        client_id: uuid.UUID | None = None,
    ) -> bool:
        if client_id is not None:
            assert_client_key_ownership(s3_key, client_id)
        try:
            self._client.head_object(Bucket=bucket, Key=s3_key)
            return True
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise

    def delete(
        self,
        bucket: str,
        s3_key: str,
        *,
        client_id: uuid.UUID | None = None,
    ) -> None:
        if client_id is not None:
            assert_client_key_ownership(s3_key, client_id)
        self._client.delete_object(Bucket=bucket, Key=s3_key)

    def presign_get(
        self,
        bucket: str,
        s3_key: str,
        *,
        expires_in: int = 900,
        client_id: uuid.UUID | None = None,
    ) -> str:
        if client_id is not None:
            assert_client_key_ownership(s3_key, client_id)
        return self._public_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": s3_key},
            ExpiresIn=expires_in,
        )

    def presign_put(
        self,
        bucket: str,
        s3_key: str,
        *,
        content_type: str,
        expires_in: int = 900,
        client_id: uuid.UUID | None = None,
    ) -> str:
        if client_id is not None:
            assert_client_key_ownership(s3_key, client_id)
        return self._public_client.generate_presigned_url(
            "put_object",
            Params={"Bucket": bucket, "Key": s3_key, "ContentType": content_type},
            ExpiresIn=expires_in,
        )

    def ping(self) -> bool:
        try:
            self._client.head_bucket(Bucket=self.settings.s3_bucket_assets)
            return True
        except Exception:
            return False


@lru_cache(maxsize=1)
def get_storage_service() -> StorageService:
    return StorageService()
