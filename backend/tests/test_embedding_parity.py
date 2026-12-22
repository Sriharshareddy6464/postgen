"""Tests asserting embedding dimension parity across config, provider, and DB migration."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from backend.app.agents.embeddings import (
    EmbeddingDimensionMismatchError,
    GeminiEmbeddingProvider,
    validate_embedding_dimension,
    validate_model_supports_dim,
)
from backend.app.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read_migration_embedding_dim() -> int:
    migration = (REPO_ROOT / "backend" / "alembic" / "versions" / "0001_initial_schema.py").read_text(
        encoding="utf-8"
    )
    match = re.search(r"^EMBEDDING_DIM\s*=\s*(\d+)", migration, re.MULTILINE)
    assert match is not None, "EMBEDDING_DIM constant missing from 0001_initial_schema.py"
    return int(match.group(1))


def _read_env_example_value(key: str) -> str:
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for line in env_example.splitlines():
        stripped = line.strip()
        if stripped.startswith(f"{key}="):
            raw_value = stripped.split("=", 1)[1]
            return raw_value.split("#", 1)[0].strip()
    raise AssertionError(f"{key} missing from .env.example")


@pytest.mark.unit
@pytest.mark.compliance
def test_default_embedding_dim_matches_initial_migration() -> None:
    schema_dim = _read_migration_embedding_dim()
    settings = Settings()

    assert settings.embedding_dim == schema_dim
    assert settings.embedding_provider == "gemini"
    spec = validate_model_supports_dim(
        settings.embedding_provider,
        settings.embedding_model,
        schema_dim,
    )
    assert spec is not None
    assert schema_dim in spec.supported_dims


@pytest.mark.unit
@pytest.mark.compliance
def test_env_example_embedding_matches_initial_migration() -> None:
    schema_dim = _read_migration_embedding_dim()
    env_provider = _read_env_example_value("EMBEDDING_PROVIDER")
    env_model = _read_env_example_value("EMBEDDING_MODEL")
    env_dim = int(_read_env_example_value("EMBEDDING_DIM"))

    assert env_dim == schema_dim
    validate_model_supports_dim(env_provider, env_model, env_dim)


@pytest.mark.unit
@pytest.mark.compliance
def test_text_embedding_004_rejected_for_1536_dim_schema() -> None:
    schema_dim = _read_migration_embedding_dim()
    assert schema_dim == 1536
    with pytest.raises(EmbeddingDimensionMismatchError, match="768"):
        validate_model_supports_dim("gemini", "text-embedding-004", schema_dim)


@pytest.mark.unit
def test_gemini_provider_requests_and_validates_1536_dim() -> None:
    schema_dim = _read_migration_embedding_dim()
    mock_http = MagicMock()
    mock_response = MagicMock()
    mock_response.json.return_value = {"embedding": {"values": [0.1] * schema_dim}}
    mock_http.post.return_value = mock_response

    provider = GeminiEmbeddingProvider(
        api_key="mock-offline-key",
        model="gemini-embedding-001",
        expected_dim=schema_dim,
        http_client=mock_http,
    )
    vec = provider.embed_text("Christmas festive motifs in India")
    assert len(vec) == schema_dim

    posted_json = mock_http.post.call_args.kwargs["json"]
    assert posted_json["outputDimensionality"] == schema_dim

    with pytest.raises(EmbeddingDimensionMismatchError):
        validate_embedding_dimension([0.1] * 768, schema_dim)
