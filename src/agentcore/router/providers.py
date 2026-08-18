from __future__ import annotations

import os
from contextlib import nullcontext
from typing import Any

import httpx

from agentcore.vault.store import AgentVault, SecretRef
from .contracts import LLMResponse, ModelRoute


def _secret_boundary(vault: AgentVault | None, env_name: str, ref: SecretRef | None):
    if ref is None:
        return nullcontext()
    if vault is None:
        raise ValueError("a vault is required when api_key_ref is used")
    return vault.inject_env({env_name: ref})


def _message_text(messages: list[dict[str, str]]) -> str:
    return "\n\n".join(
        f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages
    )


class OpenAICompatibleAdapter:
    """Small dependency-light adapter for OpenAI-compatible chat-completions APIs."""

    def __init__(
        self,
        *,
        name: str,
        model: str,
        base_url: str,
        api_key_env: str,
        vault: AgentVault | None = None,
        api_key_ref: SecretRef | None = None,
        timeout: float = 120.0,
        extra_headers: dict[str, str] | None = None,
    ):
        self.name = name
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key_env = api_key_env
        self.vault = vault
        self.api_key_ref = api_key_ref
        self.timeout = timeout
        self.extra_headers = extra_headers or {}

    def complete(self, *, system, messages, max_output_tokens=None, metadata=None) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": ([{"role": "system", "content": system}] if system else []) + messages,
        }
        if max_output_tokens is not None:
            payload["max_tokens"] = max_output_tokens

        with _secret_boundary(self.vault, self.api_key_env, self.api_key_ref):
            key = os.environ.get(self.api_key_env)
            if not key:
                raise RuntimeError(f"missing credential in {self.api_key_env}")
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            headers.update(self.extra_headers)
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
        response.raise_for_status()
        data = response.json()
        text = data["choices"][0]["message"]["content"]
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            route=ModelRoute.RUNTIME,  # router overwrites semantic route
            usage=data.get("usage") or {},
            metadata={"request_id": response.headers.get("x-request-id")},
        )


class GeminiAdapter:
    """Gemini generateContent adapter with optional native Google Search grounding."""

    DEFAULT_MODEL = "gemini-3.6-flash"
    INPUT_TOKEN_LIMIT = 1_048_576
    OUTPUT_TOKEN_LIMIT = 65_536

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        api_key_env: str = "GEMINI_API_KEY",
        vault: AgentVault | None = None,
        api_key_ref: SecretRef | None = None,
        google_search: bool = False,
        timeout: float = 120.0,
    ):
        self.name = "google"
        self.model = model
        self.api_key_env = api_key_env
        self.vault = vault
        self.api_key_ref = api_key_ref
        self.google_search = google_search
        self.timeout = timeout

    def complete(self, *, system, messages, max_output_tokens=None, metadata=None) -> LLMResponse:
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": _message_text(messages)}]}],
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        if self.google_search:
            payload["tools"] = [{"google_search": {}}]
        if max_output_tokens is not None:
            if max_output_tokens > self.OUTPUT_TOKEN_LIMIT:
                raise ValueError(
                    f"Gemini 3.6 Flash output limit is {self.OUTPUT_TOKEN_LIMIT} tokens"
                )
            payload["generationConfig"] = {"maxOutputTokens": max_output_tokens}

        with _secret_boundary(self.vault, self.api_key_env, self.api_key_ref):
            key = os.environ.get(self.api_key_env)
            if not key:
                raise RuntimeError(f"missing credential in {self.api_key_env}")
            response = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json=payload,
                timeout=self.timeout,
            )
        response.raise_for_status()
        data = response.json()
        parts = data["candidates"][0]["content"]["parts"]
        text = "\n".join(p.get("text", "") for p in parts if p.get("text"))
        grounding = data["candidates"][0].get("groundingMetadata") or {}
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            route=ModelRoute.RESEARCH,
            usage=data.get("usageMetadata") or {},
            metadata={"grounding": grounding},
        )


class AnthropicAdapter:
    def __init__(
        self,
        *,
        model: str = "claude-fable-5",
        api_key_env: str = "ANTHROPIC_API_KEY",
        vault: AgentVault | None = None,
        api_key_ref: SecretRef | None = None,
        timeout: float = 300.0,
        anthropic_version: str = "2023-06-01",
    ):
        self.name = "anthropic"
        self.model = model
        self.api_key_env = api_key_env
        self.vault = vault
        self.api_key_ref = api_key_ref
        self.timeout = timeout
        self.anthropic_version = anthropic_version

    def complete(self, *, system, messages, max_output_tokens=None, metadata=None) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_output_tokens or 8192,
            "messages": messages,
        }
        if system:
            payload["system"] = system

        with _secret_boundary(self.vault, self.api_key_env, self.api_key_ref):
            key = os.environ.get(self.api_key_env)
            if not key:
                raise RuntimeError(f"missing credential in {self.api_key_env}")
            response = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": key,
                    "anthropic-version": self.anthropic_version,
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self.timeout,
            )
        response.raise_for_status()
        data = response.json()
        text = "\n".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            route=ModelRoute.ARCHITECTURE,
            usage=data.get("usage") or {},
            metadata={"request_id": response.headers.get("request-id")},
        )
