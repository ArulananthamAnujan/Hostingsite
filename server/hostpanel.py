"""The customer's own hosting dashboard: usage, mailboxes and the free
certificate, shown and changed inside their Hostral account.

Everything here is done through the hosting account's control panel, opened
with the supplier's one-time sign-in link, so the customer never has to learn
the control panel for everyday jobs. Passwords pass straight through to the
hosting and are stored nowhere.
"""
from __future__ import annotations

import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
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
_SESSIONS: dict[str, tuple[float, Any]] = {}
_RETRIED: dict[str, float] = {}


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
        if (module, function) == ("Fileman", "list_files"):
            d = f.get("dir", "public_html")
            out = []
            for path, body in sorted(s.setdefault("files", {"public_html/index.html": "<h1>Hello</h1>"}).items()):
                if posixpath.dirname(path) == d:
                    isdir = body is None
                    out.append({"file": posixpath.basename(path), "type": "dir" if isdir else "file",
                                "size": 4096 if isdir else len(body), "mtime": int(time.time()), "humansize": "1 KB"})
            return {"status": 1, "data": out}
        if (module, function) == ("Fileman", "get_file_content"):
            body = s.setdefault("files", {}).get(f"{f['dir']}/{f['file']}")
            return {"status": 1, "data": {"content": body}} if isinstance(body, str) else {"status": 0, "errors": ["not found"]}
        if (module, function) == ("Fileman", "save_file_content"):
            s.setdefault("files", {})[f"{f['dir']}/{f['file']}"] = f.get("content", "")
            return {"status": 1}
        if (module, function) == ("Stats", "get_bandwidth"):
            return {"status": 1, "data": [{"protocol": "http", "bytes": 52428800}]}
        if (module, function) == ("Stats", "get_site_errors"):
            return {"status": 1, "data": [{"entry": "2026-12-25 10:00:00 [error] File does not exist: /home/demo/public_html/favicon.ico"}]}
        return {"status": 1}

    def api2(self, user: str, module: str, function: str, **f: str) -> list[dict[str, Any]]:
        s = self.s
        jobs = s.setdefault("cron", [])
        if (module, function) == ("Cron", "listcron"):
            return [dict(j, count=i + 1) for i, j in enumerate(jobs)] + [{"count": len(jobs) + 1}]
        if (module, function) == ("Cron", "add_line"):
            jobs.append({k: f.get(k, "*") for k in ("minute", "hour", "day", "month", "weekday", "command")})
            return [{"status": 1}]
        if (module, function) == ("Cron", "remove_line"):
            i = int(f.get("line", "0")) - 1
            if 0 <= i < len(jobs):
                jobs.pop(i)
            return [{"status": 1}]
        if (module, function) == ("Fileman", "mkdir"):
            s.setdefault("files", {})[re.sub(r"^/home/[^/]+/", "", f"{f['path']}/{f['name']}")] = None
            return [{"result": 1}]
        if (module, function) == ("Fileman", "fileop"):
            s.setdefault("files", {}).pop(re.sub(r"^/home/[^/]+/", "", f.get("sourcefiles", "")), None)
            return [{"result": 1}]
        return []

    def upload(self, folder: str, name: str, body: bytes) -> dict[str, Any]:
        self.s.setdefault("files", {})[f"{folder}/{name}"] = body.decode("utf-8", "replace")
        return {"status": 1}

    def fetch(self, full_path: str, limit: int) -> bytes:
        return str(self.s.setdefault("files", {}).get(re.sub(r"^/home/[^/]+/", "", full_path), "")).encode()


