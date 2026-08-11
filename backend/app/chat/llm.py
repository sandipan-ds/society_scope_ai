"""Minimal OpenAI-compatible chat client: OpenRouter / NVIDIA NIM / Ollama.

Scope guardrail (docs/07_PROMPT_GUARDRAILS.md): used ONLY for public
document answers. Private account data is never sent to any LLM.

Deployment chain (provider=nim): NIM primary model -> NIM fallback model ->
OpenRouter :free models (separate quota pool) -> None (deterministic
composer takes over). Every failure moves to the next step silently.
"""
from __future__ import annotations

import httpx

from app.config.settings import get_settings


def is_configured() -> bool:
    s = get_settings()
    if not s.llm_enabled:
        return False
    if s.llm_provider == "ollama":
        return bool(s.ollama_model)
    if s.llm_provider == "nim":
        return bool(s.nim_api_key and s.nim_model)
    return bool(s.openrouter_api_key and s.llm_model)


def _endpoint(s) -> tuple[str, str, dict]:
    """(url, model, headers) for the configured provider."""
    if s.llm_provider == "ollama":
        return (
            f"{s.ollama_base_url.rstrip('/')}/chat/completions",
            s.ollama_model,
            {"Content-Type": "application/json"},
        )
    if s.llm_provider == "nim":
        return (
            f"{s.nim_base_url.rstrip('/')}/chat/completions",
            s.nim_model,
            {
                "Authorization": f"Bearer {s.nim_api_key}",
                "Content-Type": "application/json",
            },
        )
    return (
        f"{s.openrouter_base_url.rstrip('/')}/chat/completions",
        s.llm_model,
        {
            "Authorization": f"Bearer {s.openrouter_api_key}",
            "Content-Type": "application/json",
        },
    )


def _chain_steps(s) -> list[tuple[str, str, dict]]:
    """Ordered (url, model, headers) attempts for the deployment chain."""
    steps: list[tuple[str, str, dict]] = []
    if s.llm_provider == "nim":
        steps.append(
            (
                f"{s.nim_base_url.rstrip('/')}/chat/completions",
                s.nim_model,
                {"Authorization": f"Bearer {s.nim_api_key}", "Content-Type": "application/json"},
            )
        )
        if s.nim_fallback_model:
            steps.append((steps[0][0], s.nim_fallback_model, steps[0][2]))
        if s.openrouter_api_key:
            or_headers = {
                "Authorization": f"Bearer {s.openrouter_api_key}",
                "Content-Type": "application/json",
            }
            or_url = f"{s.openrouter_base_url.rstrip('/')}/chat/completions"
            steps.extend((or_url, m, or_headers) for m in s.openrouter_free_models)
    else:
        steps.append(_endpoint(s))
    return steps


def chat_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 400,
    timeout: float = 60.0,
) -> str | None:
    """Single call to the configured provider. None on any failure."""
    s = get_settings()
    if not is_configured():
        return None

    url, model, headers = _endpoint(s)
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
        return (content or "").strip() or None
    except Exception:
        return None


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
    if not is_configured():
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
