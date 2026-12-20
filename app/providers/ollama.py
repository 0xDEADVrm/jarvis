"""Free mode: an open-weight model running on your own computer through Ollama.

Nothing leaves your machine except web searches. Pick any model that supports tool
calling, e.g. llama3.1:8b, qwen3:8b (set JARVIS_OLLAMA_THINK=false for speed), mistral-nemo.
"""

from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator

import httpx

from .. import config, store, tools
from .base import ProviderError

THINK_RE = re.compile(r"<think>.*?(</think>|$)", re.S)


class ThinkFilter:
    """Hides <think>…</think> reasoning that some models write into their reply,
    even when the tags arrive split across streamed chunks."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self.buf = ""
        self.inside = False

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = []
        while True:
            tag = self.CLOSE if self.inside else self.OPEN
            i = self.buf.find(tag)
            if i >= 0:
                if not self.inside:
                    out.append(self.buf[:i])
                self.buf = self.buf[i + len(tag):]
                self.inside = not self.inside
                continue
            # keep back a possible partial tag at the end
            keep = next((k for k in range(len(tag) - 1, 0, -1) if self.buf.endswith(tag[:k])), 0)
            if not self.inside:
                out.append(self.buf[: len(self.buf) - keep])
            self.buf = self.buf[len(self.buf) - keep:]
            return "".join(out)

    def flush(self) -> str:
        rest, self.buf = ("" if self.inside else self.buf), ""
        return rest


class OllamaProvider:
    name = "ollama"

    def __init__(self) -> None:
        self.model = config.OLLAMA_MODEL
        self.url = config.OLLAMA_URL
        self.tools_supported = True

    def user_message(self, text: str, images: list[dict[str, str]]) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": "user", "content": text}
        if images:  # needs a vision model, e.g. qwen2.5vl or llama3.2-vision
            msg["images"] = [i["data"] for i in images]
        return msg

    async def _chat(self, messages: list[dict[str, Any]], tool_defs: list[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": self.model, "messages": messages, "stream": True,
            "options": {"num_ctx": config.OLLAMA_CTX}, "keep_alive": "30m",
        }
        if tool_defs and self.tools_supported:
            payload["tools"] = tool_defs
        if config.OLLAMA_THINK in ("true", "false"):
            payload["think"] = config.OLLAMA_THINK == "true"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as c:
                async with c.stream("POST", f"{self.url}/api/chat", json=payload) as r:
                    if r.status_code != 200:
                        detail = (await r.aread()).decode(errors="replace")
                        if r.status_code == 404 or "not found" in detail:
                            raise ProviderError(
                                f"The model '{self.model}' isn't downloaded yet. On the Ollama computer run: "
                                f"ollama pull {self.model}")
                        if "does not support tools" in detail and self.tools_supported:
                            self.tools_supported = False  # fall back to plain chat, without web search
                            async for chunk in self._chat(messages, []):
                                yield chunk
                            return
                        raise ProviderError(f"Ollama error {r.status_code}: {detail[:300]}")
                    async for line in r.aiter_lines():
                        if line.strip():
                            chunk = json.loads(line)
                            if chunk.get("error"):
                                raise ProviderError(f"Ollama error: {chunk['error']}")
                            yield chunk
        except httpx.ConnectError as e:
            raise ProviderError(
                f"Can't reach Ollama at {self.url}. Is it running? (Install it from ollama.com, then "
                f"`ollama pull {self.model}`.)") from e
        except httpx.TimeoutException as e:
            raise ProviderError("The local model took too long to answer.") from e

    async def _loop(self, messages: list[dict[str, Any]], tool_defs: list[dict[str, Any]],
                    on_message: Any) -> AsyncIterator[dict[str, Any]]:
        """The tool-calling loop shared by chat turns and research."""
        for _ in range(config.MAX_TOOL_ROUNDS):
            content, calls, think = "", [], ThinkFilter()
            async for chunk in self._chat(messages, tool_defs):
                m = chunk.get("message") or {}
                if m.get("content"):
                    content += m["content"]
                    if out := think.feed(m["content"]):
                        yield {"type": "text", "text": out}
                calls.extend(m.get("tool_calls") or [])
            if out := think.flush():
                yield {"type": "text", "text": out}

            clean = THINK_RE.sub("", content).strip()
            assistant: dict[str, Any] = {"role": "assistant", "content": clean}
            if calls:
                assistant["tool_calls"] = calls
            messages.append(assistant)
            on_message(assistant, clean or None)
            if not calls:
                return

            for call in calls:
                fn = call.get("function") or {}
                name = fn.get("name", "")
                yield {"type": "status", "text": tools.STATUS_LABELS.get(name, "Working") + "…"}
                out, _ = await tools.run_tool(name, fn.get("arguments", {}))
                tool_msg = {"role": "tool", "content": out, "tool_name": name}
                messages.append(tool_msg)
                on_message(tool_msg, None)
            if clean:
                yield {"type": "text", "text": "\n\n"}
        yield {"type": "text", "text": "\n\n_(Stopped after too many tool rounds.)_"}

    async def run(self, cid: str, system: str, history: list[dict[str, Any]], effort: str) -> AsyncIterator[dict[str, Any]]:
        messages = [{"role": "system", "content": system}, *history]

        def save(msg: dict[str, Any], display: str | None) -> None:
            history.append(msg)
            store.save_message(cid, msg, display)

        async for ev in self._loop(messages, tools.ollama_tools(), save):
            yield ev

    async def research(self, prompt: str) -> str:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": "You are a fast, factual research assistant. Use the tools, then answer."},
            {"role": "user", "content": prompt},
        ]
        async for _ in self._loop(messages, tools.ollama_tools({"web_search", "fetch_url"}), lambda m, d: None):
            pass
        return next((m["content"] for m in reversed(messages) if m["role"] == "assistant" and m["content"]), "")
