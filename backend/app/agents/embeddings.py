"""Pluggable embedding provider with strict `Vector(EMBEDDING_DIM)` parity checks."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx

from backend.app.config import Settings, get_settings


class EmbeddingDimensionMismatchError(ValueError):
    """Raised when provider/model output dimension diverges from the DB Vector column."""


@dataclass(frozen=True)
class EmbeddingModelSpec:
    native_dim: int
    supported_dims: tuple[int, ...]
    supports_custom_dim: bool = False


# Authoritative embedding model dimension table matching provider APIs.
EMBEDDING_MODEL_SPECS: dict[tuple[str, str], EmbeddingModelSpec] = {
    ("gemini", "gemini-embedding-001"): EmbeddingModelSpec(
        native_dim=3072,
        supported_dims=(768, 1536, 3072),
        supports_custom_dim=True,
    ),
    ("gemini", "text-embedding-004"): EmbeddingModelSpec(
        native_dim=768,
        supported_dims=(768,),
        supports_custom_dim=False,
    ),
    ("openai", "text-embedding-3-small"): EmbeddingModelSpec(
        native_dim=1536,
        supported_dims=(512, 1024, 1536),
        supports_custom_dim=True,
    ),
    ("openai", "text-embedding-3-large"): EmbeddingModelSpec(
        native_dim=3072,
        supported_dims=(1024, 1536, 3072),
        supports_custom_dim=True,
    ),
    ("ollama", "nomic-embed-text"): EmbeddingModelSpec(
        native_dim=768,
        supported_dims=(768,),
        supports_custom_dim=False,
    ),
    ("ollama", "mxbai-embed-large"): EmbeddingModelSpec(
        native_dim=1024,
        supported_dims=(1024,),
        supports_custom_dim=False,
    ),
}


def validate_model_supports_dim(provider: str, model: str, target_dim: int) -> EmbeddingModelSpec | None:
    """Fail fast if a known embedding model cannot emit `target_dim` vectors."""
    key = (provider.strip().lower(), model.strip())
    spec = EMBEDDING_MODEL_SPECS.get(key)
    if spec is None:
        return None
    if target_dim not in spec.supported_dims:
        raise EmbeddingDimensionMismatchError(
            f"Embedding model '{provider}/{model}' supports dimensions {spec.supported_dims}, "
            f"which does not match configured EMBEDDING_DIM={target_dim}."
        )
    return spec


def validate_embedding_dimension(vector: list[float], expected_dim: int) -> list[float]:
    if len(vector) != expected_dim:
        raise EmbeddingDimensionMismatchError(
            f"Embedding vector length {len(vector)} does not match expected DB dimension {expected_dim}."
        )
    return vector


class EmbeddingProvider(ABC):
    def __init__(self, expected_dim: int) -> None:
        self.expected_dim = expected_dim

    @abstractmethod
    def embed_text(self, text: str) -> list[float]:
        """Return a float embedding validated against `self.expected_dim`."""


class GeminiEmbeddingProvider(EmbeddingProvider):
    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-embedding-001",
        expected_dim: int = 1536,
        http_client: httpx.Client | None = None,
    ) -> None:
        validate_model_supports_dim("gemini", model, expected_dim)
        super().__init__(expected_dim)
        self.api_key = api_key
        self.model = model
        self._http = http_client or httpx.Client(timeout=15.0)

    def build_request_body(self, text: str) -> dict[str, Any]:
        spec = EMBEDDING_MODEL_SPECS.get(("gemini", self.model))
        body: dict[str, Any] = {
            "model": f"models/{self.model}",
            "content": {"parts": [{"text": text}]},
        }
        if spec and spec.supports_custom_dim:
            body["outputDimensionality"] = self.expected_dim
        return body

    def embed_text(self, text: str) -> list[float]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:embedContent"
        response = self._http.post(
            url,
            headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
            json=self.build_request_body(text),
        )
        response.raise_for_status()
        values = response.json()["embedding"]["values"]
        return validate_embedding_dimension([float(v) for v in values], self.expected_dim)


class OpenAIEmbeddingProvider(EmbeddingProvider):
    def __init__(
        self,
        *,
        api_key: str,
        model: str = "text-embedding-3-small",
        expected_dim: int = 1536,
        http_client: httpx.Client | None = None,
    ) -> None:
        validate_model_supports_dim("openai", model, expected_dim)
        super().__init__(expected_dim)
        self.api_key = api_key
        self.model = model
        self._http = http_client or httpx.Client(timeout=15.0)

    def build_request_body(self, text: str) -> dict[str, Any]:
        spec = EMBEDDING_MODEL_SPECS.get(("openai", self.model))
        body: dict[str, Any] = {"model": self.model, "input": text}
        if spec and spec.supports_custom_dim:
            body["dimensions"] = self.expected_dim
        return body

    def embed_text(self, text: str) -> list[float]:
        response = self._http.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json=self.build_request_body(text),
        )
        response.raise_for_status()
        values = response.json()["data"][0]["embedding"]
        return validate_embedding_dimension([float(v) for v in values], self.expected_dim)


class OllamaEmbeddingProvider(EmbeddingProvider):
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        expected_dim: int = 1536,
        http_client: httpx.Client | None = None,
    ) -> None:
        validate_model_supports_dim("ollama", model, expected_dim)
        super().__init__(expected_dim)
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._http = http_client or httpx.Client(timeout=20.0)

    def embed_text(self, text: str) -> list[float]:
        response = self._http.post(
            f"{self.base_url}/api/embeddings",
            json={"model": self.model, "prompt": text},
        )
        response.raise_for_status()
        values = response.json()["embedding"]
        return validate_embedding_dimension([float(v) for v in values], self.expected_dim)


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    cfg = settings or get_settings()
    validate_model_supports_dim(cfg.embedding_provider, cfg.embedding_model, cfg.embedding_dim)
    if cfg.embedding_provider == "gemini":
        if not cfg.llm_api_key:
            raise ValueError("LLM_API_KEY must be set for Gemini embeddings.")
        return GeminiEmbeddingProvider(
            api_key=cfg.llm_api_key,
            model=cfg.embedding_model,
            expected_dim=cfg.embedding_dim,
        )
    if cfg.embedding_provider == "openai":
        if not cfg.llm_api_key:
            raise ValueError("LLM_API_KEY must be set for OpenAI embeddings.")
        return OpenAIEmbeddingProvider(
            api_key=cfg.llm_api_key,
            model=cfg.embedding_model,
            expected_dim=cfg.embedding_dim,
        )
    if not cfg.ollama_base_url:
        raise ValueError("OLLAMA_BASE_URL must be set for Ollama embeddings.")
    return OllamaEmbeddingProvider(
        base_url=cfg.ollama_base_url,
        model=cfg.embedding_model,
        expected_dim=cfg.embedding_dim,
    )
