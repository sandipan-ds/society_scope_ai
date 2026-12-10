"""Live-LLM smoke test.

Makes a REAL call to the configured OpenRouter endpoint. Skips when the LLM
is not configured (no key/model) so the suite still runs offline. This is
the only test allowed to touch the network — everything else uses the
deterministic composer.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest


@pytest.mark.live_llm
def test_llm_live_call_if_configured():
    """Verify the OpenRouter credentials actually work (real API call)."""
    previous = os.environ.get("LLM_ENABLED")
    os.environ["LLM_ENABLED"] = "true"
    try:
        from app.config.settings import get_settings

        get_settings.cache_clear()
        from app.chat import llm

        if not llm.is_configured():
            pytest.skip("LLM not configured (no OpenRouter key/model)")

        reply = llm.chat_completion(
            [
                {"role": "system", "content": "Reply with exactly: OK"},
                {"role": "user", "content": "Say OK"},
            ],
            max_tokens=10,
            timeout=30.0,
        )
        assert reply, "LLM call failed or returned empty — check key/model/network"
        assert "ok" in reply.lower()
    finally:
        # Restore the suite-wide deterministic setting and cached settings.
        if previous is None:
            os.environ.pop("LLM_ENABLED", None)
        else:
            os.environ["LLM_ENABLED"] = previous
        from app.config.settings import get_settings

        get_settings.cache_clear()
