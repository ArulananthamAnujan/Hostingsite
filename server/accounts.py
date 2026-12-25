"""Customer accounts: create account, sign in, sign out, forgot password.

An account is an email address and a password. The password is never
stored: only a salted scrypt hash of it is. The email address has to be
confirmed (by a link we send to it) before the account shows anything,
because the account lists every order placed with that address and nobody
should see a stranger's services by typing a stranger's email.

Asking for a reset or a new confirmation for an address we do not know
looks the same from outside as one we do, so the forms cannot be used to
find out who our customers are.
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

LINK_TTL = 60 * 60              # a confirm or reset link is good for an hour
SESSION_TTL = 7 * 24 * 60 * 60  # a sign-in lasts a week, or until Sign out
MAX_FAILS = 8                   # wrong passwords before a fifteen-minute pause
LOCK_FOR = 15 * 60
MIN_PASSWORD = 10

PAID_STATES = ("paid", "provisioning", "active", "partial", "suspended", "cancelled")
LIVE = ("active", "partial", "provisioning")          # finished services in these can be managed


class AccountError(Exception):
    pass


def _db():
    conn = order_pipeline.db()
    conn.execute("""CREATE TABLE IF NOT EXISTS account_users (
                        email TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                        pw_hash TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0,
                        fails INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0,
                        created REAL NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS account_links (
                        token_hash TEXT PRIMARY KEY, email TEXT NOT NULL,
                        purpose TEXT NOT NULL, expires REAL NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS account_sessions (
                        token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, expires REAL NOT NULL)""")
    return conn


def _hash(value: str) -> str:
    secret = os.environ.get("PROVISION_SECRET", "")
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def _password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$" + salt.hex() + "$" + digest.hex()


def _password_ok(password: str, stored: str) -> bool:
    try:
        _, salt, _ = stored.split("$")
        return hmac.compare_digest(_password_hash(password, bytes.fromhex(salt)), stored)
    except (ValueError, TypeError):
        return False


def _clean(email: Any) -> str:
    return str(email or "").strip().lower()[:200]


def _check_password(password: Any) -> str:
    password = str(password or "")
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Choose a password of at least {MIN_PASSWORD} characters.")
    if len(password) > 200:
        raise AccountError("That password is too long.")
    if password.lower() in ("password12", "1234567890", "qwertyuiop") or len(set(password)) < 4:
        raise AccountError("That password is too easy to guess. Choose another.")
    return password


def _site() -> str:
    return os.environ.get("HOSTRAL_SITE_URL", "https://hostral.com.au").rstrip("/")


def _link(email: str, purpose: str) -> str:
    token = secrets.token_urlsafe(32)
    with _db() as conn:
        conn.execute("DELETE FROM account_links WHERE expires < ? OR (email = ? AND purpose = ?)",
                     (time.time(), email, purpose))
        conn.execute("INSERT INTO account_links (token_hash, email, purpose, expires) VALUES (?,?,?,?)",
                     (_hash(token), email, purpose, time.time() + LINK_TTL))
    return f"{_site()}/?{purpose}={token}"


def _use_link(token: Any, purpose: str) -> str:
    with _db() as conn:
        row = conn.execute("SELECT email, expires FROM account_links WHERE token_hash = ? AND purpose = ?",
                           (_hash(str(token or "")), purpose)).fetchone()
        if not row or row["expires"] < time.time():
            raise AccountError("That link has expired or was already used. Ask for a new one.")
        conn.execute("DELETE FROM account_links WHERE token_hash = ?", (_hash(str(token or "")),))
    return row["email"]


def _session(email: str) -> str:
    token = secrets.token_urlsafe(32)
    with _db() as conn:
        conn.execute("DELETE FROM account_sessions WHERE expires < ?", (time.time(),))
        conn.execute("INSERT INTO account_sessions (token_hash, email, expires) VALUES (?,?,?)",
                     (_hash(token), email, time.time() + SESSION_TTL))
    return token


def _orders_for(email: str) -> list[dict[str, Any]]:
    with order_pipeline.db() as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE lower(email) = ? AND state IN (%s) ORDER BY created DESC"
            % ",".join("?" * len(PAID_STATES)), (email, *PAID_STATES)).fetchall()
    return [order_pipeline._row_to_order(r) for r in rows]


def _send_confirm(email: str, name: str) -> None:
    mailer.send(email, "Confirm your Hostral account",
                "\n".join([f"Hello {name or ''},".replace(" ,", ","), "",
                           "Confirm your email address to finish creating your Hostral account:", "",
                           f"  {_link(email, 'verify')}", "",
                           "The link works for one hour. If you did not create an account, ignore this email.",
                           "", "Hostral"]))


def register(email: Any, password: Any, name: Any = "") -> None:
    """Create the account and send the confirmation link. If the address
    already has an account, nothing changes and the owner is told so by
    email: the form answers the same either way."""
    email, name = _clean(email), str(name or "").strip()[:120]
    if "@" not in email or "." not in email.split("@")[-1] or any(c in email for c in " \r\n"):
        raise AccountError("Enter a valid email address.")
    password = _check_password(password)
    with _db() as conn:
        row = conn.execute("SELECT verified FROM account_users WHERE email = ?", (email,)).fetchone()
        if row and row["verified"]:
            mailer.send(email, "You already have a Hostral account",
                        "\n".join(["Hello,", "", "Someone tried to create a Hostral account with this address,",
                                   "but you already have one. Nothing has changed.", "",
                                   f"Sign in at {_site()} or use Forgot password there.", "", "Hostral"]))
            return
        conn.execute("INSERT OR REPLACE INTO account_users (email, name, pw_hash, verified, created) VALUES (?,?,?,0,?)",
                     (email, name, _password_hash(password), time.time()))
    _send_confirm(email, name)


def verify(token: Any) -> str:
    """The link in the confirmation email. Confirms the address and signs in."""
    email = _use_link(token, "verify")
    with _db() as conn:
        conn.execute("UPDATE account_users SET verified = 1 WHERE email = ?", (email,))
    return _session(email)


# ---------------------------------------------------------------- two-step sign-in
#
# An authenticator app on the customer's phone shows a six-digit code that
# changes every thirty seconds (the standard TOTP scheme). With two-step
# sign-in on, the password alone no longer opens the account.

class CodeNeeded(AccountError):
    pass


def totp_secret_active(conn: Any, email: str) -> bool:
    try:
        return bool(conn.execute("SELECT 1 FROM account_totp WHERE email = ? AND active = 1", (email,)).fetchone())
    except Exception:
        return False


def _totp_ready() -> None:
    with _db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS account_totp (email TEXT PRIMARY KEY, secret TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 0)")


def _totp_at(secret: str, step: int) -> str:
    import base64, hmac as _hmac, struct
    digest = _hmac.new(base64.b32decode(secret), struct.pack(">Q", step), "sha1").digest()
    at = digest[-1] & 15
    return "%06d" % ((struct.unpack(">I", digest[at:at + 4])[0] & 0x7FFFFFFF) % 1000000)


def _totp_ok(secret: str, code: Any) -> bool:
    import hmac as _hmac
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    now = int(time.time() // 30)
    return len(code) == 6 and any(_hmac.compare_digest(_totp_at(secret, now + d), code) for d in (-1, 0, 1))


def totp_state(email: str) -> bool:
    _totp_ready()
    with _db() as conn:
        row = conn.execute("SELECT active FROM account_totp WHERE email = ?", (email,)).fetchone()
    return bool(row and row["active"])


def totp_begin(email: str) -> dict[str, str]:
    """Make a new secret for the customer to add to their authenticator app.
    Nothing is switched on until they prove the app works with a code."""
    import base64
    from urllib.parse import quote
    _totp_ready()
    if totp_state(email):
        raise AccountError("Two-step sign-in is already on.")
    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    with _db() as conn:
        conn.execute("INSERT OR REPLACE INTO account_totp (email, secret, active) VALUES (?, ?, 0)", (email, secret))
    return {"secret": secret, "uri": f"otpauth://totp/Hostral:{quote(email)}?secret={secret}&issuer=Hostral"}


def totp_confirm(email: str, code: Any) -> None:
    _totp_ready()
    with _db() as conn:
        row = conn.execute("SELECT secret FROM account_totp WHERE email = ?", (email,)).fetchone()
    if not row or not _totp_ok(row["secret"], code):
        raise AccountError("That code is not right. Check the time on your phone and try the newest code.")
    with _db() as conn:
        conn.execute("UPDATE account_totp SET active = 1 WHERE email = ?", (email,))
    mailer.send(email, "Two-step sign-in is now on for your Hostral account",
                "\n".join(["Hello,", "", "Two-step sign-in was just switched on for your Hostral account.",
                           "From now on you need a code from your authenticator app as well as your password.", "",
                           "If this was not you, reply to this email straight away.", "", "Hostral"]))


def totp_staff_off(email: Any, agent: Any = "") -> None:
    """Support switches two-step sign-in off for a customer who has lost their
    phone, after checking who they are. Every session ends and the customer is
    told, so a change they did not ask for cannot pass unnoticed."""
    _totp_ready()
    email = str(email or "").strip().lower()
    with _db() as conn:
        row = conn.execute("SELECT 1 FROM account_totp WHERE email = ? AND active = 1", (email,)).fetchone()
        if not row:
            raise AccountError("That account does not have two-step sign-in switched on.")
        conn.execute("DELETE FROM account_totp WHERE email = ?", (email,))
        conn.execute("DELETE FROM account_sessions WHERE email = ?", (email,))
    import logging
    logging.getLogger("hostral").warning("two-step switched off by support (%s) for %s", str(agent or "staff")[:40], email)
    mailer.send(email, "Two-step sign-in was switched off on your Hostral account",
                "Our support team switched off two-step sign-in on your Hostral account because you told us "
                "you could no longer use your authenticator app.\n\nYou have been signed out everywhere. Sign in "
                "with your password, then set two-step sign-in up again under Settings.\n\n"
                "If you did not ask for this, reply to this email straight away and change your password.\n")


def totp_off(email: str, password: Any) -> None:
    _totp_ready()
    with _db() as conn:
        row = conn.execute("SELECT pw_hash FROM account_users WHERE email = ?", (email,)).fetchone()
    if not row or not _password_ok(str(password or ""), row["pw_hash"]):
        raise AccountError("Your password is not right.")
    with _db() as conn:
        conn.execute("DELETE FROM account_totp WHERE email = ?", (email,))
    mailer.send(email, "Two-step sign-in was switched off on your Hostral account",
                "\n".join(["Hello,", "", "Two-step sign-in was just switched off for your Hostral account.", "",
                           "If this was not you, change your password now and reply to this email.", "", "Hostral"]))


def sign_in(email: Any, password: Any, code: Any = None) -> str:
    email = _clean(email)
    wrong = AccountError("That email address or password is not right.")
    # Decide inside the transaction, raise outside it: raising inside would
    # roll back the count of wrong attempts and the lock would never engage.
    problem: AccountError | None = None
    resend_to: str | None = None
    with _db() as conn:
        row = conn.execute("SELECT * FROM account_users WHERE email = ?", (email,)).fetchone()
        if not row:
            _password_hash(str(password or ""))      # spend the same time either way
            problem = wrong
        elif row["locked_until"] > time.time():
            problem = AccountError("Too many wrong passwords. Try again in fifteen minutes, or use Forgot password.")
        elif not _password_ok(str(password or ""), row["pw_hash"]):
            fails = row["fails"] + 1
            locked = fails >= MAX_FAILS
            conn.execute("UPDATE account_users SET fails = ?, locked_until = ? WHERE email = ?",
                         (0 if locked else fails, time.time() + LOCK_FOR if locked else 0, email))
            problem = wrong
        else:
            if not totp_secret_active(conn, email):
                conn.execute("UPDATE account_users SET fails = 0, locked_until = 0 WHERE email = ?", (email,))
            if not row["verified"]:
                resend_to = row["name"] or ""
                problem = AccountError("Confirm your email address first. We have just sent you a new link.")
    if resend_to is not None:
        _send_confirm(email, resend_to)
    if problem:
        raise problem
    _totp_ready()
    with _db() as conn:
        second = conn.execute("SELECT secret FROM account_totp WHERE email = ? AND active = 1", (email,)).fetchone()
    if second:
        if not str(code or "").strip():
            raise CodeNeeded("Enter the code from your authenticator app.")
        if not _totp_ok(second["secret"], code):
            with _db() as conn:          # wrong codes count toward the same lock as wrong passwords
                row = conn.execute("SELECT fails FROM account_users WHERE email = ?", (email,)).fetchone()
                fails = (row["fails"] if row else 0) + 1
                locked = fails >= MAX_FAILS
                conn.execute("UPDATE account_users SET fails = ?, locked_until = ? WHERE email = ?",
                             (0 if locked else fails, time.time() + LOCK_FOR if locked else 0, email))
            raise CodeNeeded("That code is not right. Use the newest code from your app.")
    return _session(email)


def forgot(email: Any) -> None:
    """Send a reset link if the address has an account. Silent otherwise."""
    email = _clean(email)
    with _db() as conn:
        row = conn.execute("SELECT email FROM account_users WHERE email = ?", (email,)).fetchone()
    if not row:
        return
    mailer.send(email, "Reset your Hostral password",
                "\n".join(["Hello,", "", "Choose a new password for your Hostral account:", "",
                           f"  {_link(email, 'reset')}", "",
                           "The link works for one hour. If you did not ask for this, ignore this email;",
                           "your password has not changed.", "", "Hostral"]))


def reset(token: Any, password: Any) -> str:
    """Set a new password from the emailed link. Every other sign-in on the
    account is ended, and clicking the link also confirms the address."""
    password = _check_password(password)
    email = _use_link(token, "reset")
    with _db() as conn:
        conn.execute("UPDATE account_users SET pw_hash = ?, verified = 1, fails = 0, locked_until = 0 WHERE email = ?",
                     (_password_hash(password), email))
        conn.execute("DELETE FROM account_sessions WHERE email = ?", (email,))
    return _session(email)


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


def profile(email: str) -> dict[str, Any]:
    with _db() as conn:
        row = conn.execute("SELECT name FROM account_users WHERE email = ?", (email,)).fetchone()
    return {"email": email, "name": row["name"] if row else ""}


def rename(email: str, name: Any) -> str:
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise AccountError("Enter your name.")
    with _db() as conn:
        conn.execute("UPDATE account_users SET name = ? WHERE email = ?", (name, email))
    return name


def prove(email: str, password: Any) -> None:
    """Asks for the account password once more before something that cannot be
    taken back. Wrong answers count towards the same lock as at sign-in."""
    with _db() as conn:
        row = conn.execute("SELECT pw_hash, fails, locked_until FROM account_users WHERE email = ?", (email,)).fetchone()
        right = bool(row) and row["locked_until"] <= time.time() and _password_ok(str(password or ""), row["pw_hash"])
        if row and not right and row["locked_until"] <= time.time():
            fails = row["fails"] + 1
            conn.execute("UPDATE account_users SET fails = ?, locked_until = ? WHERE email = ?",
                         (0 if fails >= MAX_FAILS else fails, time.time() + LOCK_FOR if fails >= MAX_FAILS else 0, email))
    if not right:
        raise AccountError("Too many wrong passwords. Try again in fifteen minutes." if row and row["locked_until"] > time.time() else "Your password is not right.")


def change_password(email: str, token: Any, current: Any, new: Any) -> None:
    """Change the password from inside the account. The current password is
    asked for again, and every other device is signed out; this one stays."""
    new = _check_password(new)
    with _db() as conn:
        row = conn.execute("SELECT pw_hash FROM account_users WHERE email = ?", (email,)).fetchone()
    if not row or not _password_ok(str(current or ""), row["pw_hash"]):
        raise AccountError("Your current password is not right.")
    if str(current) == new:
        raise AccountError("Choose a password different from your current one.")
    with _db() as conn:
        conn.execute("UPDATE account_users SET pw_hash = ?, fails = 0, locked_until = 0 WHERE email = ?",
                     (_password_hash(new), email))
        conn.execute("DELETE FROM account_sessions WHERE email = ? AND token_hash != ?",
                     (email, _hash(str(token or ""))))
    mailer.send(email, "Your Hostral password was changed",
                "\n".join(["Hello,", "", "The password on your Hostral account was just changed.", "",
                           "If that was you, there is nothing to do. If it was not, reset it now at",
                           f"{_site()} (Sign in, then Forgot password) and reply to this email.", "", "Hostral"]))


ORDER_WORDS = {"active": "Paid", "paid": "Paid", "suspended": "Payment overdue", "cancelled": "Cancelled",
               "partial": "Paid", "fulfilled": "Paid"}


def _day(utc: Any) -> str:
    """The Sydney date of a moment stored in UTC. Until eleven in the morning
    the two differ, and an order placed today would say yesterday."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    try:
        at = datetime.strptime(str(utc or "")[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return str(utc or "")[:10]
    return at.astimezone(ZoneInfo("Australia/Sydney")).strftime("%Y-%m-%d")


def orders(email: str) -> list[dict[str, Any]]:
    """What this customer has bought, newest first, for the billing page."""
    out = []
    for o in _orders_for(email):
        cycles = {l.get("renews") for l in o["lines"]}
        out.append({
            "id": o["id"], "date": _day(o.get("created")), "total": o.get("total"),
            "status": ORDER_WORDS.get(o["state"], "Paid"),
            "items": [l.get("name") or "" for l in o["lines"]],
            "billing": "monthly" if "month" in cycles else ("yearly" if "year" in cycles else "one-off"),
        })
    return out


def invoices(email: str, stripe: Any) -> list[dict[str, Any]]:
    """Every invoice on this customer's subscriptions, newest first."""
    out, seen = [], set()
    with order_pipeline.db() as conn:
        rows = conn.execute("SELECT id, payment_ref FROM orders WHERE lower(email) = ? AND payment_ref LIKE 'sub_%'", (email,)).fetchall()
    for row in rows:
        if row["payment_ref"] in seen:
            continue
        seen.add(row["payment_ref"])
        for inv in stripe.invoices(row["payment_ref"]):
            out.append(dict(inv, order_id=row["id"]))
    return sorted(out, key=lambda i: i.get("date") or 0, reverse=True)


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
        for line_no, line in enumerate(order["lines"]):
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
            moved = ""
            if kind == "transfer" and result.get("state") == "done" and order["state"] in LIVE:
                import names
                moved = names.move_state(order["id"], line_no)
                status = {"here": "Active", "refused": "Move refused"}.get(moved, "On its way to us")
            cert = None
            if (result.get("detail") or {}).get("cert_id") and result.get("state") == "done":
                import certs
                d = result["detail"]
                cert = {"id": d["cert_id"], "issued": certs.state_of(d["cert_id"]) == "issued"}
                domain = d.get("common_name") or domain
                if not cert["issued"] and order["state"] in LIVE:
                    status = "Waiting for your domain check"
            if (result.get("detail") or {}).get("server_id"):
                domain = (result["detail"].get("hostname") or "") + (" \u00b7 " + result["detail"]["ip"] if result["detail"].get("ip") else "")
            team = (result.get("detail") or {}) if kind == "storage" else {}
            if kind == "storage" and result.get("state") == "done" and order["state"] not in ("suspended", "cancelled"):
                links.append({"label": "Open Drive", "url": team.get("url") or ""})
            out.append({
                "line": line_no,
                "manage": ("hosting" if kind == "hosting" else "mailbox" if (kind == "item" and line.get("address")) else "domain" if kind == "domain" or moved == "here" else None)
                          if (result.get("state") == "done" and order["state"] in LIVE) else None,
                "cert": cert,
                "team": bool(team.get("group")) and order["state"] in LIVE,
                "order_id": order["id"], "name": line.get("name"), "type": kind, "domain": domain,
                "status": status, "price": line.get("price"),
                "renews": {"month": "monthly", "year": "yearly"}.get(line.get("renews"), "one-off"),
                "since": _day(order.get("created")), "links": links,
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


MAX_TEAM = 100


def _team_for(email: str, order_id: Any) -> dict[str, Any]:
    """The Drive team on one of this customer's own orders. Only the person
    who bought it manages it: the order's email is the team's admin."""
    for order in _orders_for(email):
        if order["id"] == str(order_id or ""):
            for r in order.get("results", []):
                d = r.get("detail") or {}
                if r.get("type") == "storage" and r.get("state") == "done" and d.get("group"):
                    if order["state"] not in LIVE:
                        raise AccountError("This team is suspended. Bring the account up to date to manage it.")
                    return d
    raise AccountError("That is not one of your Drive teams.")


def team(email: str, order_id: Any) -> dict[str, Any]:
    from drive import Drive, DriveError
    t = _team_for(email, order_id)
    try:
        members = Drive.from_env().team_members(t["group"])
    except DriveError as exc:
        raise AccountError("We could not read your team just now. Try again shortly.") from exc
    try:
        used_gb = Drive.from_env().team_used_gb(int(t.get("folder_id") or 0))
    except (DriveError, ValueError, TypeError):
        used_gb = None            # the page still works without the usage figure
    return {"folder": t.get("folder"), "quota_gb": t.get("quota_gb"), "url": t.get("url"), "used_gb": used_gb,
            "admin": t.get("admin"), "members": [{"login": m, "admin": m == t.get("admin")} for m in members]}


def team_add(email: str, order_id: Any, member_email: Any) -> dict[str, Any]:
    from drive import Drive, DriveError
    t = _team_for(email, order_id)
    member = _clean(member_email)
    if "@" not in member or "." not in member.split("@")[-1] or any(c in member for c in " \r\n"):
        raise AccountError("Enter the email address of the person to add.")
    drive = Drive.from_env()
    try:
        if len(drive.team_members(t["group"])) >= MAX_TEAM:
            raise AccountError(f"A team holds up to {MAX_TEAM} people. Contact us for more.")
        added = drive.add_member(t["group"], member)
    except DriveError as exc:
        raise AccountError("We could not add that person just now. Try again shortly.") from exc
    return {"login": added["login"], "invited": added["invited"]}


def team_remove(email: str, order_id: Any, login: Any) -> None:
    from drive import Drive, DriveError
    t = _team_for(email, order_id)
    login = str(login or "")
    if login == t.get("admin"):
        raise AccountError("You are the team's admin and cannot remove yourself. Contact us to hand the team over.")
    drive = Drive.from_env()
    try:
        if login not in drive.team_members(t["group"]):
            raise AccountError("That person is not in your team.")
        drive.remove_member(t["group"], login)
    except DriveError as exc:
        raise AccountError("We could not remove that person just now. Try again shortly.") from exc
