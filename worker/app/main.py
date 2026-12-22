"""Async worker daemon: Queue (Redis/SQS) -> ComfyUI Adapter -> Post-Processor -> S3 -> Events.

Defaults to `WORKER_CONCURRENCY=1` to prevent GPU OOMs on consumer GPUs (6-8 GB VRAM).
"""

from __future__ import annotations

import hashlib
import json
import logging
import signal
import sys
from datetime import UTC, datetime
from typing import Any

import boto3
import httpx
import redis

from worker.app.comfyui_adapter import get_comfyui_adapter
from worker.app.config import WorkerSettings, get_worker_settings
from worker.app.processor import WorkerProcessor
from worker.app.workflow_loader import WorkflowLoader

logger = logging.getLogger("postgen.worker")


class S3StorageAdapter:
    def __init__(self, settings: WorkerSettings) -> None:
        self._client = boto3.client("s3", **settings.boto3_s3_kwargs())

    def download_bytes(self, bucket: str, s3_key: str) -> bytes:
        return self._client.get_object(Bucket=bucket, Key=s3_key)["Body"].read()

    def upload_bytes(self, bucket: str, s3_key: str, data: bytes, *, content_type: str) -> str:
        sha256 = hashlib.sha256(data).hexdigest()
        self._client.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=data,
            ContentType=content_type,
            Metadata={"sha256": sha256},
        )
        return sha256


class RedisEventAdapter:
    def __init__(self, redis_url: str | None) -> None:
        self._client = redis.Redis.from_url(redis_url, decode_responses=True) if redis_url else None

    def publish(self, campaign_id: str, event_type: str, data: dict[str, Any]) -> None:
        if self._client is None:
            return
        envelope = {
            "event": event_type,
            "campaign_id": campaign_id,
            "timestamp": datetime.now(UTC).isoformat(),
            "data": data,
        }
        self._client.publish(f"postgen:campaign:{campaign_id}:events", json.dumps(envelope))


class WorkerQueueAdapter:
    """Self-contained Redis / SQS queue consumer matching backend `queue.py` protocol."""

    def __init__(self, settings: WorkerSettings) -> None:
        self.backend = settings.queue_backend
        if self.backend == "sqs":
            if not settings.sqs_queue_url:
                raise ValueError("SQS_QUEUE_URL must be set when QUEUE_BACKEND=sqs.")
            self.queue_url = settings.sqs_queue_url
            self.dlq_url = settings.sqs_dlq_url
            self._sqs = boto3.client("sqs", region_name=settings.aws_region)
        else:
            if not settings.redis_url:
                raise ValueError("REDIS_URL must be set when QUEUE_BACKEND=redis.")
            self._redis = redis.Redis.from_url(settings.redis_url, decode_responses=True)
            self.queue_name = "postgen:jobs"
            self.processing_name = "postgen:jobs:processing"
            self.dlq_name = "postgen:jobs:dlq"

    def consume(self, wait_seconds: int = 5) -> tuple[str, dict[str, Any], str] | None:
        if self.backend == "sqs":
            resp = self._sqs.receive_message(
                QueueUrl=self.queue_url,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=wait_seconds,
            )
            msgs = resp.get("Messages", [])
            if not msgs:
                return None
            m = msgs[0]
            return m["ReceiptHandle"], json.loads(m["Body"]), m["Body"]
        raw = self._redis.brpoplpush(self.queue_name, self.processing_name, timeout=wait_seconds)
        if raw is None:
            return None
        parsed = json.loads(raw)
        return str(parsed.get("_message_id", "")), parsed, raw

    def ack(self, receipt_handle: str, raw_body: str) -> None:
        if self.backend == "sqs":
            self._sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=receipt_handle)
        else:
            self._redis.lrem(self.processing_name, 1, raw_body)

    def nack_or_dlq(self, receipt_handle: str, raw_body: str, payload: dict[str, Any], *, to_dlq: bool, reason: str) -> None:
        if self.backend == "sqs":
            if to_dlq and self.dlq_url:
                self._sqs.send_message(
                    QueueUrl=self.dlq_url,
                    MessageBody=json.dumps({**payload, "_dlq_reason": reason}),
                )
                self._sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=receipt_handle)
            else:
                self._sqs.change_message_visibility(
                    QueueUrl=self.queue_url,
                    ReceiptHandle=receipt_handle,
                    VisibilityTimeout=0,
                )
        else:
            self._redis.lrem(self.processing_name, 1, raw_body)
            if to_dlq:
                self._redis.lpush(self.dlq_name, json.dumps({**payload, "_dlq_reason": reason}))
            else:
                self._redis.lpush(self.queue_name, json.dumps(payload))


