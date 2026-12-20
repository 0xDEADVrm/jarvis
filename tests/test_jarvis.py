from __future__ import annotations

import asyncio
import json
import plistlib

import pytest

from tests import fakes


def chat(client, auth, text, **extra):
    """Sends a chat message and returns (conversation_id, full_text, events)."""
    events = []
    with client.stream("POST", "/api/chat", headers=auth, json={"text": text, **extra}) as r:
        assert r.status_code == 200
        for line in r.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    cid = next(e["id"] for e in events if e["type"] == "conversation")
    text_out = "".join(e["text"] for e in events if e["type"] == "text")
    return cid, text_out, events


# --------------------------------------------------------------------------- access


def test_login_rejects_wrong_password(client):
    assert client.post("/api/login", json={"password": "nope"}).status_code == 401


def test_api_requires_token(client):
    assert client.get("/api/conversations").status_code == 401
    assert client.post("/api/siri", json={"q": "hi"}).status_code == 401


def test_info_lists_both_providers(client, auth):
    info = client.get("/api/info", headers=auth).json()
    assert info["default"] == "claude"
    assert {p["name"] for p in info["providers"]} == {"claude", "ollama"}


# --------------------------------------------------------------------------- Claude


def test_claude_chat_runs_memory_tool(client, auth):
    cid, text, events = chat(client, auth, "please remember I like tea")
    assert "Noted." in text and "Claude hello." in text
    assert any(e["type"] == "status" for e in events)
    assert any(m["text"] == "Likes tea" for m in client.get("/api/memories", headers=auth).json())
    # the follow-up request replays the assistant turn unchanged (thinking block included)
    replay = fakes.claude.state.calls[-1]["messages"]
    assert replay[1]["content"][0]["type"] == "thinking"
    assert replay[1]["content"][0]["signature"] == "sig"


def test_new_conversations_see_saved_memories(client, auth):
    chat(client, auth, "hello again")
    assert "Likes tea" in fakes.claude.state.calls[-1]["system"][0]["text"]


# --------------------------------------------------------------------------- Ollama (free mode)


def test_ollama_chat_streams(client, auth):
    cid, text, _ = chat(client, auth, "hi local", provider="ollama")
    assert text == "Local hello."
    convo = next(c for c in client.get("/api/conversations", headers=auth).json() if c["id"] == cid)
    assert convo["provider"] == "ollama"
    sent = fakes.ollama.state.calls[-1]
    assert sent["messages"][0]["role"] == "system"
    assert {t["function"]["name"] for t in sent["tools"]} == {"web_search", "fetch_url", "remember", "forget"}


def test_ollama_tool_loop_and_memory(client, auth):
    cid, text, _ = chat(client, auth, "remember I like chai", provider="ollama")
    assert "On it." in text and "Tool said: Saved as memory" in text
    assert any(m["text"] == "Likes chai" for m in client.get("/api/memories", headers=auth).json())


def test_ollama_web_search(client, auth, fake_search):
    _, text, events = chat(client, auth, "search the news", provider="ollama")
    assert "Tool said: 1. Result for jarvis news" in text
    assert any(e.get("text") == "Searching the web…" for e in events)


def test_ollama_hides_think_tags(client, auth):
    _, text, _ = chat(client, auth, "think hard", provider="ollama")
    assert text == "Visible answer."
    shown = client.get("/api/conversations", headers=auth).json()[0]
    history = client.get(f"/api/conversations/{shown['id']}", headers=auth).json()
    assert "secret" not in json.dumps(history)


