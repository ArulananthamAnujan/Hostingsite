"""Customer sign-in and the "My account" view.

No passwords. A customer proves the email address is theirs by typing a
six-digit code we send to it, which is what the billing portal does too.
There is nothing to leak in a breach and nothing for a customer to forget.

Only people who have paid for something can sign in. Asking for a code
for an address we do not know looks exactly the same from outside, so the
form cannot be used to find out who our customers are.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

import mailer
import orders as order_pipeline

CODE_TTL = 10 * 60          # a code is good for ten minutes
SESSION_TTL = 12 * 60 * 60  # a sign-in lasts twelve hours
MAX_TRIES = 5

PAID_STATES = ("paid", "provisioning", "active", "partial", "suspended", "cancelled")


class AccountError(Exception):
    pass


def _db():
    conn = order_pipeline.db()
    conn.execute("""CREATE TABLE IF NOT EXISTS account_codes (
                        email TEXT PRIMARY KEY, code_hash TEXT NOT NULL,
                        expires REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS account_sessions (
                        token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, expires REAL NOT NULL)""")
    return conn


def _hash(value: str) -> str:
    secret = os.environ.get("PROVISION_SECRET", "")
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def _clean(email: Any) -> str:
    return str(email or "").strip().lower()[:200]


def _orders_for(email: str) -> list[dict[str, Any]]:
    with order_pipeline.db() as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE lower(email) = ? AND state IN (%s) ORDER BY created DESC"
            % ",".join("?" * len(PAID_STATES)), (email, *PAID_STATES)).fetchall()
    return [order_pipeline._row_to_order(r) for r in rows]


def send_code(email: Any) -> None:
    """Email a sign-in code, if this address has an order. Silent otherwise."""
    email = _clean(email)
    if "@" not in email or not _orders_for(email):
        return
    code = f"{secrets.randbelow(1_000_000):06d}"
    with _db() as conn:
        conn.execute("INSERT OR REPLACE INTO account_codes (email, code_hash, expires, tries) VALUES (?,?,?,0)",
                     (email, _hash(email + ":" + code), time.time() + CODE_TTL))
    mailer.send(email, f"Your Hostral sign-in code: {code}",
                "\n".join(["Hello,", "", f"Your sign-in code is:  {code}", "",
                           "It works for ten minutes. If you did not ask for it, ignore this email;",
                           "nobody can sign in without it.", "", "Hostral"]))


def sign_in(email: Any, code: Any) -> str:
    email, code = _clean(email), "".join(c for c in str(code or "") if c.isdigit())
    with _db() as conn:
        row = conn.execute("SELECT * FROM account_codes WHERE email = ?", (email,)).fetchone()
        if not row or row["expires"] < time.time() or row["tries"] >= MAX_TRIES:
            raise AccountError("That code has expired. Ask for a new one.")
        if not hmac.compare_digest(row["code_hash"], _hash(email + ":" + code)):
            conn.execute("UPDATE account_codes SET tries = tries + 1 WHERE email = ?", (email,))
            raise AccountError("That code is not right. Check the email and try again.")
        conn.execute("DELETE FROM account_codes WHERE email = ?", (email,))
        token = secrets.token_urlsafe(32)
        conn.execute("DELETE FROM account_sessions WHERE expires < ?", (time.time(),))
        conn.execute("INSERT INTO account_sessions (token_hash, email, expires) VALUES (?,?,?)",
                     (_hash(token), email, time.time() + SESSION_TTL))
    return token


def who(token: Any) -> str:
    token = str(token or "")
    if not token:
        raise AccountError("Please sign in.")
    with _db() as conn:
        row = conn.execute("SELECT email, expires FROM account_sessions WHERE token_hash = ?",
                           (_hash(token),)).fetchone()
    if not row or row["expires"] < time.time():
        raise AccountError("Your sign-in has ended. Please sign in again.")
    return row["email"]


def sign_out(token: Any) -> None:
    with _db() as conn:
        conn.execute("DELETE FROM account_sessions WHERE token_hash = ?", (_hash(str(token or "")),))


WORDS = {"done": "Active", "failed": "Being set up by our team", "pending": "Being set up"}


def services(email: str) -> list[dict[str, Any]]:
    """Everything this customer has bought, in words they would use. Nothing
    about suppliers, costs or internal errors leaves this function."""
    out = []
    for order in _orders_for(email):
        built = {r.get("name"): r for r in order.get("results", [])}
        for line in order["lines"]:
            result = built.get(line.get("name"), {})
            status = WORDS.get(result.get("state", "pending"), "Being set up")
            if order["state"] == "suspended":
                status = "Suspended: payment overdue"
            elif order["state"] == "cancelled":
                status = "Cancelled"
            kind, domain = line["type"], line.get("address") or line.get("domain") or ""
            links = []
            if kind == "hosting" and result.get("state") == "done" and order["state"] not in ("suspended", "cancelled"):
                links.append({"label": "Open control panel", "url": f"https://{domain}/cpanel"})
                links.append({"label": "Open webmail", "url": f"https://{domain}/webmail"})
            if kind == "item" and str(line.get("item_id", "")).startswith("mail-") and result.get("state") == "done":
                links.append({"label": "Open webmail", "url": "https://ax.email"})
            out.append({
                "order_id": order["id"], "name": line.get("name"), "type": kind, "domain": domain,
                "status": status, "price": line.get("price"),
                "renews": {"month": "monthly", "year": "yearly"}.get(line.get("renews"), "one-off"),
                "since": str(order.get("created") or "")[:10], "links": links,
                "can_change_plan": kind == "hosting" and order["state"] == "active",
            })
    return out


def request_change(email: str, order_id: Any, message: Any) -> None:
    """A plan change, a cancellation question, anything: it reaches a person
    with the customer's order attached, and replying goes to the customer."""
    mine = {o["id"]: o for o in _orders_for(email)}
    order = mine.get(str(order_id or ""))
    text = str(message or "").strip()[:4000]
    if not text:
        raise AccountError("Tell us what you would like changed.")
    lines = ", ".join(l.get("name", "") for l in order["lines"]) if order else "(no order chosen)"
    mailer.owner_notice(
        f"Account request from {email}",
        f"Customer: {email}\nOrder:    {order['id'] if order else '-'}\nServices: {lines}\n\n{text}",
        reply_to=email)