def _notify_backend_reconcile(
    settings: WorkerSettings,
    *,
    job_id: str,
    endpoint_suffix: str,
    body: dict[str, Any],
) -> None:
    if not settings.backend_callback_url or not settings.internal_callback_secret:
        return
    url = f"{settings.backend_callback_url.rstrip('/')}/api/v1/internal/jobs/{job_id}/{endpoint_suffix}"
    try:
        resp = httpx.post(
            url,
            headers={"X-Internal-Secret": settings.internal_callback_secret},
            json=body,
            timeout=10.0,
        )
        resp.raise_for_status()
    except Exception as exc:
        logger.warning("Backend reconciliation callback failed for job %s: %s", job_id, exc)


def run_worker() -> None:
    settings = get_worker_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    logger.info(
        "Starting worker (mode=%s, queue=%s, concurrency=%d, vram=%s)",
        settings.comfyui_mode,
        settings.queue_backend,
        settings.worker_concurrency,
        settings.vram_mode,
    )

    queue = WorkerQueueAdapter(settings)
    processor = WorkerProcessor(
        workflow_loader=WorkflowLoader(settings.workflows_dir),
        adapter=get_comfyui_adapter(settings),
        storage=S3StorageAdapter(settings),
        events=RedisEventAdapter(settings.redis_url if settings.queue_backend == "redis" else None),
        bucket_assets=settings.s3_bucket_assets,
        bucket_exports=settings.s3_bucket_exports,
        default_model_name=settings.base_model_name,
        max_batch_size=settings.max_batch_size,
    )

    running = True

    def _stop(signum: int, _frame: Any) -> None:
        nonlocal running
        logger.info("Received signal %s; shutting down gracefully...", signum)
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    while running:
        item = queue.consume(wait_seconds=5)
        if item is None:
            continue
        receipt_handle, payload, raw_body = item
        attempts = int(payload.get("_attempts", 0)) + 1
        try:
            results = processor.process_job(payload)
            if payload.get("job_id"):
                _notify_backend_reconcile(
                    settings,
                    job_id=str(payload["job_id"]),
                    endpoint_suffix="complete",
                    body={
                        "job_type": str(payload["job_type"]),
                        "campaign_id": str(payload["campaign_id"]),
                        "client_id": str(payload["client_id"]),
                        "style_key": str(payload.get("style_key", "minimalist_vector")),
                        "model_key": str(payload.get("model_key", "qwen-image")),
                        "prompt_used": str(payload.get("prompt", "")),
                        "outputs": [
                            {
                                "aspect_ratio": r.aspect_ratio,
                                "s3_key": r.s3_key,
                                "seed": r.seed,
                                "sha256": r.sha256,
                                "disclosure_label": r.provenance.get("postgen_asci_disclosure") or None,
                                "spec_watermark_applied": r.spec_watermark_applied,
                                "provenance_embedded": True,
                            }
                            for r in results
                        ],
                    },
                )
            queue.ack(receipt_handle, raw_body)
        except Exception as exc:
            logger.exception("Worker job failed (attempt %d/%d): %s", attempts, settings.job_max_attempts, exc)
            to_dlq = attempts >= settings.job_max_attempts
            payload["_attempts"] = attempts
            queue.nack_or_dlq(receipt_handle, raw_body, payload, to_dlq=to_dlq, reason=str(exc))
            if payload.get("job_id") and payload.get("campaign_id") and payload.get("client_id"):
                _notify_backend_reconcile(
                    settings,
                    job_id=str(payload["job_id"]),
                    endpoint_suffix="fail",
                    body={
                        "job_type": str(payload.get("job_type", "GENERATE_CONCEPT_PREVIEWS")),
                        "campaign_id": str(payload["campaign_id"]),
                        "client_id": str(payload["client_id"]),
                        "error_message": str(exc)[:4000],
                        "attempts": attempts,
                        "is_dlq": to_dlq,
                    },
                )
            if to_dlq and payload.get("campaign_id"):
                processor.events.publish(
                    str(payload["campaign_id"]),
                    "job.dlq",
                    {"job_id": payload.get("job_id"), "reason": str(exc)},
                )

    logger.info("Worker stopped cleanly.")


if __name__ == "__main__":
    run_worker()
    sys.exit(0)
