"""All settings come from environment variables (see .env.example)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


# --- access
PASSWORD = env("JARVIS_PASSWORD")
SECRET = env("JARVIS_SECRET") or hashlib.sha256(("jarvis:" + PASSWORD).encode()).hexdigest()
OWNER = env("JARVIS_OWNER_NAME")
DB_PATH = Path(env("JARVIS_DB") or ROOT / "data" / "jarvis.db")

# --- AI providers
# auto: Claude when an API key is present, otherwise the free local model (Ollama).
PROVIDER_SETTING = env("JARVIS_PROVIDER", "auto").lower()  # auto | claude | ollama
HAS_CLAUDE_KEY = bool(env("ANTHROPIC_API_KEY") or env("ANTHROPIC_AUTH_TOKEN"))

CLAUDE_MODEL = env("JARVIS_MODEL", "claude-opus-5-5")
EFFORT = env("JARVIS_EFFORT", "medium")  # low | medium | high | xhigh | max
VOICE_EFFORT = env("JARVIS_VOICE_EFFORT", "low")

OLLAMA_URL = env("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = env("JARVIS_OLLAMA_MODEL", "llama3.1:8b")
OLLAMA_CTX = int(env("JARVIS_OLLAMA_CTX", "16384"))
OLLAMA_THINK = env("JARVIS_OLLAMA_THINK")  # "", "true" or "false" (for thinking models like qwen3)

# Free web search for the local model: DuckDuckGo by default, or your own SearXNG.
SEARXNG_URL = env("SEARXNG_URL").rstrip("/")

# --- voice / Siri
SIRI_TIMEOUT = float(env("JARVIS_SIRI_TIMEOUT", "45"))
VOICE_SESSION_SECONDS = 15 * 60

# --- morning briefing
BRIEFING_LOCATION = env("JARVIS_LOCATION")
BRIEFING_PREP = env("JARVIS_BRIEFING_PREP")
DIGEST_MAX_AGE = 3 * 3600

MAX_TOOL_ROUNDS = 12


def available_providers() -> list[str]:
    if PROVIDER_SETTING == "claude":
        return ["claude"]
    if PROVIDER_SETTING == "ollama":
        return ["ollama"]
    return (["claude"] if HAS_CLAUDE_KEY else []) + ["ollama"]


def default_provider() -> str:
    return available_providers()[0]
