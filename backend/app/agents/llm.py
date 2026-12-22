"""Pluggable LLM JSON generation client (`LLM_PROVIDER`: gemini | openai | anthropic | ollama)."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any

import httpx

from backend.app.config import Settings, get_settings


class LLMClient(ABC):
    """Minimal provider-agnostic interface for structured JSON generation."""

    @abstractmethod
    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Return a parsed JSON object produced by the configured LLM."""


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        text = "\n".join(lines).strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("LLM response must be a JSON object.")
    return data


class GeminiLLMClient(LLMClient):
    def __init__(self, *, api_key: str, model: str = "gemini-2.5-flash", http_client: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.model = model
        self._http = http_client or httpx.Client(timeout=30.0)

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        response = self._http.post(
            url,
            headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
            json={
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
            },
        )
        response.raise_for_status()
        text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        return _parse_json_object(text)


class OpenAILLMClient(LLMClient):
    def __init__(self, *, api_key: str, model: str = "gpt-4o-mini", http_client: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.model = model
        self._http = http_client or httpx.Client(timeout=30.0)

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        response = self._http.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={
                "model": self.model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        response.raise_for_status()
        text = response.json()["choices"][0]["message"]["content"]
        return _parse_json_object(text)


class AnthropicLLMClient(LLMClient):
    def __init__(self, *, api_key: str, model: str = "claude-3-5-haiku-latest", http_client: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.model = model
        self._http = http_client or httpx.Client(timeout=30.0)

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        response = self._http.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "max_tokens": 1500,
                "temperature": 0.2,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            },
        )
        response.raise_for_status()
        text = response.json()["content"][0]["text"]
        return _parse_json_object(text)


class OllamaLLMClient(LLMClient):
    def __init__(self, *, base_url: str, model: str, http_client: httpx.Client | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._http = http_client or httpx.Client(timeout=60.0)

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        response = self._http.post(
            f"{self.base_url}/api/chat",
            json={
                "model": self.model,
                "format": "json",
                "stream": False,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        response.raise_for_status()
        text = response.json()["message"]["content"]
        return _parse_json_object(text)


def get_llm_client(settings: Settings | None = None) -> LLMClient:
    cfg = settings or get_settings()
    if cfg.llm_provider == "gemini":
        if not cfg.llm_api_key:
            raise ValueError("LLM_API_KEY must be set for LLM_PROVIDER=gemini.")
        return GeminiLLMClient(api_key=cfg.llm_api_key, model=cfg.llm_model)
    if cfg.llm_provider == "openai":
        if not cfg.llm_api_key:
            raise ValueError("LLM_API_KEY must be set for LLM_PROVIDER=openai.")
        return OpenAILLMClient(api_key=cfg.llm_api_key, model=cfg.llm_model)
    if cfg.llm_provider == "anthropic":
        if not cfg.llm_api_key:
            raise ValueError("LLM_API_KEY must be set for LLM_PROVIDER=anthropic.")
        return AnthropicLLMClient(api_key=cfg.llm_api_key, model=cfg.llm_model)
    if not cfg.ollama_base_url:
        raise ValueError("OLLAMA_BASE_URL must be set for LLM_PROVIDER=ollama.")
    return OllamaLLMClient(base_url=cfg.ollama_base_url, model=cfg.llm_model)
