"""Alembic migration environment powered exclusively by `DATABASE_URL`."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import backend.app.models.entities  # noqa: F401
from backend.app.config import get_settings
from backend.app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


LANGGRAPH_TABLE_PREFIX = "checkpoint"


def include_object(object_, name, type_, reflected, compare_to):  # type: ignore[no-untyped-def]
    """Ignore LangGraph PostgresSaver `checkpoint*` tables during autogenerate."""
    if type_ == "table" and name and name.startswith(LANGGRAPH_TABLE_PREFIX):
        return False
    table = getattr(object_, "table", None)
    if table is not None and getattr(table, "name", "").startswith(LANGGRAPH_TABLE_PREFIX):
        return False
    return True


def _get_database_url() -> str:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL must be set before running Alembic migrations.")
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=_get_database_url(),
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = _get_database_url()

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
