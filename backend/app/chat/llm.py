"""Minimal OpenRouter (OpenAI-compatible) chat client.

Scope guardrail (docs/07_PROMPT_GUARDRAILS.md): this client is used ONLY for
public document answers. Private account data (dues, fines, payments) is
never sent to the LLM — those answers stay deterministic and local.

Any failure (missing config, network, API error, empty reply) returns None
so callers can fall back to the deterministic composer.
"""
from __future__ import annotations

import httpx

from app.config.settings import get_settings


def is_configured() -> bool:
    s = get_settings()
    return bool(s.llm_enabled and s.openrouter_api_key and s.llm_model)


def chat_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 400,
    timeout: float = 30.0,
) -> str | None:
    """Return the assistant reply text, or None on any failure."""
    s = get_settings()
    if not is_configured():
        return None
    try:
        resp = httpx.post(
            f"{s.openrouter_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {s.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": s.llm_model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return content.strip() or None
    except Exception:
        return None
