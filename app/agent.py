"""Turn orchestration: chats, Siri voice sessions and the morning briefing."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Awaitable, Callable

from . import config, persona, store
from .providers.base import Provider, ProviderError
from .providers.claude import ClaudeProvider
from .providers.ollama import OllamaProvider

log = logging.getLogger("jarvis")

PROVIDERS: dict[str, Provider] = {}
if "claude" in config.available_providers():
    PROVIDERS["claude"] = ClaudeProvider()
if "ollama" in config.available_providers():
    PROVIDERS["ollama"] = OllamaProvider()


def pick_provider(requested: str | None) -> str:
    return requested if requested in PROVIDERS else config.default_provider()


def new_conversation(title: str, source: str, provider: str | None = None) -> str:
    return store.new_conversation(title, source, pick_provider(provider), persona.system_prompt())


async def run_turn(cid: str, text: str, images: list[dict[str, str]], voice: bool, display: str,
                   effort: str | None = None) -> AsyncIterator[dict[str, Any]]:
    """Runs one user turn and yields UI events: text, status and error."""
    system, provider_name, history = store.load_conversation(cid)
    provider = PROVIDERS.get(provider_name)
    if provider is None:
        yield {"type": "error", "text": f"This chat uses '{provider_name}', which isn't set up on this server. "
                                        "Start a new chat."}
        return
    prefix = f"[{persona.stamp()}{' | voice request' if voice else ''}]\n"
    msg = provider.user_message(prefix + text, images)
    history.append(msg)
    store.save_message(cid, msg, display)
    try:
        async for ev in provider.run(cid, system, history, effort or (config.VOICE_EFFORT if voice else config.EFFORT)):
            yield ev
    except ProviderError as e:
        yield {"type": "error", "text": str(e)}


# --------------------------------------------------------------------------- voice / Siri

ENDED_VOICE: set[str] = set()  # voice sessions closed with "stop"/"goodbye"
BACKGROUND: set[asyncio.Task] = set()
STOP_PHRASES = re.compile(
    r"^\s*(stop|cancel|exit|quit|that'?s (all|it)|no thanks?|nothing|goodbye|good bye|bye|thanks?( you)?"
    r"( jarvis)?|never ?mind|i'?m (done|good))[\s.!]*$",
    re.I,
)
HOLDING_REPLY = "That one's taking a while. I'll keep working on it, and the full answer will be in the Jarvis app."


def active_voice_conversation() -> str | None:
    ids = store.recent_voice_conversations(time.time() - config.VOICE_SESSION_SECONDS)
    return next((i for i in ids if i not in ENDED_VOICE), None)


def end_voice_session() -> str:
    cid = active_voice_conversation() or ""
    if cid:
        ENDED_VOICE.add(cid)
    return cid


def speakable(text: str) -> str:
    """Last-line cleanup so Siri doesn't read out Markdown or links."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#`>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()


async def run_voice_job(cid: str, make_text: Callable[[], Awaitable[str]], display: str, timeout: float) -> str:
    """If a turn takes longer than Siri will wait, it keeps running in the background
    (the answer appears in the app) and Siri gets a holding reply."""
    parts: list[str] = []
    errors: list[str] = []

    async def consume() -> None:
        text = await make_text()
        async for ev in run_turn(cid, text, [], voice=True, display=display):
            if ev["type"] == "text":
                parts.append(ev["text"])
            elif ev["type"] == "error":
                errors.append(ev["text"])

    task = asyncio.create_task(consume())
    BACKGROUND.add(task)
    task.add_done_callback(BACKGROUND.discard)
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except asyncio.TimeoutError:
        return HOLDING_REPLY
    except ProviderError as e:
        return f"Sorry, something went wrong: {e}"
    if errors and not parts:
        return f"Sorry, something went wrong: {errors[0]}"
    return "".join(parts).strip() or "I don't have an answer for that."


async def voice_turn(q: str, new: bool) -> tuple[str, str]:
    cid = (None if new else active_voice_conversation()) or new_conversation("Voice: " + q, "voice")

    async def text() -> str:
        return q

    return cid, await run_voice_job(cid, text, q, config.SIRI_TIMEOUT)


# --------------------------------------------------------------------------- morning briefing

DIGESTS: dict[str, tuple[float, str]] = {}  # location -> (gathered_at, notes)
DIGEST_LOCK = asyncio.Lock()


async def get_digest(location: str, force: bool = False) -> str:
    async with DIGEST_LOCK:
        cached = DIGESTS.get(location)
        if cached and not force and time.time() - cached[0] < config.DIGEST_MAX_AGE:
            return cached[1]
        notes = await PROVIDERS[config.default_provider()].research(persona.digest_prompt(location))
        DIGESTS[location] = (time.time(), notes)
        return notes


async def prep_briefing_daily() -> None:
    """Gathers weather and news shortly before you wake up, so the briefing is instant."""
    hour, minute = (int(x) for x in config.BRIEFING_PREP.split(":"))
    while True:
        now = datetime.now().astimezone()
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        await asyncio.sleep((target - now).total_seconds())
        try:
            await get_digest(config.BRIEFING_LOCATION, force=True)
            log.info("Morning briefing notes ready")
        except Exception:  # keep the daily loop alive whatever happens
            log.exception("Could not prepare the morning briefing")


async def briefing_turn(location: str, calendar: str, reminders: str, timeout: float) -> tuple[str, str]:
    location = location.strip() or config.BRIEFING_LOCATION
    # Stored as a voice conversation, so "Hey Siri, Jarvis" right after can ask about it.
    cid = new_conversation("Morning briefing", "voice")

    async def text() -> str:
        try:
            notes = await get_digest(location)
        except ProviderError as e:
            notes = f"(Couldn't gather weather and news: {e})"
        return persona.BRIEFING_REQUEST.format(
            notes=notes or "(none)",
            calendar=calendar.strip() or "(nothing provided)",
            reminders=reminders.strip() or "(nothing provided)",
        )

    return cid, await run_voice_job(cid, text, "☀️ Morning briefing", timeout)
