"""LangGraph PostgreSQL checkpoint setup helper (Milestone 1 / Milestone 5)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver

from backend.app.config import get_settings


@contextmanager
def get_checkpointer() -> Iterator[PostgresSaver]:
    """Open a LangGraph `PostgresSaver` backed by `DATABASE_URL`."""
    settings = get_settings()
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    with PostgresSaver.from_conn_string(settings.langgraph_database_url) as checkpointer:
        yield checkpointer


def setup_checkpoint_tables() -> None:
    """Create or migrate LangGraph checkpoint tables in PostgreSQL."""
    with get_checkpointer() as checkpointer:
        checkpointer.setup()