def test_ollama_conversation_continues(client, auth):
    cid, _, _ = chat(client, auth, "first", provider="ollama")
    chat(client, auth, "second", conversation_id=cid)
    roles = [m["role"] for m in fakes.ollama.state.calls[-1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


def test_ollama_missing_model_gives_helpful_error(client, auth, monkeypatch):
    from app import agent

    monkeypatch.setattr(agent.PROVIDERS["ollama"], "model", "missing")
    _, _, events = chat(client, auth, "hi", provider="ollama")
    err = next(e for e in events if e["type"] == "error")
    assert "ollama pull missing" in err["text"]


def test_think_filter_split_tags():
    from app.providers.ollama import ThinkFilter

    f = ThinkFilter()
    out = "".join(f.feed(p) for p in ["Hi <", "think>x</", "think> there <th"]) + f.flush()
    assert out == "Hi  there <th"


# --------------------------------------------------------------------------- Siri


def test_siri_conversation_flow(client, auth):
    siri = lambda q: client.post("/api/siri", headers=auth, json={"q": q}).json()  # noqa: E731
    assert siri("stop")["conversation_id"] == ""  # ending with no session creates nothing
    first = siri("what time is it")
    assert first["done"] == "no" and first["reply"]
    assert siri("and tomorrow?")["conversation_id"] == first["conversation_id"]
    bye = siri("Thanks Jarvis.")
    assert bye["done"] == "yes" and bye["conversation_id"] == first["conversation_id"]
    assert siri("new topic")["conversation_id"] != first["conversation_id"]
    assert siri("")["done"] == "yes"


def test_speakable_strips_markdown():
    from app.agent import speakable

    assert speakable("**Hi** see [docs](https://x.y) or https://a.b\n- one") == "Hi see docs or one"


def test_briefing_includes_calendar(client, auth):
    r = client.post("/api/briefing", headers=auth,
                    json={"calendar": "Dentist 10:00", "reminders": "Pay bill", "source": "app"}).json()
    assert r["reply"] and r["conversation_id"]
    sent = json.dumps(fakes.claude.state.calls[-1]["messages"])
    assert "Dentist 10:00" in sent and "Pay bill" in sent


def test_shortcut_files(client, auth):
    for kind, first in (("conversation", "repeat.count"), ("briefing", "getupcomingevents")):
        r = client.get(f"/api/siri/shortcut?kind={kind}&base=https://j.example.ts.net", headers=auth)
        assert r.status_code == 200
        actions = plistlib.loads(r.content)["WFWorkflowActions"]
        assert actions[0]["WFWorkflowActionIdentifier"].endswith(first)
        assert "https://j.example.ts.net/api/" in json.dumps(actions)
    bad = client.get("/api/siri/shortcut?base=javascript:alert(1)", headers=auth)
    assert bad.status_code == 400


# --------------------------------------------------------------------------- tools & storage


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000/", "http://localhost/", "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.1/", "http://[::1]/", "file:///etc/passwd", "ftp://example.com/",
])
def test_fetch_url_refuses_private_addresses(url):
    from app import tools

    out, is_error = asyncio.run(tools.run_tool("fetch_url", {"url": url}))
    assert is_error
    assert "can't be fetched" in out or "Only public" in out


def test_tool_input_validation():
    from app import tools

    assert asyncio.run(tools.run_tool("remember", {"fact": ""}))[1]
    assert asyncio.run(tools.run_tool("forget", {"memory_id": "abc"}))[1]
    assert asyncio.run(tools.run_tool("remember", "not json"))[1]
    assert asyncio.run(tools.run_tool("nope", {}))[1]


def test_html_to_text():
    from app.tools import html_to_text

    title, text = html_to_text("<html><head><title>T</title><script>x()</script></head>"
                               "<body><p>Hello</p><p>World</p></body></html>")
    assert title == "T" and text == "Hello\nWorld" and "x()" not in text


def test_old_database_rows_still_load(client):
    from app import store

    cid = store.new_conversation("legacy", "app", "claude", "sys")
    with store.db() as c:  # a row in the pre-refactor format: content only, no __msg__ wrapper
        c.execute("INSERT INTO messages(conv_id, role, content, display, created) VALUES (?,?,?,?,0)",
                  (cid, "user", json.dumps([{"type": "text", "text": "old"}]), "old"))
    _, provider, msgs = store.load_conversation(cid)
    assert provider == "claude" and msgs == [{"role": "user", "content": [{"type": "text", "text": "old"}]}]
