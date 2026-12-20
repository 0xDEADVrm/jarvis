"""Fake Claude and Ollama servers, so the tests need no API key, GPU or network."""

from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

claude = FastAPI()
claude.state.calls = []


def _sse(kind: str, data: dict) -> str:
    data["type"] = kind
    return f"event: {kind}\ndata: {json.dumps(data)}\n\n"


@claude.post("/v1/messages")
async def claude_messages(req: Request) -> StreamingResponse:
    body = await req.json()
    claude.state.calls.append(body)
    last = body["messages"][-1]["content"]
    tool_round = isinstance(last, list) and last and last[0].get("type") == "tool_result"
    wants_memory = not tool_round and "remember" in json.dumps(last)

    def gen():
        yield _sse("message_start", {"message": {
            "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 0}}})
        yield _sse("content_block_start", {"index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
        yield _sse("content_block_delta", {"index": 0, "delta": {"type": "signature_delta", "signature": "sig"}})
        yield _sse("content_block_stop", {"index": 0})
        yield _sse("content_block_start", {"index": 1, "content_block": {"type": "text", "text": ""}})
        text = "Noted." if wants_memory else "Claude hello."
        yield _sse("content_block_delta", {"index": 1, "delta": {"type": "text_delta", "text": text}})
        yield _sse("content_block_stop", {"index": 1})
        stop = "end_turn"
        if wants_memory:
            yield _sse("content_block_start", {"index": 2, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "remember", "input": {}}})
            yield _sse("content_block_delta", {"index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"fact": "Likes tea"}'}})
            yield _sse("content_block_stop", {"index": 2})
            stop = "tool_use"
        yield _sse("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}})
        yield _sse("message_stop", {})

    return StreamingResponse(gen(), media_type="text/event-stream")


ollama = FastAPI()
ollama.state.calls = []


@ollama.post("/api/chat")
async def ollama_chat(req: Request):
    body = await req.json()
    ollama.state.calls.append(body)
    if body["model"] == "missing":
        return JSONResponse({"error": "model 'missing' not found"}, status_code=404)
    last = body["messages"][-1]
    asks = last["content"] if last["role"] == "user" else ""

    def line(content: str = "", tool_calls: list | None = None, done: bool = False) -> str:
        msg: dict = {"role": "assistant", "content": content}
        if tool_calls:
            msg["tool_calls"] = tool_calls
        return json.dumps({"model": body["model"], "message": msg, "done": done}) + "\n"

    def gen():
        if "remember" in asks:
            yield line("On it.")
            yield line(tool_calls=[{"function": {"name": "remember", "arguments": {"fact": "Likes chai"}}}])
        elif "search" in asks:
            yield line(tool_calls=[{"function": {"name": "web_search", "arguments": {"query": "jarvis news"}}}])
        elif "think" in asks:
            for part in ["<thi", "nk>secret plan</th", "ink>Visible ", "answer."]:
                yield line(part)
        elif last["role"] == "tool":
            yield line(f"Tool said: {last['content'][:40]}")
        else:
            yield line("Local ")
            yield line("hello.")
        yield line(done=True)

    return StreamingResponse(gen(), media_type="application/x-ndjson")