def _open(email: str, order_id: Any, line_no: Any, synergy: Any) -> tuple[Any, str]:
    order, line, _ = manage._find(email, order_id, line_no)
    if line.get("type") != "hosting":
        raise ManageError("That is not available for this service.")
    domain = str(line.get("domain") or "")
    if getattr(synergy, "dry_run", False):
        return _Pretend(f"{order['id']}/{line_no}"), domain
    # Opening a session takes two round trips to the supplier, so one is kept
    # for a few minutes and reused; each tab of the page would otherwise wait.
    key = f"{order['id']}/{line_no}"
    kept = _SESSIONS.get(key)
    if kept and kept[0] > time.time():
        return kept[1], domain
    panel = sites.Panel(manage.panel_link(email, order_id, line_no, synergy))
    if len(_SESSIONS) > 200:
        _SESSIONS.clear()
    _SESSIONS[key] = (time.time() + 300, panel)
    return panel, domain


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
    ssl = _ssl(panel)
    # A brand-new address is often not visible to the hosting server for its
    # first hour, so the first certificate request can fail. Ask again, at
    # most every half hour, whenever the owner looks and it is still off.
    key = f"ssl/{order_id}/{line_no}"
    if ssl.get("state") == "off" and _RETRIED.get(key, 0) < time.time() - 1800:
        _RETRIED[key] = time.time()
        try:
            if panel.uapi("SSL", "start_autossl_check").get("status"):
                ssl = {"state": "working"}
        except ManageError:
            pass
    return {"domain": domain,
            "disk": {"used_mb": mb("megabytes_used"), "limit_mb": mb("megabyte_limit")},
            "mailboxes": [{"address": str(b.get("email") or ""), "used": str(b.get("humandiskused") or "")}
                          for b in boxes if isinstance(b, dict) and "@" in str(b.get("email") or "")],
            "ssl": ssl}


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


# ------------------------------------------------------------------- files
# The customer's own file manager, kept to their web folder. Removing a file
# moves it to the hosting account's bin; nothing here deletes for good.

WEB = "public_html"
TEXT_LIMIT = 400_000
UPLOAD_LIMIT = 3_500_000
DOWNLOAD_LIMIT = 25_000_000
EDITABLE = (".html", ".htm", ".css", ".js", ".json", ".txt", ".md", ".php", ".xml", ".svg", ".htaccess", ".csv", ".ini", ".yml", ".yaml")


def _user(email: str, order_id: Any, line_no: Any, synergy: Any) -> str:
    _, line, result = manage._find(email, order_id, line_no)
    name = str((result.get("detail") or {}).get("username") or "")
    if not name and not getattr(synergy, "dry_run", False):
        found = synergy.find_service(str(line.get("domain") or "")) or {}
        name = str(found.get("username") or "")
    if getattr(synergy, "dry_run", False):
        return name or "demo"
    if not re.fullmatch(r"[a-z0-9]{1,32}", name):
        raise ManageError("We could not open your files just now. Send us a message from Support.")
    return name


def _path(value: Any) -> str:
    """A path inside the web folder, or a refusal."""
    raw = str(value or "").replace("\\", "/").strip().strip("/")
    path = posixpath.normpath(raw) if raw else WEB
    if path == "." or path == "":
        path = WEB
    if any(c in path for c in "\r\n\x00") or len(path) > 500:
        raise ManageError("That is not a valid file name.")
    if path != WEB and not path.startswith(WEB + "/"):
        raise ManageError("Files can only be managed inside your website folder.")
    return path


def _name(value: Any) -> str:
    name = str(value or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,119}", name) or name in (".", ".."):
        raise ManageError("Use letters, numbers, spaces, dots and dashes in the name.")
    return name


