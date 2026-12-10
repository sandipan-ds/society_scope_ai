"""Tests for OpenRouter -> NIM fallback chain in app/chat/llm.py and soc_agent CLI."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))
sys.path.insert(0, str(REPO_ROOT))

import soc_agent  # noqa: E402
from app.chat import llm  # noqa: E402
from app.config.settings import get_settings  # noqa: E402


def _fake_settings(**overrides):
    defaults = dict(
        llm_enabled=True,
        llm_provider="openrouter",
        openrouter_api_key="or-key",
        openrouter_base_url="https://openrouter.ai/api/v1",
        llm_model="google/gemini-3.1-flash-lite",
        openrouter_free_models=["google/gemma-4-26b-a4b-it:free"],
        nim_api_key="nim-key",
        nim_base_url="https://integrate.api.nvidia.com/v1",
        nim_model="google/gemma-4-31b-it",
        nim_fallback_model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        ollama_base_url="http://localhost:11434/v1",
        ollama_model="gemma-4-e2b-it:latest",
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_openrouter_default_falls_back_to_nim():
    s = _fake_settings(llm_provider="openrouter")
    steps = llm._chain_steps(s)
    urls = [u for u, _m, _h in steps]
    models = [m for _u, m, _h in steps]
    assert urls[:2] == ["https://openrouter.ai/api/v1/chat/completions"] * 2
    assert urls[2:] == ["https://integrate.api.nvidia.com/v1/chat/completions"] * 2
    assert models == [
        "google/gemini-3.1-flash-lite",
        "google/gemma-4-26b-a4b-it:free",
        "google/gemma-4-31b-it",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    ]


def test_missing_openrouter_key_still_uses_nim():
    s = _fake_settings(llm_provider="openrouter", openrouter_api_key="")
    steps = llm._chain_steps(s)
    assert len(steps) == 2
    assert all("integrate.api.nvidia.com" in u for u, _m, _h in steps)

    with patch.object(llm, "get_settings", return_value=s):
        assert llm.is_configured() is True


def test_chain_falls_through_openrouter_failure_to_nim():
    s = _fake_settings(llm_provider="openrouter", openrouter_free_models=[])

    class _FailResp:
        def raise_for_status(self):
            raise RuntimeError("503 OpenRouter down")

    class _OkResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "NIM reply"}}]}

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, json["model"]))
        if "openrouter.ai" in url:
            return _FailResp()
        return _OkResp()

    with patch.object(llm, "get_settings", return_value=s), patch.object(llm.httpx, "post", side_effect=fake_post):
        reply, model_used = llm.chat_completion_chain([{"role": "user", "content": "hi"}])

    assert reply == "NIM reply"
    assert model_used == "google/gemma-4-31b-it"
    assert calls[0][0].startswith("https://openrouter.ai")
    assert calls[1][0].startswith("https://integrate.api.nvidia.com")


def test_ollama_and_no_llm_settings():
    s_ollama = _fake_settings(llm_provider="ollama")
    steps = llm._chain_steps(s_ollama)
    assert len(steps) == 1
    assert steps[0][0] == "http://localhost:11434/v1/chat/completions"
    assert steps[0][1] == "gemma-4-e2b-it:latest"

    s_off = _fake_settings(llm_enabled=False)
    with patch.object(llm, "get_settings", return_value=s_off):
        assert llm.is_configured() is False
        assert llm.chat_completion_chain([{"role": "user", "content": "hi"}]) == (None, None)


def test_soc_agent_cli_and_env():
    opts_api = soc_agent.parse_args(["soc_agent", "api"])
    assert opts_api.mode == "api"
    env_api = soc_agent.build_env("api", base_env={})
    assert env_api["LLM_ENABLED"] == "true"
    assert env_api["LLM_PROVIDER"] == "openrouter"

    opts_ol = soc_agent.parse_args(["soc_agent", "ollama", "--model", "qwen2.5:3b", "--no-browser"])
    assert opts_ol.mode == "ollama"
    assert opts_ol.no_browser is True
    env_ol = soc_agent.build_env("ollama", model=opts_ol.model, base_env={})
    assert env_ol["LLM_PROVIDER"] == "ollama"
    assert env_ol["OLLAMA_MODEL"] == "qwen2.5:3b"

    opts_off = soc_agent.parse_args(["soc_agent", "no-llm"])
    assert opts_off.mode == "no-llm"
    env_off = soc_agent.build_env("no-llm", base_env={})
    assert env_off["LLM_ENABLED"] == "false"


def test_default_env_prefers_openrouter():
    prev = {k: os.environ.pop(k, None) for k in ("LLM_PROVIDER", "LLM_ENABLED")}
    try:
        get_settings.cache_clear()
        cwd = os.getcwd()
        os.chdir(REPO_ROOT / "backend")
        try:
            s = get_settings()
            assert s.llm_enabled is True
            assert s.llm_provider == "openrouter"
            assert s.ollama_model == "gemma-4-e2b-it:latest"
        finally:
            os.chdir(cwd)
    finally:
        for k, v in prev.items():
            if v is not None:
                os.environ[k] = v
        get_settings.cache_clear()
