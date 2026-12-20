from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import fakes  # noqa: E402


def _serve(app) -> str:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    return f"http://127.0.0.1:{port}"


# Configure Jarvis before it is imported: both providers available, Claude as default.
os.environ.update({
    "JARVIS_PASSWORD": "test-password",
    "JARVIS_DB": str(Path(tempfile.mkdtemp()) / "test.db"),
    "ANTHROPIC_API_KEY": "test-key",
    "ANTHROPIC_BASE_URL": _serve(fakes.claude),
    "OLLAMA_URL": _serve(fakes.ollama),
    "JARVIS_PROVIDER": "auto",
    "JARVIS_SIRI_TIMEOUT": "10",
})


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def auth(client):
    token = client.post("/api/login", json={"password": "test-password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def fake_search(monkeypatch):
    from app import tools

    async def search(query: str, kind: str = "web", limit: int = 6) -> str:
        return f"1. Result for {query}\n   https://example.com\n   snippet"

    monkeypatch.setattr(tools, "web_search", search)
