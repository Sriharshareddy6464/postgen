"""Real-time campaign event publisher (Redis Pub/Sub locally for SSE/WebSockets)."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import redis

from backend.app.config import get_settings

logger = logging.getLogger(__name__)


def campaign_channel(campaign_id: uuid.UUID | str) -> str:
    return f"postgen:campaign:{campaign_id}:events"


class EventBus:
    def __init__(self, redis_url: str | None = None) -> None:
        self._redis_url = redis_url
        self._client = redis.Redis.from_url(redis_url, decode_responses=True) if redis_url else None

    def publish(self, campaign_id: uuid.UUID | str, event_type: str, data: dict[str, Any]) -> None:
        if self._client is None:
            return
        envelope = {
            "event": event_type,
            "campaign_id": str(campaign_id),
            "timestamp": datetime.now(UTC).isoformat(),
            "data": data,
        }
        try:
            self._client.publish(campaign_channel(campaign_id), json.dumps(envelope))
        except Exception as exc:
            logger.warning("Failed to publish campaign event %s: %s", event_type, exc)

    def ping(self) -> bool:
        if self._client is None:
            return False
        try:
            return bool(self._client.ping())
        except Exception:
            return False


@lru_cache(maxsize=1)
def get_event_bus() -> EventBus:
    settings = get_settings()
    return EventBus(settings.redis_url if settings.queue_backend == "redis" else None)
