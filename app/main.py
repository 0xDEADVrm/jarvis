"""
J.A.R.V.I.S. - a personal assistant server you host once and use from every device.

  * Web app / PWA  -> iPhone, iPad, Android, Mac, Windows, Linux, smart-TV browsers
  * /api/siri      -> Siri Shortcuts: iPhone, Apple Watch, CarPlay, AirPods, Mac
  * /api/ask       -> terminal and scripts
Conversations and long-term memory live on the server, so every device shares them.
Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, config, store
from .siri_shortcut import build_briefing_shortcut, build_shortcut

if not config.PASSWORD:
    raise SystemExit("Set JARVIS_PASSWORD (see .env.example) before starting Jarvis.")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(agent.prep_briefing_daily()) if config.BRIEFING_PREP else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Jarvis", lifespan=lifespan)
store.init_db()


# --------------------------------------------------------------------------- auth


def make_token() -> str:
    return hmac.new(config.SECRET.encode(), b"jarvis-device-token", hashlib.sha256).hexdigest()


def require_auth(request: Request) -> None:
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else request.query_params.get("token", "")
    if not token or not hmac.compare_digest(token, make_token()):
        raise HTTPException(401, "unauthorized")


AUTH = [Depends(require_auth)]


class LoginIn(BaseModel):
    password: str


@app.post("/api/login")
async def login(body: LoginIn) -> dict[str, str]:
    if not hmac.compare_digest(body.password.encode(), config.PASSWORD.encode()):
        await asyncio.sleep(2)  # slow down password guessing
        raise HTTPException(401, "wrong password")
    return {"token": make_token()}


# --------------------------------------------------------------------------- chat


class ImageIn(BaseModel):
    media_type: str = Field(pattern=r"^image/(jpeg|png|gif|webp)$")
    data: str  # base64, no data: prefix


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=100_000)
    conversation_id: str | None = None
    images: list[ImageIn] = Field(default_factory=list, max_length=5)
    voice: bool = False
    provider: str | None = None  # for new chats: "claude" or "ollama"


@app.post("/api/chat", dependencies=AUTH)
async def chat(body: ChatIn) -> StreamingResponse:
    cid = body.conversation_id or agent.new_conversation(body.text, "app", body.provider)
    try:
        store.load_conversation(cid)
    except store.NotFound:
        raise HTTPException(404, "conversation not found")
    images = [i.model_dump() for i in body.images]

    async def sse() -> AsyncIterator[str]:
        yield f"data: {json.dumps({'type': 'conversation', 'id': cid})}\n\n"
        async for ev in agent.run_turn(cid, body.text, images, body.voice, body.text):
            yield f"data: {json.dumps(ev)}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --------------------------------------------------------------------------- voice, Siri, briefing


class AskIn(BaseModel):
    q: str = Field(min_length=1, max_length=20_000)
    new: bool = False


@app.post("/api/ask", dependencies=AUTH, response_class=PlainTextResponse)
async def ask_post(body: AskIn) -> str:
    return (await agent.voice_turn(body.q, body.new))[1]


@app.get("/api/ask", dependencies=AUTH, response_class=PlainTextResponse)
async def ask_get(q: str, new: bool = False) -> str:
    return (await agent.voice_turn(q, new))[1]


class SiriIn(BaseModel):
    q: str = Field(default="", max_length=20_000)
    new: bool = False


@app.post("/api/siri", dependencies=AUTH)
async def siri(body: SiriIn) -> dict[str, str]:
    """Siri Shortcut endpoint. `reply` is spoken; `done` is "yes" when the
    conversation should end (the user said stop/thanks/bye, or said nothing)."""
    q = body.q.strip()
    if not q or agent.STOP_PHRASES.match(q):
        cid = agent.end_voice_session()
        return {"reply": "Goodbye." if q else "I didn't catch that. Goodbye for now.", "done": "yes",
                "conversation_id": cid}
    cid, reply = await agent.voice_turn(q, body.new)
    return {"reply": agent.speakable(reply), "done": "no", "conversation_id": cid}


class BriefingIn(BaseModel):
    location: str = Field(default="", max_length=500)
    calendar: str = Field(default="", max_length=20_000)
    reminders: str = Field(default="", max_length=20_000)
    source: str = "siri"  # "app" waits longer, since only Siri has a time limit


@app.post("/api/briefing", dependencies=AUTH)
async def briefing(body: BriefingIn) -> dict[str, str]:
    timeout = config.SIRI_TIMEOUT if body.source == "siri" else 300.0
    cid, reply = await agent.briefing_turn(body.location, body.calendar, body.reminders, timeout)
    return {"reply": agent.speakable(reply), "done": "no", "conversation_id": cid}


@app.get("/api/siri/shortcut", dependencies=AUTH)
async def siri_shortcut(request: Request, base: str = "", kind: str = "conversation") -> Response:
    """An unsigned Shortcuts file with this server's address and the device token filled in.
    iOS only imports signed shortcuts: sign it on a Mac with `shortcuts sign` (siri/install-on-mac.sh)."""
    base = base.rstrip("/") or str(request.base_url).rstrip("/")
    if not re.match(r"^https?://[\w.\-:\[\]]+$", base):
        raise HTTPException(400, "bad base url")
    if kind == "briefing":
        data, name = build_briefing_shortcut(base + "/api/briefing", base + "/api/siri", make_token()), "Good Morning"
    else:
        data, name = build_shortcut(base + "/api/siri", make_token()), "Jarvis"
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{name}.shortcut"'})


# --------------------------------------------------------------------------- history & memory


@app.get("/api/conversations", dependencies=AUTH)
async def list_conversations() -> list[dict[str, Any]]:
    return store.list_conversations()


@app.get("/api/conversations/{cid}", dependencies=AUTH)
async def get_conversation(cid: str) -> list[dict[str, Any]]:
    return store.conversation_display(cid)


@app.delete("/api/conversations/{cid}", dependencies=AUTH)
async def delete_conversation(cid: str) -> dict[str, bool]:
    store.delete_conversation(cid)
    return {"ok": True}


@app.get("/api/memories", dependencies=AUTH)
async def list_memories() -> list[dict[str, Any]]:
    return store.list_memories()


@app.delete("/api/memories/{mid}", dependencies=AUTH)
async def delete_memory(mid: int) -> dict[str, bool]:
    store.delete_memory(mid)
    return {"ok": True}


@app.get("/api/health")
async def health() -> JSONResponse:
    return JSONResponse({"ok": True})


@app.get("/api/info", dependencies=AUTH)
async def info() -> dict[str, Any]:
    return {"default": config.default_provider(),
            "providers": [{"name": p.name, "model": p.model} for p in agent.PROVIDERS.values()]}


# --------------------------------------------------------------------------- static files


@app.get("/siri/install-on-mac.sh")
async def siri_mac_script() -> FileResponse:
    return FileResponse(config.ROOT / "siri" / "install-on-mac.sh", media_type="text/x-shellscript")


@app.get("/sw.js")
async def service_worker() -> FileResponse:
    return FileResponse(config.ROOT / "static" / "sw.js", media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/"})


app.mount("/", StaticFiles(directory=config.ROOT / "static", html=True), name="static")
