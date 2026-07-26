# Test package root.
#
# The test suite pins LLM_ENABLED=false BEFORE any app module is imported so
# answers are produced by the deterministic composer — routing, refusal,
# scoping, and content checks must never depend on an external LLM call.
# The live-LLM smoke path is covered separately in test_llm.py.
import os

os.environ["LLM_ENABLED"] = "false"
