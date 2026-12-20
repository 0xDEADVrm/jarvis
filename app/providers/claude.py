"""Claude (paid, most capable). Uses Anthropic's built-in web search and page fetching."""

from __future__ import annotations

from typing import Any, AsyncIterator

import anthropic

from .. import config, store, tools
from .base import ProviderError

SERVER_TOOLS: list[dict[str, Any]] = [
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 8},
    {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 5},
]
TOOLS = SERVER_TOOLS + tools.claude_tools({"remember", "forget"})
# If a safety classifier declines, the API re-runs the turn on a fallback model.
FALLBACK = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


def _dump(blocks: list[Any]) -> list[dict[str, Any]]:
    return [b.model_dump(mode="json", exclude_none=True) for b in blocks]


def _text(blocks: list[Any]) -> str:
    return "".join(b.text for b in blocks if getattr(b, "type", None) == "text")


class ClaudeProvider:
    name = "claude"

    def __init__(self) -> None:
        self.model = config.CLAUDE_MODEL
        self._client: anthropic.AsyncAnthropic | None = None

    @property
    def client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:  # created on first use, so the free mode never needs a key
            self._client = anthropic.AsyncAnthropic()
        return self._client

    def user_message(self, text: str, images: list[dict[str, str]]) -> dict[str, Any]:
        content: list[dict[str, Any]] = [
            {"type": "image", "source": {"type": "base64", "media_type": i["media_type"], "data": i["data"]}}
            for i in images
        ]
        content.append({"type": "text", "text": text})
        return {"role": "user", "content": content}

    async def run(self, cid: str, system: str, history: list[dict[str, Any]], effort: str) -> AsyncIterator[dict[str, Any]]:
        try:
            async for ev in self._run(cid, system, history, effort):
                yield ev
        except anthropic.RateLimitError as e:
            raise ProviderError("Claude is rate limiting requests. Try again in a moment.") from e
        except anthropic.AuthenticationError as e:
            raise ProviderError("Claude rejected the API key. Check ANTHROPIC_API_KEY.") from e
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Claude API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ProviderError("Could not reach the Claude API.") from e

    async def _run(self, cid: str, system: str, history: list[dict[str, Any]], effort: str) -> AsyncIterator[dict[str, Any]]:
        for _ in range(config.MAX_TOOL_ROUNDS):
            async with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=64000,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=history,
                tools=TOOLS,
                thinking={"type": "adaptive"},
                output_config={"effort": effort},
                **FALLBACK,
            ) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield {"type": "text", "text": event.text}
                    elif event.type == "content_block_start":
                        name = getattr(event.content_block, "name", None)
                        if name in tools.STATUS_LABELS:
                            yield {"type": "status", "text": tools.STATUS_LABELS[name] + "…"}
                msg = await stream.get_final_message()

            assistant = {"role": "assistant", "content": _dump(msg.content)}
            history.append(assistant)
            store.save_message(cid, assistant, _text(msg.content))

            if msg.stop_reason == "refusal":
                yield {"type": "text", "text": "\n\n_I can't help with that one._"}
                return
            if msg.stop_reason == "pause_turn":  # long server-tool work: just continue
                continue
            if msg.stop_reason == "max_tokens":
                yield {"type": "text", "text": "\n\n_(Reply cut off at the length limit.)_"}
                return
            if msg.stop_reason != "tool_use":
                return

            results = []
            for block in msg.content:
                if block.type == "tool_use":
                    out, is_err = await tools.run_tool(block.name, block.input)
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": out, "is_error": is_err})
            if not results:
                return
            tool_msg = {"role": "user", "content": results}
            history.append(tool_msg)
            store.save_message(cid, tool_msg, None)
            yield {"type": "text", "text": "\n\n"}

        yield {"type": "text", "text": "\n\n_(Stopped after too many tool rounds.)_"}

    async def research(self, prompt: str) -> str:
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        try:
            for _ in range(4):
                async with self.client.beta.messages.stream(
                    model=self.model, max_tokens=8000, messages=messages, tools=SERVER_TOOLS,
                    thinking={"type": "adaptive"}, output_config={"effort": "low"}, **FALLBACK,
                ) as stream:
                    msg = await stream.get_final_message()
                if msg.stop_reason != "pause_turn":
                    break
                messages.append({"role": "assistant", "content": _dump(msg.content)})
        except anthropic.APIError as e:
            raise ProviderError(f"Claude research failed: {getattr(e, 'message', e)}") from e
        return _text(msg.content).strip()
