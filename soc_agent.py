"""Unified launcher for Society Scope AI (`soc_agent`).

Usage (from the repo root):
    run soc_agent api        # Default API mode (OpenRouter -> NVIDIA NIM fallback)
    run soc_agent ollama     # Local Ollama mode (gemma-4-e2b-it:latest by default)
    run soc_agent no-llm     # Deterministic mode (no LLM calls)
    run soc_agent nim        # NVIDIA NIM first -> OpenRouter fallback

Options:
    --model <name>           Override model for the chosen provider
    --port <port>            Backend port (default: 8000)
    --no-browser             Start backend without auto-opening demo-login.html
    --no-reload              Disable uvicorn --reload
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
BACKEND_DIR = REPO_ROOT / "backend"
DEMO_HTML = REPO_ROOT / "demo-login.html"
DEFAULT_OLLAMA_MODEL = "gemma-4-e2b-it:latest"


def build_env(mode: str, *, model: str | None = None, base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return environment overrides for the requested LLM mode."""
    env = dict(base_env if base_env is not None else os.environ)
    m = mode.strip().lower()

    if m == "api":
        env["LLM_ENABLED"] = "true"
        env["LLM_PROVIDER"] = "openrouter"
        if model:
            env["OPENROUTER_MODEL"] = model
    elif m == "nim":
        env["LLM_ENABLED"] = "true"
        env["LLM_PROVIDER"] = "nim"
        if model:
            env["NVIDIA_NIM_MODEL"] = model
    elif m == "ollama":
        env["LLM_ENABLED"] = "true"
        env["LLM_PROVIDER"] = "ollama"
        env["OLLAMA_BASE_URL"] = env.get("OLLAMA_BASE_URL") or "http://localhost:11434/v1"
        env["OLLAMA_MODEL"] = model or env.get("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
    elif m == "no-llm":
        env["LLM_ENABLED"] = "false"
    else:
        raise ValueError(f"Unknown mode {mode!r}; expected one of: api, ollama, no-llm, nim")

    return env


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    args = list(sys.argv[1:] if argv is None else argv)
    # Allow `run soc_agent <mode> ...` as well as `python soc_agent.py <mode> ...`.
    if args and args[0].lower() == "soc_agent":
        args = args[1:]

    parser = argparse.ArgumentParser(
        prog="run soc_agent",
        description="Launch Society Scope AI backend and demo UI in api, ollama, or no-llm mode.",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="api",
        choices=["api", "ollama", "no-llm", "nim"],
        help="LLM mode: api (OpenRouter -> NIM fallback), ollama (local), no-llm (deterministic), nim (NIM first)",
    )
    parser.add_argument("--model", default=None, help="Override model name for the selected mode.")
    parser.add_argument("--port", type=int, default=8000, help="Port for uvicorn (default: 8000).")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open demo-login.html.")
    parser.add_argument("--no-reload", action="store_true", help="Disable uvicorn --reload.")
    return parser.parse_args(args)


def _check_ollama(base_url: str, model: str) -> None:
    tags_url = base_url.rstrip("/")
    if tags_url.endswith("/v1"):
        tags_url = tags_url[:-3]
    tags_url = f"{tags_url}/api/tags"
    try:
        with urllib.request.urlopen(tags_url, timeout=2.0) as resp:
            if resp.status == 200:
                print(f"[soc_agent] Ollama reachable ({tags_url}); model: {model}")
                return
    except Exception:
        pass
    print(
        f"[soc_agent] Warning: Ollama did not respond at {tags_url}. "
        f"Start Ollama Desktop or run `ollama serve` so '{model}' can answer."
    )


def _open_demo_when_ready(port: int, demo_path: Path) -> None:
    health_url = f"http://127.0.0.1:{port}/health"
    for _ in range(60):
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    if demo_path.exists():
                        print(f"[soc_agent] Backend ready — opening {demo_path.name} in browser...")
                        webbrowser.open(demo_path.resolve().as_uri())
                    return
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)


def main(argv: list[str] | None = None) -> int:
    opts = parse_args(argv)
    env = build_env(opts.mode, model=opts.model)

    mode_desc = {
        "api": "API mode (OpenRouter primary -> NVIDIA NIM fallback)",
        "nim": "API mode (NVIDIA NIM primary -> OpenRouter fallback)",
        "ollama": f"Local Ollama ({env.get('OLLAMA_MODEL', DEFAULT_OLLAMA_MODEL)})",
        "no-llm": "Deterministic mode (LLM disabled)",
    }[opts.mode]

    print("============================================================")
    print("  Society Scope AI — soc_agent")
    print(f"  Mode:    {mode_desc}")
    print(f"  Backend: http://127.0.0.1:{opts.port}")
    print(f"  UI:      {DEMO_HTML}")
    print("============================================================")

    if opts.mode == "ollama":
        _check_ollama(env["OLLAMA_BASE_URL"], env["OLLAMA_MODEL"])

    if not opts.no_browser:
        threading.Thread(
            target=_open_demo_when_ready,
            args=(opts.port, DEMO_HTML),
            daemon=True,
        ).start()

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--port",
        str(opts.port),
    ]
    if not opts.no_reload:
        cmd.append("--reload")

    try:
        proc = subprocess.Popen(cmd, cwd=str(BACKEND_DIR), env=env)
        return proc.wait()
    except KeyboardInterrupt:
        print("\n[soc_agent] Stopping server...")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
