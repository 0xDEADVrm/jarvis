"""SQLite storage: conversations, messages and long-term memories."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import closing
from typing import Any

from . import config


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(db()) as c, c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS conversations(
              id TEXT PRIMARY KEY, title TEXT, system TEXT NOT NULL, source TEXT,
              created REAL, updated REAL);
            CREATE TABLE IF NOT EXISTS messages(
              id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT NOT NULL, role TEXT NOT NULL,
              content TEXT NOT NULL, display TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS memories(
              id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, created REAL);
            CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conv_id, id);
            """
        )
        cols = {r["name"] for r in c.execute("PRAGMA table_info(conversations)")}
        if "provider" not in cols:  # databases from before local-model support were all Claude
            c.execute("ALTER TABLE conversations ADD COLUMN provider TEXT NOT NULL DEFAULT 'claude'")


# --------------------------------------------------------------------------- memories


def memories_text() -> str:
    with closing(db()) as c:
        rows = c.execute("SELECT id, text FROM memories ORDER BY id").fetchall()
    return "\n".join(f"{r['id']}: {r['text']}" for r in rows) or "(none yet)"


def add_memory(text: str) -> int:
    with closing(db()) as c, c:
        cur = c.execute("INSERT INTO memories(text, created) VALUES (?,?)", (text.strip()[:500], time.time()))
    return int(cur.lastrowid)


def delete_memory(mid: int) -> bool:
    with closing(db()) as c, c:
        return c.execute("DELETE FROM memories WHERE id=?", (mid,)).rowcount > 0


def list_memories() -> list[dict[str, Any]]:
    with closing(db()) as c:
        return [dict(r) for r in c.execute("SELECT id, text, created FROM memories ORDER BY id DESC")]


# --------------------------------------------------------------------------- conversations


class NotFound(Exception):
    pass


def new_conversation(title: str, source: str, provider: str, system: str) -> str:
    # The system prompt is frozen per conversation so the history stays append-only
    # (keeps Claude's prompt cache warm and its preserved-thinking blocks valid).
    cid = uuid.uuid4().hex
    now = time.time()
    with closing(db()) as c, c:
        c.execute(
            "INSERT INTO conversations(id, title, system, source, created, updated, provider) VALUES (?,?,?,?,?,?,?)",
            (cid, title[:80] or "New chat", system, source, now, now, provider),
        )
    return cid


def load_conversation(cid: str) -> tuple[str, str, list[dict[str, Any]]]:
    """Returns (system prompt, provider, messages in that provider's format)."""
    with closing(db()) as c:
        row = c.execute("SELECT system, provider FROM conversations WHERE id=?", (cid,)).fetchone()
        if not row:
            raise NotFound(cid)
        rows = c.execute("SELECT role, content FROM messages WHERE conv_id=? ORDER BY id", (cid,)).fetchall()
    msgs = []
    for r in rows:
        data = json.loads(r["content"])
        if isinstance(data, dict) and "__msg__" in data:
            msgs.append(data["__msg__"])
        else:  # rows written before the provider split held just Claude's content
            msgs.append({"role": r["role"], "content": data})
    return row["system"], row["provider"], msgs


def save_message(cid: str, message: dict[str, Any], display: str | None) -> None:
    now = time.time()
    with closing(db()) as c, c:
        c.execute(
            "INSERT INTO messages(conv_id, role, content, display, created) VALUES (?,?,?,?,?)",
            (cid, message["role"], json.dumps({"__msg__": message}), display, now),
        )
        c.execute("UPDATE conversations SET updated=? WHERE id=?", (now, cid))


def list_conversations() -> list[dict[str, Any]]:
    with closing(db()) as c:
        rows = c.execute(
            "SELECT id, title, source, provider, updated FROM conversations ORDER BY updated DESC LIMIT 200"
        ).fetchall()
    return [dict(r) for r in rows]


def conversation_display(cid: str) -> list[dict[str, Any]]:
    with closing(db()) as c:
        rows = c.execute(
            "SELECT role, display FROM messages WHERE conv_id=? AND display IS NOT NULL AND display!='' ORDER BY id",
            (cid,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_conversation(cid: str) -> None:
    with closing(db()) as c, c:
        c.execute("DELETE FROM messages WHERE conv_id=?", (cid,))
        c.execute("DELETE FROM conversations WHERE id=?", (cid,))


def recent_voice_conversations(since: float) -> list[str]:
    with closing(db()) as c:
        rows = c.execute(
            "SELECT id FROM conversations WHERE source='voice' AND updated>? ORDER BY updated DESC LIMIT 5", (since,)
        ).fetchall()
    return [r["id"] for r in rows]
