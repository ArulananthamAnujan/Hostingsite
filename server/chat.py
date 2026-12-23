"""Live chat between a visitor on the site and a person on the support desk.

A visitor starts a conversation and gets a private token for it. Support
staff sign in to the desk with the shared desk password (HOSTRAL_DESK_KEY,
typed on the server, never in the code) and answer. Both sides poll for new
messages. Every conversation is kept.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from typing import Any

MAX_TEXT = 2000


class ChatError(RuntimeError):
    pass


def _db():
    import orders
    conn = orders.db()
    conn.execute("""CREATE TABLE IF NOT EXISTS chat_threads (
        id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT UNIQUE, name TEXT, email TEXT,
        created REAL, last_at REAL, agent_seen INTEGER DEFAULT 0, state TEXT DEFAULT 'open')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS chat_msgs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id INTEGER, who TEXT, name TEXT, body TEXT, at REAL)""")
    return conn


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _clean(text: Any, limit: int) -> str:
    return " ".join(str(text or "").replace("\x00", "").split())[:limit] if limit < 200 else str(text or "").replace("\x00", "").strip()[:limit]


def start(name: Any, email: Any, text: Any) -> dict[str, Any]:
    name, email, text = _clean(name, 60), _clean(email, 120).lower(), _clean(text, MAX_TEXT)
    if not name:
        raise ChatError("Tell us your name so we know who we are talking to.")
    if not text:
        raise ChatError("Type your question first.")
    if email and ("@" not in email or "." not in email.split("@")[-1]):
        raise ChatError("That email address does not look right.")
    token, now = secrets.token_urlsafe(32), time.time()
    with _db() as conn:
        cur = conn.execute("INSERT INTO chat_threads (token_hash, name, email, created, last_at) VALUES (?,?,?,?,?)",
                           (_hash(token), name, email, now, now))
        conn.execute("INSERT INTO chat_msgs (thread_id, who, name, body, at) VALUES (?,?,?,?,?)",
                     (cur.lastrowid, "visitor", name, text, now))
        thread_id = cur.lastrowid
    return {"token": token, "thread": thread_id}


def _thread(token: Any) -> Any:
    with _db() as conn:
        row = conn.execute("SELECT * FROM chat_threads WHERE token_hash = ?", (_hash(str(token or "")),)).fetchone()
    if not row:
        raise ChatError("This conversation has ended. Start a new one.")
    return row


def _messages(thread_id: int, after: Any) -> list[dict[str, Any]]:
    try:
        after = int(after or 0)
    except (TypeError, ValueError):
        after = 0
    with _db() as conn:
        rows = conn.execute("SELECT id, who, name, body, at FROM chat_msgs WHERE thread_id = ? AND id > ? ORDER BY id LIMIT 200",
                            (thread_id, after)).fetchall()
    return [{"id": r["id"], "who": r["who"], "name": r["name"], "text": r["body"], "at": r["at"]} for r in rows]


def say(token: Any, text: Any) -> dict[str, Any]:
    row, text = _thread(token), _clean(text, MAX_TEXT)
    if not text:
        raise ChatError("Type a message first.")
    with _db() as conn:
        cur = conn.execute("INSERT INTO chat_msgs (thread_id, who, name, body, at) VALUES (?,?,?,?,?)",
                           (row["id"], "visitor", row["name"], text, time.time()))
        conn.execute("UPDATE chat_threads SET last_at = ?, agent_seen = 0, state = 'open' WHERE id = ?", (time.time(), row["id"]))
    return {"id": cur.lastrowid}


def poll(token: Any, after: Any) -> list[dict[str, Any]]:
    return _messages(_thread(token)["id"], after)


# ---------------------------------------------------------------- the desk

def desk_ok(key: Any) -> bool:
    want = os.environ.get("HOSTRAL_DESK_KEY", "")
    return bool(want) and len(want) >= 10 and hmac.compare_digest(str(key or ""), want)


def desk_threads() -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute("""SELECT t.*, (SELECT body FROM chat_msgs m WHERE m.thread_id = t.id ORDER BY m.id DESC LIMIT 1) AS last,
                                      (SELECT who FROM chat_msgs m WHERE m.thread_id = t.id ORDER BY m.id DESC LIMIT 1) AS last_who
                               FROM chat_threads t ORDER BY t.last_at DESC LIMIT 100""").fetchall()
    return [{"id": r["id"], "name": r["name"], "email": r["email"], "last": (r["last"] or "")[:120], "last_at": r["last_at"],
             "waiting": r["last_who"] == "visitor" and r["state"] == "open", "state": r["state"]} for r in rows]


def desk_read(thread_id: Any, after: Any) -> dict[str, Any]:
    with _db() as conn:
        row = conn.execute("SELECT * FROM chat_threads WHERE id = ?", (int(thread_id),)).fetchone()
        if not row:
            raise ChatError("No such conversation.")
        conn.execute("UPDATE chat_threads SET agent_seen = 1 WHERE id = ?", (row["id"],))
    return {"id": row["id"], "name": row["name"], "email": row["email"], "state": row["state"], "messages": _messages(row["id"], after)}


def desk_reply(thread_id: Any, agent: Any, text: Any) -> dict[str, Any]:
    text, agent = _clean(text, MAX_TEXT), _clean(agent, 40) or "Hostral support"
    if not text:
        raise ChatError("Type a reply first.")
    with _db() as conn:
        if not conn.execute("SELECT 1 FROM chat_threads WHERE id = ?", (int(thread_id),)).fetchone():
            raise ChatError("No such conversation.")
        cur = conn.execute("INSERT INTO chat_msgs (thread_id, who, name, body, at) VALUES (?,?,?,?,?)",
                           (int(thread_id), "agent", agent, text, time.time()))
        conn.execute("UPDATE chat_threads SET last_at = ? WHERE id = ?", (time.time(), int(thread_id)))
    return {"id": cur.lastrowid}


def desk_close(thread_id: Any) -> None:
    with _db() as conn:
        conn.execute("UPDATE chat_threads SET state = 'closed' WHERE id = ?", (int(thread_id),))
