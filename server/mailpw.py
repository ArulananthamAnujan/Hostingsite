"""Changing a mailbox password from inside Hostral Mail.

The webmail's password page posts the address, the current password and the
new one here. Knowing the current password is the proof of ownership: we sign
in to the mail platform with it before anything is changed. Nothing is stored
and nothing is logged; the new password goes straight to the supplier.
"""
from __future__ import annotations

import imaplib
import os
import re
import time
from typing import Any, Callable

MAIL_HOST = os.environ.get("HOSTRAL_MAIL_HOST", "ax.email")
_ADDRESS = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,63}@[a-z0-9][a-z0-9.-]{1,252}\.[a-z]{2,}$")


class MailPwError(Exception):
    """A reason the person can act on. Never contains a password."""


def signs_in(address: str, password: str, host: str = MAIL_HOST) -> bool:
    """True when the server that holds this mailbox accepts the password."""
    try:
        box = imaplib.IMAP4_SSL(host, 993, timeout=20)
    except OSError as exc:
        raise MailPwError("The mail service did not answer. Try again in a minute.") from exc
    try:
        box.login(address, password)
    except imaplib.IMAP4.error:
        return False
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return True


def _hoid(address: str, synergy: Any) -> str:
    rows = synergy.call("listHosting").get("hoidList") or []
    if isinstance(rows, dict):
        rows = [rows]
    for row in rows:
        if isinstance(row, dict) and str(row.get("email", "")).strip().lower() == address and row.get("hoid"):
            return str(row["hoid"])
    raise MailPwError("We could not find that mailbox. Contact support@hostral.com.au.")


def change(address: Any, current: Any, new: Any, synergy: Any,
           check: Callable[[str, str], bool] = signs_in, wait: float = 3.0,
           home: Callable[[str], Any] | None = None) -> None:
    """home(address) names the server and the way to set the password when the
    mailbox came with a website; otherwise it is on the mail platform."""
    address = str(address or "").strip().lower()
    current, new = str(current or ""), str(new or "")
    if not _ADDRESS.match(address):
        raise MailPwError("That is not a full email address.")
    if len(new) < 10:
        raise MailPwError("Choose a new password of at least 10 characters.")
    if len(new) > 72 or new != new.strip() or any(ord(c) < 32 or ord(c) == 127 for c in new):
        raise MailPwError("Use up to 72 characters, with no spaces at the start or end.")
    if new == current:
        raise MailPwError("The new password is the same as the current one.")
    if address.split("@")[0] in new.lower():
        raise MailPwError("Do not put your email name in the password.")
    where = home(address) if home else None
    if where:
        server, setter = where
        plain = check
        check = (lambda a, p: signs_in(a, p, server)) if plain is signs_in else plain
    if not check(address, current):
        raise MailPwError("The current password is not right.")
    if where:
        try:
            setter(new)
        except Exception as exc:
            text = str(exc) if type(exc).__name__ == "ManageError" and len(str(exc)) < 160 else ""
            raise MailPwError(text or "The password could not be changed just now. Your current one still works.") from exc
        return
    if callable(synergy):          # made only once the request has passed every check above
        synergy = synergy()
    hoid = _hoid(address, synergy)
    try:
        synergy.call("hostingChangePassword", identifier=hoid, hoid=hoid, newPassword=new)
    except Exception as exc:
        raise MailPwError("The password could not be changed just now. Your current one still works.") from exc
    # Say "done" only once the mail platform accepts the new password.
    for _ in range(5):
        if check(address, new):
            return
        time.sleep(wait)
    raise MailPwError("The change was sent but has not taken effect yet. Try signing in with the new password in a few minutes.")