def files_list(email: str, order_id: Any, line_no: Any, folder: Any, synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    path = _path(folder)
    reply = panel.uapi("Fileman", "list_files", dir=path, include_mime="0", show_hidden="1")
    _said(reply, "open that folder")
    rows = []
    for f in reply.get("data") or []:
        if not isinstance(f, dict) or not f.get("file"):
            continue
        isdir = str(f.get("type")) == "dir"
        name = str(f["file"])
        rows.append({"name": name, "dir": isdir, "size": "" if isdir else str(f.get("humansize") or ""),
                     "when": time.strftime("%Y-%m-%d", time.gmtime(int(f.get("mtime") or 0))),
                     "edit": (not isdir) and name.lower().endswith(EDITABLE)})
    rows.sort(key=lambda r: (not r["dir"], r["name"].lower()))
    return {"folder": path, "up": posixpath.dirname(path) if path != WEB else "", "files": rows}


def file_read(email: str, order_id: Any, line_no: Any, path: Any, synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    full = _path(path)
    reply = panel.uapi("Fileman", "get_file_content", dir=posixpath.dirname(full), file=posixpath.basename(full))
    _said(reply, "open that file")
    content = str((reply.get("data") or {}).get("content") or "")
    if len(content) > TEXT_LIMIT:
        raise ManageError("That file is too large to edit here. Use the File manager tool for it.")
    return {"path": full, "content": content}


def file_write(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    folder = _path(b.get("folder"))
    name = _name(b.get("name"))
    content = str(b.get("content") or "")
    if len(content) > TEXT_LIMIT:
        raise ManageError("That is too much text to save here.")
    _said(panel.uapi("Fileman", "save_file_content", dir=folder, file=name, content=content,
                     from_charset="UTF-8", to_charset="UTF-8"), "save that file")
    return {"saved": f"{folder}/{name}"}


def file_upload(email: str, order_id: Any, line_no: Any, folder: Any, name: Any, body: bytes, synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    if not body:
        raise ManageError("Choose a file to upload.")
    if len(body) > UPLOAD_LIMIT:
        raise ManageError("Files up to 3 MB can be uploaded here. For larger files, use the File manager tool.")
    _said(panel.upload(_path(folder), _name(name), body), "upload that file")
    return {"uploaded": _name(name)}


def folder_new(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> None:
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    # A refusal comes back as an error, which api2 raises; the reply to a
    # folder that was made carries no "result" field to test (seen live).
    panel.api2(user, "Fileman", "mkdir", path=f"/home/{user}/{_path(b.get('folder'))}", name=_name(b.get("name")))


def file_bin(email: str, order_id: Any, line_no: Any, path: Any, synergy: Any) -> None:
    """Moves a file or folder to the hosting bin. It can be brought back from
    the File manager tool; it is never removed for good from here."""
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    full = _path(path)
    if full == WEB:
        raise ManageError("The website folder itself cannot be removed.")
    rows = panel.api2(user, "Fileman", "fileop", op="trash", sourcefiles=f"/home/{user}/{full}", doubledecode="0")
    if rows and not int(rows[0].get("result") or 0):
        raise ManageError(str(rows[0].get("reason") or "That could not be moved to the bin.")[:160])


def file_download(email: str, order_id: Any, line_no: Any, path: Any, synergy: Any) -> tuple[str, bytes]:
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    full = _path(path)
    return posixpath.basename(full), panel.fetch(f"/home/{user}/{full}", DOWNLOAD_LIMIT)


# --------------------------------------------------------- scheduled tasks

HOW_OFTEN = {  # what the customer picks -> minute, hour, day, month, weekday
    "5min": ("*/5", "*", "*", "*", "*"), "15min": ("*/15", "*", "*", "*", "*"),
    "hourly": ("0", "*", "*", "*", "*"), "daily": ("0", "{h}", "*", "*", "*"),
    "weekly": ("0", "{h}", "*", "*", "1"), "monthly": ("0", "{h}", "1", "*", "*"),
}
_SAY = {("*/5", "*"): "Every 5 minutes", ("*/15", "*"): "Every 15 minutes", ("0", "*"): "Every hour"}


def _when(j: dict[str, Any]) -> str:
    m, h, d, mo, w = (str(j.get(k, "*")) for k in ("minute", "hour", "day", "month", "weekday"))
    if (m, h) in _SAY and (d, mo, w) == ("*", "*", "*"):
        return _SAY[(m, h)]
    if m == "0" and h.isdigit() and mo == "*":
        at = f"{int(h):02d}:00"
        if (d, w) == ("*", "*"):
            return f"Every day at {at}"
        if d == "*" and w == "1":
            return f"Every Monday at {at}"
        if d == "1" and w == "*":
            return f"On the 1st of each month at {at}"
    return f"{m} {h} {d} {mo} {w}"


def cron_list(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    rows = panel.api2(_user(email, order_id, line_no, synergy), "Cron", "listcron")
    return {"tasks": [{"id": str(j.get("count")), "when": _when(j), "command": str(j.get("command"))}
                      for j in rows if j.get("command")]}


def cron_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> None:
    panel, _ = _open(email, order_id, line_no, synergy)
    command = str(b.get("command") or "").strip()
    if not command or len(command) > 500 or any(c in command for c in "\r\n\x00"):
        raise ManageError("Enter the command to run, on one line.")
    shape = HOW_OFTEN.get(str(b.get("often") or ""))
    if not shape:
        raise ManageError("Choose how often it should run.")
    try:
        hour = min(max(int(b.get("hour") or 3), 0), 23)
    except (TypeError, ValueError):
        hour = 3
    m, h, d, mo, w = (x.replace("{h}", str(hour)) for x in shape)
    panel.api2(_user(email, order_id, line_no, synergy), "Cron", "add_line",
               command=command, minute=m, hour=h, day=d, month=mo, weekday=w)


def cron_remove(email: str, order_id: Any, line_no: Any, task: Any, synergy: Any) -> None:
    panel, _ = _open(email, order_id, line_no, synergy)
    if not re.fullmatch(r"\d{1,4}", str(task or "")):
        raise ManageError("That task was not found.")
    panel.api2(_user(email, order_id, line_no, synergy), "Cron", "remove_line", line=str(task))


# -------------------------------------------------------------- statistics

def stats(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    used = 0
    for row in panel.uapi("Stats", "get_bandwidth").get("data") or []:
        try:
            used += int((row or {}).get("bytes") or 0)
        except (TypeError, ValueError):
            pass
    errors = []
    for row in (panel.uapi("Stats", "get_site_errors", domain=domain).get("data") or [])[:60]:
        entry = str((row or {}).get("entry") or "")
        if "[error]" in entry.lower() or " error " in entry.lower() or "denied" in entry.lower():
            errors.append(re.sub(r"/home/[a-z0-9]+/", "", entry)[:220])
    return {"domain": domain, "traffic_mb": round(used / 1048576, 1), "errors": errors[:8]}


def speed(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    """Loads the home page once from our own server and times it."""
    _, line, _ = manage._find(email, order_id, line_no)
    domain = str(line.get("domain") or "")
    if getattr(synergy, "dry_run", False):
        return {"ok": True, "status": 200, "ms": 180, "kb": 12.4}
    began = time.time()
    try:
        req = urllib.request.Request(f"http://{domain}/", headers={"User-Agent": "Hostral speed check"})
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(5_000_000)
            status = r.status
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "ms": int((time.time() - began) * 1000), "kb": 0}
    except (urllib.error.URLError, OSError):
        return {"ok": False, "status": 0, "ms": 0, "kb": 0}
    return {"ok": status < 400, "status": status, "ms": int((time.time() - began) * 1000), "kb": round(len(body) / 1024, 1)}


# ---------------------------------------------------------- security check
# Not an antivirus: it reads the site's own code files and flags the patterns
# injected code most often leaves behind, so the owner knows where to look.

SIGNS = [
    (re.compile(r"eval\s*\(\s*(base64_decode|gzinflate|str_rot13|gzuncompress)\s*\(", re.I), "Hidden code that unpacks and runs itself"),
    (re.compile(r"(assert|eval|system|passthru|shell_exec|exec)\s*\(\s*\$_(GET|POST|REQUEST|COOKIE)", re.I), "Runs whatever a visitor sends it"),
    (re.compile(r"preg_replace\s*\(\s*['\"][^'\"]*/e['\"]", re.I), "Old trick for running hidden code"),
    (re.compile(r"\b(c99shell|r57shell|wso shell|FilesMan|b374k)\b", re.I), "Known break-in tool"),
    (re.compile(r"document\.write\s*\(\s*unescape\s*\(", re.I), "Script that hides what it writes to the page"),
    (re.compile(r"[A-Za-z0-9+/=]{3000,}"), "A very long block of scrambled text"),
]
SCAN_TYPES = (".php", ".phtml", ".js", ".html", ".htm", ".htaccess")


_SCANNING = threading.Lock()


def _antivirus(folder: str) -> dict[str, str] | None:
    """Runs the ClamAV engine over a folder of copies. Returns the files it
    names and what it called them, or None when the engine is not installed
    or did not finish."""
    engine = shutil.which("clamscan")
    if not engine:
        return None
    try:
        done = subprocess.run([engine, "-r", "--infected", "--no-summary", "--max-filesize=4M", folder],
                              capture_output=True, text=True, timeout=75)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode not in (0, 1):            # 0 clean, 1 something found, anything else an error
        return None
    hits = {}
    for row in done.stdout.splitlines():
        if row.endswith(" FOUND") and ": " in row:
            path, name = row[:-6].rsplit(": ", 1)
            hits[os.path.relpath(path, folder)] = name
    return hits


def security(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    if not _SCANNING.acquire(blocking=False):
        raise ManageError("Another check is running right now. Try again in a minute.")
    work = tempfile.mkdtemp(prefix="hostral-scan-")
    try:
        began, checked, found, skipped, total = time.time(), 0, [], False, 0
        queue, seen = [WEB], 0
        while queue:
            folder = queue.pop(0)
            for f in panel.uapi("Fileman", "list_files", dir=folder, show_hidden="1").get("data") or []:
                if not isinstance(f, dict) or not f.get("file"):
                    continue
                name, path = str(f["file"]), f"{folder}/{f['file']}"
                if str(f.get("type")) == "dir":
                    if path.count("/") < 5 and name not in ("node_modules", ".git", "cache", ".trash"):
                        queue.append(path)
                    continue
                seen += 1
                if not name.lower().endswith(SCAN_TYPES):
                    continue
                try:
                    size = int(f.get("size") or 0)
                except (TypeError, ValueError):
                    size = 0
                if size > 1_000_000 or checked >= 200 or total > 30_000_000 or time.time() - began > 35:
                    skipped = True
                    continue
                try:
                    raw = panel.fetch(f"/home/{user}/{path}", 1_000_000)
                except ManageError:
                    skipped = True
                    continue
                checked += 1
                total += len(raw)
                rel = path[len(WEB) + 1:]
                spot = os.path.join(work, f"{checked:04d}")
                os.makedirs(spot)
                with open(os.path.join(spot, os.path.basename(rel) or "file"), "wb") as out:
                    out.write(raw)
                body = raw.decode("utf-8", "replace")
                for pattern, why in SIGNS:
                    if pattern.search(body):
                        found.append({"file": rel, "why": why, "spot": f"{checked:04d}"})
                        break
                else:
                    found.append({"file": rel, "why": "", "spot": f"{checked:04d}"})
            if time.time() - began > 35:
                skipped = skipped or bool(queue)
                break
        hits = _antivirus(work)
        out = []
        for item in found:
            named = next((v for k, v in (hits or {}).items() if k.split(os.sep)[0] == item["spot"]), "")
            if named:
                out.append({"file": item["file"], "why": f"Known malware ({named})"})
            elif item["why"]:
                out.append({"file": item["file"], "why": item["why"]})
        return {"checked": checked, "files": seen, "found": out[:40], "partial": skipped, "antivirus": hits is not None}
    finally:
        shutil.rmtree(work, ignore_errors=True)
        _SCANNING.release()


# --------------------------------------------------------------- test copy
# A copy of the site in a folder of its own, to try changes on before
# touching the live pages. For sites made of files; a WordPress site keeps
# its content in a database, which this does not copy.

COPY = "test-copy"


def test_copy(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    rows = [f for f in panel.uapi("Fileman", "list_files", dir=WEB, show_hidden="1").get("data") or [] if isinstance(f, dict) and f.get("file")]
    names = [str(f["file"]) for f in rows]
    if "wp-config.php" in names:
        raise ManageError("This is a WordPress site, which keeps its pages in a database. Use the Install WordPress tool on the Overview tab to make a copy of it.")
    home = f"/home/{user}/{WEB}"
    if COPY in names:
        panel.api2(user, "Fileman", "fileop", op="trash", sourcefiles=f"{home}/{COPY}", doubledecode="0")
    panel.api2(user, "Fileman", "mkdir", path=home, name=COPY)
    copied = 0
    for name in names:
        if name in (COPY, ".well-known", "cgi-bin") or name.startswith(".trash"):
            continue
        done = panel.api2(user, "Fileman", "fileop", op="copy", sourcefiles=f"{home}/{name}", destfiles=f"{home}/{COPY}", doubledecode="0")
        copied += 1 if (not done or int(done[0].get("result") or 0)) else 0
    after = [str(f.get("file")) for f in panel.uapi("Fileman", "list_files", dir=f"{WEB}/{COPY}", show_hidden="1").get("data") or [] if isinstance(f, dict)]
    if not after:
        raise ManageError("The test copy could not be made. Send us a message from Support and we will look at it.")
    return {"url": f"http://{domain}/{COPY}/", "folder": f"{WEB}/{COPY}", "copied": len(after)}
