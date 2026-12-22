"""S3/MinIO model weight & LoRA sync script for headless ComfyUI.

Uses `boto3` with `S3_ENDPOINT_URL` (pointing to MinIO locally, unset for
Amazon S3 / NVMe sync in AWS GPU worker Auto Scaling Groups).
"""

from __future__ import annotations

import os
from pathlib import Path

import boto3


def build_s3_client() -> boto3.client:
    kwargs: dict[str, str] = {"region_name": os.getenv("AWS_REGION", "ap-south-1")}
    endpoint = os.getenv("S3_ENDPOINT_URL", "").strip()
    if endpoint:
        kwargs["endpoint_url"] = endpoint
    access_key = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
    secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
    if access_key and secret_key:
        kwargs["aws_access_key_id"] = access_key
        kwargs["aws_secret_access_key"] = secret_key
    return boto3.client("s3", **kwargs)


def sync_prefix(*, bucket: str, prefix: str, target_dir: Path) -> int:
    """Download objects under `prefix` into `target_dir` if missing or size-mismatched."""
    s3 = build_s3_client()
    target_dir.mkdir(parents=True, exist_ok=True)
    paginator = s3.get_paginator("list_objects_v2")
    downloaded = 0

    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith("/"):
                continue
            rel = key[len(prefix):].lstrip("/")
            dest = target_dir / rel
            if dest.exists() and dest.stat().st_size == obj["Size"]:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, key, str(dest))
            downloaded += 1
    return downloaded


def main() -> None:
    bucket = os.getenv("S3_BUCKET_MODELS", "client-loras")
    models_root = Path(os.getenv("COMFYUI_MODELS_DIR", "/opt/comfyui/models"))
    checkpoints = sync_prefix(
        bucket=bucket,
        prefix=os.getenv("S3_CHECKPOINTS_PREFIX", "checkpoints/"),
        target_dir=models_root / "checkpoints",
    )
    loras = sync_prefix(
        bucket=bucket,
        prefix=os.getenv("S3_LORAS_PREFIX", "loras/"),
        target_dir=models_root / "loras",
    )
    print(f"Weight sync complete: {checkpoints} checkpoints, {loras} LoRAs downloaded.")


if __name__ == "__main__":
    main()
