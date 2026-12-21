"""Abstracted job queue service: Redis locally, Amazon SQS + DLQ on AWS."""

from __future__ import annotations

import json
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import boto3
import redis

from backend.app.config import Settings, get_settings


@dataclass(frozen=True)
class QueueMessage:
    receipt_handle: str
    payload: dict[str, Any]
    raw_body: str


class QueueClient(ABC):
    """Unified queue contract keeping FastAPI completely decoupled from GPU inference."""

    @abstractmethod
    def enqueue(self, payload: dict[str, Any], *, deduplication_id: str | None = None) -> str:
        """Push a JSON job payload onto the queue and return a queue message ID."""

    @abstractmethod
    def consume(self, *, wait_seconds: int = 5) -> QueueMessage | None:
        """Blocking/long-poll fetch of a single message, or None if queue is empty."""

    @abstractmethod
    def ack(self, message: QueueMessage) -> None:
        """Acknowledge successful processing."""

    @abstractmethod
    def nack_or_dlq(self, message: QueueMessage, *, to_dlq: bool = False, reason: str = "") -> None:
        """Requeue message for retry or route it permanently to the Dead-Letter Queue."""

    @abstractmethod
    def ping(self) -> bool:
        """Return True if the queue backend is reachable."""


class RedisQueueClient(QueueClient):
    """Redis list-backed queue with processing list and DLQ for local development."""

    def __init__(
        self,
        redis_url: str,
        *,
        queue_name: str = "postgen:jobs",
        processing_name: str = "postgen:jobs:processing",
        dlq_name: str = "postgen:jobs:dlq",
    ) -> None:
        self._client = redis.Redis.from_url(redis_url, decode_responses=True)
        self.queue_name = queue_name
        self.processing_name = processing_name
        self.dlq_name = dlq_name

    def enqueue(self, payload: dict[str, Any], *, deduplication_id: str | None = None) -> str:
        message_id = deduplication_id or str(uuid.uuid4())
        envelope = {**payload, "_message_id": message_id}
        self._client.lpush(self.queue_name, json.dumps(envelope))
        return message_id

    def consume(self, *, wait_seconds: int = 5) -> QueueMessage | None:
        raw = self._client.brpoplpush(self.queue_name, self.processing_name, timeout=wait_seconds)
        if raw is None:
            return None
        parsed = json.loads(raw)
        return QueueMessage(
            receipt_handle=str(parsed.get("_message_id", "")),
            payload=parsed,
            raw_body=raw,
        )

    def ack(self, message: QueueMessage) -> None:
        self._client.lrem(self.processing_name, 1, message.raw_body)

    def nack_or_dlq(self, message: QueueMessage, *, to_dlq: bool = False, reason: str = "") -> None:
        self._client.lrem(self.processing_name, 1, message.raw_body)
        if to_dlq:
            dlq_body = json.dumps({**message.payload, "_dlq_reason": reason})
            self._client.lpush(self.dlq_name, dlq_body)
        else:
            self._client.lpush(self.queue_name, message.raw_body)

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False


class SQSQueueClient(QueueClient):
    """Amazon SQS + DLQ adapter used in AWS production with zero app-code rewrites."""

    def __init__(self, settings: Settings) -> None:
        if not settings.sqs_queue_url:
            raise ValueError("SQS_QUEUE_URL must be set when QUEUE_BACKEND=sqs.")
        self.queue_url = settings.sqs_queue_url
        self.dlq_url = settings.sqs_dlq_url
        self._client = boto3.client("sqs", region_name=settings.aws_region)

    def enqueue(self, payload: dict[str, Any], *, deduplication_id: str | None = None) -> str:
        kwargs: dict[str, Any] = {
            "QueueUrl": self.queue_url,
            "MessageBody": json.dumps(payload),
        }
        if self.queue_url.endswith(".fifo"):
            kwargs["MessageGroupId"] = str(payload.get("client_id", "default"))
            kwargs["MessageDeduplicationId"] = deduplication_id or str(uuid.uuid4())
        response = self._client.send_message(**kwargs)
        return str(response["MessageId"])

    def consume(self, *, wait_seconds: int = 5) -> QueueMessage | None:
        response = self._client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=min(max(wait_seconds, 0), 20),
        )
        messages = response.get("Messages", [])
        if not messages:
            return None
        msg = messages[0]
        body = msg["Body"]
        return QueueMessage(
            receipt_handle=msg["ReceiptHandle"],
            payload=json.loads(body),
            raw_body=body,
        )

    def ack(self, message: QueueMessage) -> None:
        self._client.delete_message(QueueUrl=self.queue_url, ReceiptHandle=message.receipt_handle)

    def nack_or_dlq(self, message: QueueMessage, *, to_dlq: bool = False, reason: str = "") -> None:
        if to_dlq and self.dlq_url:
            dlq_body = json.dumps({**message.payload, "_dlq_reason": reason})
            self._client.send_message(QueueUrl=self.dlq_url, MessageBody=dlq_body)
            self.ack(message)
            return
        # Make immediately visible for retry.
        self._client.change_message_visibility(
            QueueUrl=self.queue_url,
            ReceiptHandle=message.receipt_handle,
            VisibilityTimeout=0,
        )

    def ping(self) -> bool:
        try:
            self._client.get_queue_attributes(
                QueueUrl=self.queue_url,
                AttributeNames=["ApproximateNumberOfMessages"],
            )
            return True
        except Exception:
            return False


@lru_cache(maxsize=1)
def get_queue_client() -> QueueClient:
    settings = get_settings()
    if settings.queue_backend == "sqs":
        return SQSQueueClient(settings)
    if not settings.redis_url:
        raise ValueError("REDIS_URL must be set when QUEUE_BACKEND=redis.")
    return RedisQueueClient(settings.redis_url)
