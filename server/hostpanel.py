"""The customer's own hosting dashboard: usage, mailboxes and the free
certificate, shown and changed inside their Hostral account.

Everything here is done through the hosting account's control panel, opened
with the supplier's one-time sign-in link, so the customer never has to learn
the control panel for everyday jobs. Passwords pass straight through to the
hosting and are stored nowhere.
"""
from __future__ import annotations

import re
import time
from typing import Any

import manage
import sites
from manage import ManageError

TOOLS = {  # a tool name the page may ask for -> where it lives in the panel
    "files": "/frontend/jupiter/filemanager/index.html",
    "wordpress": "/frontend/jupiter/softaculous/index.live.php?act=software&soft=26",
    "apps": "/frontend/jupiter/softaculous/index.live.php",
    "databases": "/frontend/jupiter/sql/index.html",
    "backups": "/frontend/jupiter/backup/index.html",
    "php": "/frontend/jupiter/lveversion/php_selector.live.pl",
    "domains": "/frontend/jupiter/domains/index.html",
    "email": "/frontend/jupiter/email_accounts/index.html",
}

_PRETEND: dict[str, dict[str, Any]] = {}


class _Pretend:
    """Stands in for a real hosting account in dry runs and tests."""

    def __init__(self, key: str) -> None:
        self.s = _PRETEND.setdefault(key, {"boxes": {}, "ssl": False})

    def uapi(self, module: str, function: str, **f: str) -> dict[str, Any]:
        s = self.s
        if (module, function) == ("Quota", "get_quota_info"):
            return {"status": 1, "data": {"megabytes_used": "12.40", "megabyte_limit": "5120.00"}}
        if (module, function) == ("Email", "list_pops_with_disk"):
            return {"status": 1, "data": [{"email": k, "humandiskused": "0 bytes"} for k in sorted(s["boxes"])]}
        if (module, function) == ("Email", "add_pop"):
            addr = f"{f['email']}@{f['domain']}"
            if addr in s["boxes"]:
                return {"status": 0, "errors": [f"The account {addr} already exists."]}
            s["boxes"][addr] = True
            return {"status": 1}
        if (module, function) == ("Email", "delete_pop"):
            s["boxes"].pop(f"{f['email']}@{f['domain']}", None)
            return {"status": 1}
        if (module, function) == ("Email", "passwd_pop"):
            return {"status": 1}
        if (module, function) == ("SSL", "installed_hosts"):
            return {"status": 1, "data": [{"certificate": {"is_self_signed": 0 if s["ssl"] else 1,
                                                           "not_after": int(time.time()) + 80 * 86400}}]}
        if (module, function) == ("SSL", "start_autossl_check"):
            s["ssl"] = True
            return {"status": 1}
        if (module, function) == ("SSL", "is_autossl_check_in_progress"):
            return {"status": 1, "data": 0}
        return {"status": 1}


def _open(email: str, order_id: Any, line_no: Any, synergy: Any) -> tuple[Any, str]:
    order, line, _ = manage._find(email, order_id, line_no)
    if line.get("type") != "hosting":
        raise ManageError("That is not available for this service.")
    domain = str(line.get("domain") or "")
    if getattr(synergy, "dry_run", False):
        return _Pretend(f"{order['id']}/{line_no}"), domain
    return sites.Panel(manage.panel_link(email, order_id, line_no, synergy)), domain


def _said(reply: dict[str, Any], doing: str) -> None:
    if reply.get("status"):
        return
    errors = reply.get("errors") or []
    text = str(errors[0] if errors else "")[:200]
    # The panel's own words are usually plain enough ("already exists",
    # "password is too weak"); anything odd gets ours instead.
    if text and len(text) < 160 and "cpanel" not in text.lower() and "/" not in text:
        raise ManageError(text.rstrip(".") + ".")
    raise ManageError(f"We could not {doing}. Try again, or send us a message from Support.")


def _ssl(panel: Any) -> dict[str, Any]:
    try:
        hosts = panel.uapi("SSL", "installed_hosts").get("data") or []
        busy = bool(int(panel.uapi("SSL", "is_autossl_check_in_progress").get("data") or 0))
    except (ManageError, TypeError, ValueError):
        return {"state": "unknown"}
    good, until = False, 0
    for h in hosts if isinstance(hosts, list) else []:
        cert = (h or {}).get("certificate") or {}
        try:
            end = int(cert.get("not_after") or 0)
        except (TypeError, ValueError):
            end = 0
        if not int(cert.get("is_self_signed") or 0) and end > time.time():
            good, until = True, max(until, end)
    if good:
        return {"state": "on", "until": time.strftime("%Y-%m-%d", time.gmtime(until))}
    return {"state": "working" if busy else "off"}


def view(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    quota = panel.uapi("Quota", "get_quota_info").get("data") or {}
    boxes = panel.uapi("Email", "list_pops_with_disk").get("data") or []

    def mb(key: str) -> float:
        try:
            return round(float(quota.get(key) or 0), 1)
        except (TypeError, ValueError):
            return 0.0
    return {"domain": domain,
            "disk": {"used_mb": mb("megabytes_used"), "limit_mb": mb("megabyte_limit")},
            "mailboxes": [{"address": str(b.get("email") or ""), "used": str(b.get("humandiskused") or "")}
                          for b in boxes if isinstance(b, dict) and "@" in str(b.get("email") or "")],
            "ssl": _ssl(panel)}


def _box(b: dict[str, Any], domain: str, need_password: bool) -> tuple[str, str]:
    local = str(b.get("name") or "").strip().lower().split("@")[0]
    if not re.fullmatch(r"[a-z0-9]([a-z0-9._-]{0,62}[a-z0-9])?", local):
        raise ManageError("Use letters, numbers, dots or dashes for the name before the @.")
    password = str(b.get("password") or "")
    if need_password and (len(password) < 10 or len(password) > 128):
        raise ManageError("Choose a password of at least 10 characters.")
    return local, password


def mailbox_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, str]:
    panel, domain = _open(email, order_id, line_no, synergy)
    local, password = _box(b, domain, True)
    _said(panel.uapi("Email", "add_pop", email=local, domain=domain, password=password, quota="0"),
          "create that mailbox")
    return {"address": f"{local}@{domain}"}


def mailbox_password(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> None:
    panel, domain = _open(email, order_id, line_no, synergy)
    local, password = _box(b, domain, True)
    _said(panel.uapi("Email", "passwd_pop", email=local, domain=domain, password=password),
          "change that password")


def mailbox_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> None:
    """Only ever at the customer's own request, from their own account."""
    panel, domain = _open(email, order_id, line_no, synergy)
    local, _ = _box(b, domain, False)
    _said(panel.uapi("Email", "delete_pop", email=local, domain=domain), "remove that mailbox")


def ssl_start(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    _said(panel.uapi("SSL", "start_autossl_check"), "start your certificate")
    return {"state": "working"}


def tool_link(email: str, order_id: Any, line_no: Any, tool: Any, synergy: Any) -> str:
    """The sign-in link, landing on one tool rather than the panel's front page."""
    url = manage.panel_link(email, order_id, line_no, synergy)
    path = TOOLS.get(str(tool or ""))
    if path and "session=" in url and "goto_uri=" not in url:
        from urllib.parse import quote
        url += ("&" if "?" in url else "?") + "goto_uri=" + quote(path, safe="")
    return url
