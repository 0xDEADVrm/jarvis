from __future__ import annotations

from typing import Any, AsyncIterator, Protocol


class ProviderError(Exception):
    """An error with a message that is safe and useful to show the user."""


class Provider(Protocol):
    name: str
    model: str

    def user_message(self, text: str, images: list[dict[str, str]]) -> dict[str, Any]:
        """Builds a user message in this provider's own format."""

    def run(self, cid: str, system: str, history: list[dict[str, Any]], effort: str) -> AsyncIterator[dict[str, Any]]:
        """Runs one turn (with tool rounds). `history` already ends with the new user message.
        Saves every message it adds via store.save_message and yields UI events:
        {"type": "text", "text": ...} and {"type": "status", "text": ...}."""

    async def research(self, prompt: str) -> str:
        """A one-off, unsaved request that may use web search. Used for the briefing notes."""
