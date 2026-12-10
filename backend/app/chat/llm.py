"""Minimal OpenAI-compatible chat client: OpenRouter / NVIDIA NIM / Ollama.

Scope guardrail (docs/07_PROMPT_GUARDRAILS.md): used ONLY for public
document answers. Private account data is never sent to any LLM.

Default provider (openrouter): OpenRouter primary + :free models -> NVIDIA NIM
primary -> NVIDIA NIM fallback -> None (deterministic composer takes over).
With provider=nim, NVIDIA NIM is tried first and OpenRouter is the fallback.
With provider=ollama, only the local Ollama endpoint is used.
"""
from __future__ import annotations

import logging
import re

import httpx

from app.config.settings import get_settings

logger = logging.getLogger(__name__)

# Outbound guard against accidental private-ledger, credential, or canary leaks.
_UNSAFE_OUTBOUND_PATTERNS = [
    re.compile(r"__PII_CANARY__"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}"),
    re.compile(r"\b(?:sk-or-v1-|nvapi-)[A-Za-z0-9_-]{12,}"),
    re.compile(r"DEV_PASSWORD_HASH:"),
    re.compile(r"\bResident of flat\s+\d+\b", re.IGNORECASE),
    re.compile(r"\bOutstanding maintenance:\s*Rs", re.IGNORECASE),
    re.compile(r"\bUnpaid fines:\s*Rs", re.IGNORECASE),
]


class UnsafeOutboundPayloadError(ValueError):
    """Raised before network dispatch when an LLM payload contains private/secret markers."""


def _assert_public_safe(messages: list[dict[str, str]]) -> None:
    combined = "\n".join(str(m.get("content", "")) for m in messages)
    for pattern in _UNSAFE_OUTBOUND_PATTERNS:
        if pattern.search(combined):
            raise UnsafeOutboundPayloadError(f"Blocked unsafe outbound LLM payload ({pattern.pattern})")


def _openrouter_steps(s) -> list[tuple[str, str, dict]]:
    if not s.openrouter_api_key:
        return []
    headers = {
        "Authorization": f"Bearer {s.openrouter_api_key}",
        "Content-Type": "application/json",
    }
    url = f"{s.openrouter_base_url.rstrip('/')}/chat/completions"
    models: list[str] = []
    for candidate in [s.llm_model, *s.openrouter_free_models]:
        if candidate and candidate not in models:
            models.append(candidate)
    return [(url, m, headers) for m in models]


def _nim_steps(s) -> list[tuple[str, str, dict]]:
    if not s.nim_api_key:
        return []
    headers = {
        "Authorization": f"Bearer {s.nim_api_key}",
        "Content-Type": "application/json",
    }
    url = f"{s.nim_base_url.rstrip('/')}/chat/completions"
    models: list[str] = []
    for candidate in [s.nim_model, s.nim_fallback_model]:
        if candidate and candidate not in models:
            models.append(candidate)
    return [(url, m, headers) for m in models]


def _chain_steps(s) -> list[tuple[str, str, dict]]:
    """Ordered (url, model, headers) attempts for the configured provider."""
    provider = (s.llm_provider or "openrouter").strip().lower()
    if provider == "ollama":
        if not s.ollama_model:
            return []
        return [
            (
                f"{s.ollama_base_url.rstrip('/')}/chat/completions",
                s.ollama_model,
                {"Content-Type": "application/json"},
            )
        ]
    if provider == "nim":
        return _nim_steps(s) + _openrouter_steps(s)
    # Default: OpenRouter first, then NVIDIA NIM if OpenRouter is missing or fails.
    return _openrouter_steps(s) + _nim_steps(s)


def is_configured() -> bool:
    s = get_settings()
    if not s.llm_enabled:
        return False
    return bool(_chain_steps(s))


def chat_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 400,
    timeout: float = 60.0,
) -> str | None:
    """Try the configured provider chain and return the first reply, or None."""
    reply, _model = chat_completion_chain(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
    )
    return reply


def chat_completion_chain(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 400,
    timeout: float = 60.0,
) -> tuple[str | None, str | None]:
    """Try each chain step in order; return (reply, model_used).

    (None, None) means every LLM attempt failed — callers then use the
    deterministic composer. Private account data is never sent to any model.
    """
    s = get_settings()
    if not s.llm_enabled:
        return None, None

    try:
        _assert_public_safe(messages)
    except UnsafeOutboundPayloadError as exc:
        logger.warning("%s", exc)
        return None, None

    for url, model, headers in _chain_steps(s):
        try:
            resp = httpx.post(
                url,
                headers=headers,
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            content = (content or "").strip()
            if content:
                return content, model
        except Exception:
            continue  # next chain step
    return None, None
