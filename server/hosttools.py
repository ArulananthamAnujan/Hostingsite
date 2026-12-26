"""Everything about a website that used to need the control panel, done from
the customer's own dashboard: databases, PHP, WordPress, backups, FTP, domains,
redirects, forwarding, visitors and the overview that sums them up.

The rules are the same as in hostpanel.py. Every call first proves the hosting
is this customer's. Passwords pass straight through and are kept nowhere.
Nothing is removed unless the customer asks for exactly that, and anything that
could lose work keeps a copy first.
"""
from __future__ import annotations

import concurrent.futures
import gzip
import hashlib
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

import hostpanel
import manage
import orders as pipeline
import sites
from hostpanel import _open, _said, _user
from manage import ManageError

log = logging.getLogger("hostral.tools")

TEMP = ".sites.hostral.com.au"
KEPT = "hostral-backups"          # in the account's home folder, beside the web folder, so no visitor can load it
SYDNEY = ZoneInfo("Australia/Sydney")

_SEEN: dict[str, tuple[float, Any]] = {}
_WARMED: dict[str, float] = {}
_TELLING = threading.Lock()


def _store() -> sqlite3.Connection:
    """Long jobs, one-time downloads and the last overview are written down, so
    they do not depend on which part of the server answers next."""
    con = pipeline.db()
    con.execute("CREATE TABLE IF NOT EXISTS tool_jobs (site TEXT PRIMARY KEY, what TEXT NOT NULL, state TEXT NOT NULL, said TEXT NOT NULL, at INTEGER NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS tool_tickets (code TEXT PRIMARY KEY, expires INTEGER NOT NULL, held TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS tool_overviews (site TEXT PRIMARY KEY, data TEXT NOT NULL, at INTEGER NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS tool_mail_names (domain TEXT PRIMARY KEY, site TEXT NOT NULL, server TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS tool_mail_servers (id INTEGER PRIMARY KEY AUTOINCREMENT, server TEXT NOT NULL UNIQUE)")
    con.execute("CREATE TABLE IF NOT EXISTS tool_notes (site TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (site, name))")
    return con


def _note(order_id: Any, line_no: Any, name: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """A small thing remembered about one website: its last malware check, and
    whether weekly backups are on. Reads when no data is given."""
    site = f"{order_id}/{line_no}"
    with _store() as con:
        if data is not None:
            con.execute("INSERT INTO tool_notes (site, name, data, at) VALUES (?,?,?,?) ON CONFLICT(site, name) DO UPDATE SET data=excluded.data, at=excluded.at",
                        (site, name, json.dumps(data), int(time.time())))
            return dict(data, at=int(time.time()))
        row = con.execute("SELECT data, at FROM tool_notes WHERE site=? AND name=?", (site, name)).fetchone()
    return dict(json.loads(row["data"]), at=row["at"]) if row else {}


def _dry(panel: Any) -> bool:
    return bool(getattr(panel, "pretend", False))


def _key(order_id: Any, line_no: Any, what: str = "") -> str:
    return f"{order_id}/{line_no}/{what}"


def _kept(key: str, seconds: float, make: Callable[[], Any], fresh: bool = False) -> Any:
    """Remembers an answer for a short while, so moving between pages is quick."""
    old = _SEEN.get(key)
    if old and not fresh and old[0] > time.time():
        return old[1]
    value = make()
    if len(_SEEN) > 800:
        _SEEN.clear()
    _SEEN[key] = (time.time() + seconds, value)
    return value


def forget(order_id: Any, line_no: Any) -> None:
    """After a change, the next look must be a fresh one."""
    start = f"{order_id}/{line_no}/"
    for k in [k for k in list(_SEEN) if k.startswith(start)]:
        _SEEN.pop(k, None)


def _int(value: Any) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _together(jobs: dict[str, Callable[[], Any]]) -> dict[str, Any]:
    """Runs several questions at once. One that fails answers None; the rest
    of the page still shows."""
    out: dict[str, Any] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        waiting = {k: pool.submit(f) for k, f in jobs.items()}
        for k, f in waiting.items():
            try:
                out[k] = f.result(timeout=75)
            except Exception as exc:                       # noqa: BLE001
                log.info("overview: %s: %s", k, type(exc).__name__)
                out[k] = None
    return out


# ------------------------------------------------- the site, as a visitor sees it

def _public(host: str) -> str:
    """The address a name points to, if it is a public one. Keeps a customer's
    domain from being used to make this server look at its own insides."""
    try:
        found = {str(a[4][0]) for a in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)}
    except OSError:
        return ""
    for ip in found:
        if not ipaddress.ip_address(ip).is_global:
            return ""
    return sorted(found)[0] if found else ""


def _dns(name: str, kind: str) -> list[str]:
    """What the public DNS says about a name, asked over HTTPS."""
    url = "https://cloudflare-dns.com/dns-query?" + urllib.parse.urlencode({"name": name, "type": kind})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/dns-json", "User-Agent": "Hostral"}), timeout=8) as r:
            reply = json.loads(r.read(200_000))
    except (urllib.error.URLError, OSError, ValueError):
        return []
    code = {"MX": 15, "TXT": 16, "A": 1, "NS": 2, "AAAA": 28, "CNAME": 5, "SRV": 33, "CAA": 257}[kind]
    data = [str(a.get("data") or "") for a in reply.get("Answer") or [] if a.get("type") == code]
    return [d if kind == "CAA" else d.replace('" "', "").strip('"').rstrip(".") for d in data]


def _ask_dns(panel: Any, name: str, kind: str) -> list[str]:
    return panel.dns(name, kind) if _dry(panel) else _dns(name, kind)


def _at(panel: Any, name: str) -> str:
    return panel.ip_of(name) if _dry(panel) else _public(name)


class _Careful(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not _public(urllib.parse.urlsplit(newurl).hostname or ""):
            raise urllib.error.URLError("not a public address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _look(domain: str) -> dict[str, Any]:
    """Loads the home page once: is it up, what is it called, how long did it
    take, and does it allow itself to be shown inside another page."""
    out = {"up": False, "status": 0, "title": "", "https": False, "frame": False, "ms": 0, "points_to": _public(domain)}
    if not out["points_to"]:
        return out
    for scheme in ("https", "http"):
        began = time.time()
        try:
            req = urllib.request.Request(f"{scheme}://{domain}/?hostral_preview=1", headers={"User-Agent": "Mozilla/5.0 (Hostral site check)"})
            with urllib.request.build_opener(_Careful).open(req, timeout=12) as r:
                body, status, heads = r.read(300_000), r.status, r.headers
        except urllib.error.HTTPError as exc:
            out.update(status=exc.code, https=scheme == "https", ms=int((time.time() - began) * 1000))
            return out
        except (urllib.error.URLError, OSError, ValueError):
            continue
        text = body.decode("utf-8", "replace")
        m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
        rule = str(heads.get("Content-Security-Policy") or "")
        import html as htmllib
        out.update(up=status < 400, status=status, https=scheme == "https", ms=int((time.time() - began) * 1000),
                   title=htmllib.unescape(re.sub(r"\s+", " ", m.group(1)).strip())[:120] if m else "",
                   frame=scheme == "https" and not heads.get("X-Frame-Options") and "frame-ancestors" not in rule)
        return out
    return out


def _made_of(panel: Any) -> dict[str, Any]:
    """What the site is built with, from what is in its folder."""
    rows = panel.uapi("Fileman", "list_files", dir="public_html", show_hidden="0").get("data") or []
    names = {str(f.get("file") or "") for f in rows if isinstance(f, dict)}
    if "wp-config.php" in names:
        return {"kind": "wordpress"}
    first = next((n for n in ("index.php", "index.html", "index.htm") if n in names), "")
    if not first:
        return {"kind": "empty"}
    if first == "index.html":
        body = str((panel.uapi("Fileman", "get_file_content", dir="public_html", file="index.html").get("data") or {}).get("content") or "")
        if sites.MARK in body:
            return {"kind": "builder"}
        if len(body) < 40:
            return {"kind": "empty"}
    return {"kind": "files"}


def _domains(panel: Any) -> dict[str, Any]:
    return panel.uapi("DomainInfo", "domains_data", format="hash", return_https_redirect_status="1").get("data") or {}


def _usage(panel: Any) -> dict[str, tuple[int, int]]:
    out = {}
    for row in panel.uapi("ResourceUsage", "get_usages").get("data") or []:
        if isinstance(row, dict) and row.get("id"):
            out[str(row["id"])] = (_int(row.get("usage")), _int(row.get("maximum")))
    return out


def _since(order: dict[str, Any]) -> str:
    import accounts
    return accounts._day(order.get("created"))


def _gather(email: str, order_id: Any, line_no: Any, synergy: Any, quick: bool) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    ask: dict[str, Callable[[], Any]] = {
        "use": lambda: _usage(panel), "ssl": lambda: hostpanel._ssl(panel), "names": lambda: _domains(panel),
        "made": lambda: _made_of(panel), "kept": lambda: _backups(panel),
    }
    if not quick:                                               # PHP takes several seconds to answer; the first look goes without
        ask["php"] = lambda: php_view(email, order_id, line_no, {}, synergy)["current"]
    got = _together(ask)
    got.setdefault("php", None)
    if got["use"] is None and got["names"] is None:
        raise ManageError("Your hosting did not answer. Try again in a moment.")
    names, use = got["names"] or {}, got["use"] or {}
    main = names.get("main_domain") or {}
    ip = str(main.get("ip") or "")
    aliases = [str(x) for x in names.get("parked_domains") or []]
    own = next((a for a in aliases if not a.endswith(TEMP) and _at(panel, a) == ip), "") if ip else ""
    ssl = got["ssl"] or {"state": "unknown"}
    if ssl.get("state") == "off":
        # The first certificate request can fail while a new address is still
        # spreading, so it is asked for again, at most every half hour.
        again = f"ssl/{order_id}/{line_no}"
        if hostpanel._RETRIED.get(again, 0) < time.time() - 1800:
            hostpanel._RETRIED[again] = time.time()
            try:
                if panel.uapi("SSL", "start_autossl_check").get("status"):
                    ssl = {"state": "working"}
            except ManageError:
                pass
    kept, address = got["kept"] or [], own or domain
    if use.get("email_accounts", (0, 0))[0]:
        _tell_webmail(panel, domain, order_id, line_no)
    return {"domain": domain, "address": address, "temporary": domain.endswith(TEMP), "connected": bool(own) or not domain.endswith(TEMP),
            "waiting": [a for a in aliases if a != own and not a.endswith(TEMP)], "ip": ip, "ssl": ssl,
            "force": bool(_int(main.get("is_https_redirecting") or main.get("ssl_redirect"))),
            "kind": (got["made"] or {}).get("kind", "unknown"), "php": got["php"] or "",
            "disk": use.get("disk_usage", (0, 0)), "files": use.get("filesusage", (0, 0)), "traffic": use.get("bandwidth", (0, 0))[0],
            "cpu": use.get("lvecpu", (0, 0)), "memory": use.get("lvememphy", (0, 0)),
            "mailboxes": use.get("email_accounts", (0, 0))[0], "databases": use.get("mysql_databases", (0, 0))[0],
            "ftp": use.get("ftp_accounts", (0, 0))[0], "backups": len(kept), "last_backup": kept[0]["when"] if kept else "",
            "home": panel.look(address) if _dry(panel) else _look(address)}


def _write_down(order_id: Any, line_no: Any, data: dict[str, Any]) -> None:
    with _store() as con:
        con.execute("INSERT INTO tool_overviews (site, data, at) VALUES (?,?,?) ON CONFLICT(site) DO UPDATE SET data=excluded.data, at=excluded.at",
                    (f"{order_id}/{line_no}", json.dumps(data), int(time.time())))


def overview(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Everything the first page of a website shows, in one answer. The last
    look is written down, so the page opens at once and then freshens itself."""
    order, line, _ = manage._find(email, order_id, line_no)
    if line.get("type") != "hosting":
        raise ManageError("That is not available for this service.")
    with _store() as con:
        row = con.execute("SELECT data, at FROM tool_overviews WHERE site=?", (f"{order['id']}/{int(line_no)}",)).fetchone()
    age = int(time.time()) - row["at"] if row else None
    if row and str(b.get("fresh") or "") != "1":                # shown at once; the page then asks for a fresh one
        data = dict(json.loads(row["data"]), age=age)
    elif row and age is not None and age < 8 and json.loads(row["data"]).get("php"):      # two tabs asking at the same moment
        data = dict(json.loads(row["data"]), age=age)
    else:
        data = _gather(email, order["id"], int(line_no), synergy, quick=not row)
        _write_down(order["id"], int(line_no), data)
        data = dict(data, age=0)
    data.update(plan=line.get("name"), plan_id=line.get("plan_id"), price=line.get("price"), since=_since(order), job=_job(order["id"], int(line_no)))
    draft = sites._row(order["id"], int(line_no)) or {}
    data["draft"] = bool(draft and draft.get("updated_at", 0) > draft.get("published_at", 0))
    data["designed"] = bool(draft)
    data["scan"] = _note(order["id"], int(line_no), "scan") or None
    data["weekly"] = _weekly(order["id"], int(line_no))["on"]
    return data


def scan(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """The malware check, with its result remembered for the overview."""
    out = hostpanel.security(email, order_id, line_no, synergy)
    order, _, _ = manage._find(email, order_id, line_no)
    _note(order["id"], int(line_no), "scan", {"checked": out["checked"], "found": len(out["found"]), "partial": out["partial"]})
    return out


def warm(email: str, services: list[dict[str, Any]], synergy: Any) -> None:
    """When a customer opens their dashboard, start opening their hosting right
    away, so the first page they choose does not have to wait for it."""
    todo = [(s["order_id"], s["line"]) for s in services if s.get("manage") == "hosting"][:4]
    todo = [t for t in todo if _WARMED.get(f"{t[0]}/{t[1]}", 0) < time.time() - 900]
    if not todo or getattr(synergy, "dry_run", False):
        return
    for t in todo:
        _WARMED[f"{t[0]}/{t[1]}"] = time.time()

    def run() -> None:
        for order_id, line_no in todo:
            try:
                _open(email, order_id, line_no, synergy)
            except Exception as exc:                           # noqa: BLE001  the page itself will say so if it matters
                log.info("warming: %s", type(exc).__name__)
    threading.Thread(target=run, daemon=True, name="warm").start()


# ------------------------------------------------------------------ databases

_DBNAME = re.compile(r"[a-z0-9][a-z0-9_]{0,30}")


def _secret(b: dict[str, Any]) -> str:
    password = str(b.get("password") or "")
    if len(password) < 10 or len(password) > 64 or any(c in password for c in "\r\n\x00\\'\"`"):
        raise ManageError("Choose a password of 10 to 64 characters, without quote marks or backslashes.")
    return password


def db_list(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    got = _together({"rules": lambda: panel.uapi("Mysql", "get_restrictions").get("data") or {},
                     "dbs": lambda: panel.uapi("Mysql", "list_databases").get("data") or [],
                     "server": lambda: panel.uapi("Mysql", "get_server_information").get("data") or {}})
    if got["dbs"] is None:
        raise ManageError("We could not read your databases just now. Try again in a moment.")
    rows = [{"name": str(d.get("database") or ""), "mb": round(_int(d.get("disk_usage")) / 1048576, 1),
             "users": [str(u) for u in d.get("users") or []]} for d in got["dbs"] if isinstance(d, dict)]
    version = str((got["server"] or {}).get("version") or "")
    return {"databases": rows, "prefix": str((got["rules"] or {}).get("prefix") or ""), "host": "localhost",
            "server": ("MariaDB " + version.split("-")[0]) if "maria" in version.lower() else ("MySQL " + version)}


def db_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """A database and a login for it, in one step, ready to use."""
    panel, _ = _open(email, order_id, line_no, synergy)
    prefix = str((panel.uapi("Mysql", "get_restrictions").get("data") or {}).get("prefix") or "")
    name = str(b.get("name") or "").strip().lower()
    name = name[len(prefix):] if prefix and name.startswith(prefix) else name
    if not _DBNAME.fullmatch(name):
        raise ManageError("Use letters, numbers and underscores for the name, up to 31 of them.")
    password = _secret(b)
    full = prefix + name
    _said(panel.uapi("Mysql", "create_database", name=full), "create that database")
    try:
        _said(panel.uapi("Mysql", "create_user", name=full, password=password), "create the login")
        _said(panel.uapi("Mysql", "set_privileges_on_database", user=full, database=full, privileges="ALL PRIVILEGES"), "give the login access")
    except ManageError:
        # Only what this very step just made, and it is empty.
        panel.uapi("Mysql", "delete_user", name=full)
        panel.uapi("Mysql", "delete_database", name=full)
        raise
    forget(order_id, line_no)
    return {"name": full, "user": full, "host": "localhost"}


def db_password(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _own_name(panel, b.get("user"))
    _said(panel.uapi("Mysql", "set_password", user=user, password=_secret(b)), "change that password")
    return {"user": user}


def _own_name(panel: Any, value: Any) -> str:
    prefix = str((panel.uapi("Mysql", "get_restrictions").get("data") or {}).get("prefix") or "")
    name = str(value or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name) or (prefix and not name.startswith(prefix)):
        raise ManageError("That is not one of your databases.")
    return name


def db_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Only at the customer's request, with its name typed to confirm, and a
    copy put in their backups first."""
    panel, _ = _open(email, order_id, line_no, synergy)
    name = _own_name(panel, b.get("name"))
    if str(b.get("confirm") or "").strip() != name:
        raise ManageError("Type the database's full name to confirm.")
    rows = [d for d in panel.uapi("Mysql", "list_databases").get("data") or [] if isinstance(d, dict)]
    mine = next((d for d in rows if d.get("database") == name), None)
    if not mine:
        raise ManageError("That is not one of your databases.")
    kept = ""
    if not b.get("nocopy"):
        try:
            copy = panel.raw(f"/getsqlbackup/{urllib.parse.quote(name)}.sql.gz", 80_000_000)
        except ManageError as exc:
            raise ManageError("We could not save a copy first, so nothing was removed. Download a copy from Backups, then try again.") from exc
        user, kept = _user(email, order_id, line_no, synergy), _stamp() + "-before-removing"
        _folder(panel, user, kept)
        _said(panel.upload(f"{KEPT}/{kept}", f"{name}.sql.gz", copy), "save a copy first")
    _said(panel.uapi("Mysql", "delete_database", name=name), "remove that database")
    for login in mine.get("users") or []:
        if not any(login in (d.get("users") or []) for d in rows if d is not mine) and str(login) == name:
            panel.uapi("Mysql", "delete_user", name=str(login))
    forget(order_id, line_no)
    return {"removed": name, "copy": kept}


# ------------------------------------------------------------------------ PHP

PHP_NOTES = {"8.5": "Newest", "8.4": "Recommended", "8.3": "Recommended", "8.2": "Security fixes end 31 December 2026"}
PHP_OPTIONS = [
    ("upload_max_filesize", "Largest file a visitor can upload", "list"),
    ("memory_limit", "Memory one page may use", "list"),
    ("max_execution_time", "Longest a page may run, in seconds", "list"),
    ("max_input_vars", "Most fields one form may send", "list"),
    ("display_errors", "Show errors on the page", "bool"),
]
PHP_FREE = {"max_execution_time": ["30", "60", "120", "300", "600"], "max_input_vars": ["1000", "3000", "5000", "10000"]}      # any number is allowed; these are the useful ones
# What nearly every site and WordPress needs. Used to repair a set someone has emptied.
PHP_STANDARD = ["bcmath", "dom", "fileinfo", "gd", "imap", "intl", "mbstring", "monarxprotect", "mysqlnd", "nd_mysqli", "nd_pdo_mysql", "opcache", "pdo", "pdo_sqlite",
                "phar", "posix", "soap", "sockets", "tidy", "xmlreader", "xmlwriter", "xsl", "zip"]
PHP_EXTRAS = ["bcmath", "exif", "fileinfo", "gd", "imagick", "intl", "ionCube_Loader", "ioncube_loader", "memcached", "opcache", "redis", "soap", "sodium", "zip"]


def _php_raw(email: str, order_id: Any, line_no: Any, synergy: Any, fresh: bool = False) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    return _kept(_key(order_id, line_no, "php"), 600, lambda: panel.php("get"), fresh)


def _php_order(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version))


def php_view(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    raw = _php_raw(email, order_id, line_no, synergy, str(b.get("fresh") or "") == "1")
    if raw.get("result") != "success":
        raise ManageError("We could not read your PHP settings just now. Try again in a moment.")
    current = str(raw.get("selected_version") or "")
    if not re.fullmatch(r"\d+\.\d+", current):
        current = str(raw.get("default_version") or "")
    versions = [v for v in raw.get("available_versions") or [] if v.get("status") == "enabled" and re.fullmatch(r"\d+\.\d+", str(v.get("version") or ""))]
    versions.sort(key=lambda v: _php_order(str(v["version"])), reverse=True)
    mine = next((v for v in versions if v["version"] == current), {})
    options, have = [], mine.get("options") or {}
    for name, label, kind in PHP_OPTIONS:
        o = have.get(name)
        if not isinstance(o, dict):
            continue
        value = str(o.get("value") if o.get("value") not in (None, "") else o.get("default") or "")
        choices = [c.strip() for c in str(o.get("range") or "").split(",") if c.strip()] if o.get("type") == "list" else list(PHP_FREE.get(name, []))
        if kind == "bool":
            choices, value = ["On", "Off"], "On" if value.lower() in ("on", "1", "true") else "Off"
        elif value and value not in choices:
            choices = sorted(choices + [value], key=int) if name in PHP_FREE and value.isdigit() else [value] + choices
        options.append({"name": name, "label": label, "value": value, "choices": choices})
    known = {str(e.get("name") or ""): str(e.get("state") or "") for e in mine.get("extensions") or [] if isinstance(e, dict)}
    extras = [{"name": n, "on": known[n] != "disabled", "fixed": known[n] not in ("enabled", "disabled")} for n in PHP_EXTRAS if n in known]
    return {"current": current, "options": options, "extras": extras, "bare": _bare(known),
            "versions": [{"version": v["version"], "note": PHP_NOTES.get(v["version"], "No longer gets security fixes"),
                          "old": v["version"] not in PHP_NOTES} for v in versions]}


def _bare(known: dict[str, str]) -> bool:
    """True when the add-ons a database site cannot do without are off."""
    return bool(known) and not any(known.get(n, "disabled") != "disabled" for n in ("mysqli", "nd_mysqli"))


def _php_known(raw: dict[str, Any], version: str) -> dict[str, str]:
    mine = next((v for v in raw.get("available_versions") or [] if str(v.get("version")) == version), {})
    return {str(e.get("name") or ""): str(e.get("state") or "") for e in mine.get("extensions") or [] if isinstance(e, dict)}


def _php_extras(panel: Any, version: str, known: dict[str, str], change: dict[str, str]) -> dict[str, Any]:
    """The hosting takes the list it is given as the whole list, so every
    add-on is always sent with its state, not only the one being changed."""
    full = {n: s for n, s in known.items() if s in ("enabled", "disabled")}
    full.update(change)
    return panel.php("set", extensions=json.dumps(full), version=version)


def _php_standard(known: dict[str, str]) -> dict[str, str]:
    change = {n: "enabled" for n in PHP_STANDARD if known.get(n) == "disabled"}
    if known.get("mysqli") == "enabled":                     # the two cannot be on together
        change.pop("nd_mysqli", None)
    if known.get("pdo_mysql") == "enabled":
        change.pop("nd_pdo_mysql", None)
    return change


def php_save(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    view = php_view(email, order_id, line_no, {}, synergy)
    panel, _ = _open(email, order_id, line_no, synergy)
    if b.get("version"):
        version = str(b["version"])
        if version not in [v["version"] for v in view["versions"]]:
            raise ManageError("Choose one of the versions listed.")
        reply = panel.php("set", current_version=version)
    elif b.get("extra"):
        row = next((e for e in view["extras"] if e["name"] == str(b["extra"])), None)
        if not row or row["fixed"]:
            raise ManageError("That one cannot be changed.")
        known = _php_known(_php_raw(email, order_id, line_no, synergy, True), view["current"])
        reply = _php_extras(panel, view["current"], known, {row["name"]: "enabled" if b.get("on") else "disabled"})
    elif b.get("standard"):
        known = _php_known(_php_raw(email, order_id, line_no, synergy, True), view["current"])
        reply = _php_extras(panel, view["current"], known, _php_standard(known))
    else:
        row = next((o for o in view["options"] if o["name"] == str(b.get("option") or "")), None)
        if not row or str(b.get("value") or "") not in row["choices"]:
            raise ManageError("Choose one of the values listed.")
        change = {row["name"]: str(b["value"])}
        if row["name"] == "upload_max_filesize":
            change["post_max_size"] = str(b["value"])      # a larger upload is refused unless this grows with it
        reply = panel.php("set", options=json.dumps(change), version=view["current"])
    if str(reply.get("result") or "") != "success":
        log.warning("php change refused: %s", str(reply.get("result"))[:200])
        raise ManageError("Your hosting did not accept that change. Try again, or send us a message from Support.")
    forget(order_id, line_no)
    return php_view(email, order_id, line_no, {"fresh": "1"}, synergy)


# ------------------------------------------------------------------ WordPress

def _installs(panel: Any) -> list[dict[str, Any]]:
    reply = panel.apps("act=installations")
    rows = reply.get("installations") or {}
    found: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("insid") and node.get("softurl"):
                found.append(node)
                return
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(rows)
    return found


def _wp_folder(row: dict[str, Any]) -> str:
    """The folder inside the website a copy of WordPress lives in; empty when
    it is the website itself."""
    path = str(row.get("softpath") or "")
    if "/public_html" in path:
        return path.split("/public_html", 1)[1].strip("/")
    return urllib.parse.urlsplit(str(row.get("softurl") or "")).path.strip("/")


def wp_view(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    got = _together({"apps": lambda: _installs(panel), "made": lambda: _made_of(panel)})
    if got["apps"] is None:
        raise ManageError("We could not reach the WordPress installer just now. Try again in a moment.")
    sites_ = [{"id": str(i["insid"]), "url": str(i.get("softurl") or ""), "version": str(i.get("ver") or ""),
               "folder": _wp_folder(i), "since": time.strftime("%Y-%m-%d", time.gmtime(_int(i.get("itime")))) if i.get("itime") else ""}
              for i in got["apps"] if str(i.get("sid") or str(i["insid"]).split("_")[0]) == "26"]
    return {"sites": sites_, "domain": domain, "kind": (got["made"] or {}).get("kind", "unknown"), "job": _job(order_id, line_no)}


def _apps_said(reply: dict[str, Any], doing: str) -> None:
    text = reply.get("error")
    if not text:
        return
    first = str(next(iter(text.values()), "")) if isinstance(text, dict) else str(text[0] if isinstance(text, list) and text else text)
    log.warning("app installer refused: %s", first[:200])
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", first)).strip()
    if plain and len(plain) < 200 and "softaculous" not in plain.lower():
        raise ManageError(plain.rstrip(".") + ".")
    raise ManageError(f"We could not {doing} just now. Try again, or send us a message from Support.")


def wp_install(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    folder = str(b.get("folder") or "").strip().strip("/").lower()
    if folder and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", folder):
        raise ManageError("Use letters, numbers and dashes for the folder, or leave it empty.")
    title = re.sub(r"[\r\n<>\"\\]", "", str(b.get("title") or "")).strip()[:80] or "My website"
    login = str(b.get("user") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,40}", login) or login.lower() in ("admin", "administrator"):
        raise ManageError("Choose a login name of at least 3 letters or numbers, but not \"admin\": it is the first one attackers try.")
    password = _secret(b)
    if len(password) < 12:
        raise ManageError("Choose a WordPress password of at least 12 characters.")
    user = _user(email, order_id, line_no, synergy)
    where = "public_html" + ("/" + folder if folder else "")

    def there() -> set[str]:
        rows = panel.uapi("Fileman", "list_files", dir=where, show_hidden="1").get("data") or []
        return {str(f.get("file") or "") for f in rows if isinstance(f, dict)}
    names = there()
    if "wp-config.php" in names:
        raise ManageError("WordPress is already installed there.")
    address = str((overview(email, order_id, line_no, {}, synergy) or {}).get("address") or domain)

    def job() -> str:
        stamp, moved = _stamp(), []
        # A home page already there would be shown instead of WordPress, or be
        # written over by it, so it is set aside under a dated name first.
        for name in ("index.html", "index.htm", "index.php"):
            if name in names:
                kept = f"{name.rsplit('.', 1)[0]}-before-wordpress-{stamp}.{name.rsplit('.', 1)[1]}.txt"
                panel.api2(user, "Fileman", "fileop", op="rename", sourcefiles=f"/home/{user}/{where}/{name}",
                           destfiles=f"/home/{user}/{where}/{kept}", doubledecode="0")
                moved.append((name, kept))
        try:
            raw = panel.php("get")
            version = str(raw.get("selected_version") or "")
            known = _php_known(raw, version)
            if _bare(known):                                     # WordPress cannot run without them
                _php_extras(panel, version, known, _php_standard(known))
            secure = (hostpanel._ssl(panel) or {}).get("state") == "on"
            reply = panel.apps("act=software&soft=26&autoinstall=" + secrets.token_hex(8), {
                "softsubmit": "1", "softproto": "3" if secure else "1", "softdomain": address, "softdirectory": folder,
                "softdb": "wp" + secrets.token_hex(2), "dbprefix": "wp" + secrets.token_hex(1) + "_", "site_name": title, "site_desc": "",
                "admin_username": login, "admin_pass": password, "admin_email": email, "language": "en", "noemail": "1",
                "overwrite_existing": "1", "en_auto_upgrade": "1", "auto_upgrade_plugins": "1", "auto_upgrade_themes": "1"})
            _apps_said(reply, "install WordPress")
            if "wp-config.php" not in there():
                raise ManageError("The installer did not finish. Try again, or send us a message from Support.")
        except ManageError:
            if "wp-config.php" not in there():
                for name, kept in moved:                         # put the home page back; nothing was installed
                    panel.api2(user, "Fileman", "fileop", op="rename", sourcefiles=f"/home/{user}/{where}/{kept}",
                               destfiles=f"/home/{user}/{where}/{name}", doubledecode="0")
            raise
        return "WordPress is ready. Press Open WordPress to sign in and start." + (
            " Your old home page was kept in Files as " + " and ".join(k for _, k in moved) + "." if moved else "")
    _work(order_id, line_no, "wordpress", job, _dry(panel))
    return wp_view(email, order_id, line_no, {}, synergy) if _dry(panel) else {"job": _job(order_id, line_no)}


def wp_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Only at the customer's request, with the word typed to confirm, and with
    a full backup made first."""
    panel, _ = _open(email, order_id, line_no, synergy)
    user, which = _user(email, order_id, line_no, synergy), str(b.get("id") or "")
    row = next((i for i in _installs(panel) if str(i["insid"]) == which), None)
    if not re.fullmatch(r"26_\d{1,9}", which) or not row:
        raise ManageError("That WordPress was not found.")
    if str(b.get("confirm") or "").strip().lower() != "remove":
        raise ManageError("Type the word remove to confirm.")
    root = not _wp_folder(row)

    def job() -> str:
        _make(panel, user, _stamp() + "-before-removing")
        fields = {"removeins": "1", "remove_db": "1", "remove_dbuser": "1", "remove_datadir": "1"}
        if not root:
            fields["remove_dir"] = "1"                           # its own folder; the main web folder is never removed
        _apps_said(panel.apps("act=remove&insid=" + which, fields), "remove WordPress")
        return "WordPress was removed. A full backup from just before is on the Backups page."
    _work(order_id, line_no, "wordpress", job, _dry(panel))
    return wp_view(email, order_id, line_no, {}, synergy) if _dry(panel) else {"job": _job(order_id, line_no)}


_WP_BLOCK = re.compile(r"\n?// Address set from the Hostral dashboard\n.*?\n// End of address\n", re.S)


def wp_address(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Makes WordPress use one of this website's own addresses. Without this it
    keeps sending visitors to the address it was installed at."""
    panel, domain = _open(email, order_id, line_no, synergy)
    name = str(b.get("name") or "").strip().lower()
    row = next((r for r in domains_view(email, order_id, line_no, {}, synergy)["domains"] if r["name"] == name and r["kind"] in ("main", "alias")), None)
    if not row:
        raise ManageError("Add that domain to this website first.")
    if not row["here"]:
        raise ManageError("That domain does not point here yet. Try again once it does.")
    text = panel.read("wp-config.php")
    if not text or "<?php" not in text:
        raise ManageError("WordPress was not found on this website.")
    panel.write(f"wp-config-before-{_stamp()}.php", text)        # a .php file shows nothing to a visitor
    base = ("https://" if row["secure"] else "http://") + name
    block = f"\n// Address set from the Hostral dashboard\ndefine('WP_HOME', '{base}');\ndefine('WP_SITEURL', '{base}');\n// End of address\n"
    bare = re.sub(r"(?m)^[ \t]*define\(\s*['\"]WP_(HOME|SITEURL)['\"].*?;[ \t]*\n?", "", _WP_BLOCK.sub("\n", text))
    panel.write("wp-config.php", bare.replace("<?php", "<?php" + block, 1))
    forget(order_id, line_no)
    return {"url": base + "/"}


def wp_open(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Signs the owner straight in to their WordPress."""
    panel, _ = _open(email, order_id, line_no, synergy)
    which = str(b.get("id") or "")
    if not re.fullmatch(r"26_\d{1,9}", which) or which not in [str(i["insid"]) for i in _installs(panel)]:
        raise ManageError("That WordPress was not found.")
    url = str(panel.apps("act=sign_on&insid=" + which).get("sign_on_url") or "")
    if not url.startswith(("https://", "http://")):
        raise ManageError("We could not sign you in just now. Open your site's /wp-admin page and use your WordPress password.")
    return {"url": url}


# -------------------------------------------------------------------- backups

def _stamp() -> str:
    return datetime.now(SYDNEY).strftime("%Y%m%d-%H%M%S")


def _spoken(name: str) -> str:
    m = re.match(r"(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)", name)
    return f"{m[1]}-{m[2]}-{m[3]} {m[4]}:{m[5]}" if m else ""


def _folder(panel: Any, user: str, name: str) -> None:
    for path, new in ((f"/home/{user}", KEPT), (f"/home/{user}/{KEPT}", name)):
        try:
            panel.api2(user, "Fileman", "mkdir", path=path, name=new)
        except ManageError as exc:
            if "exist" not in str(exc).lower():
                raise ManageError("We could not make a place for the backup. Try again, or send us a message from Support.") from exc


def _backups(panel: Any) -> list[dict[str, Any]]:
    reply = panel.uapi("Fileman", "list_files", dir=KEPT, show_hidden="1")
    out = []
    for f in reply.get("data") or []:
        name = str((f or {}).get("file") or "")
        if str(f.get("type")) == "dir" and _spoken(name):
            out.append({"id": name, "when": _spoken(name), "why": "Weekly" if name.endswith("-weekly") else "Before a restore" if name.endswith("-before-restore") else
                        "Before something was removed" if name.endswith("-before-removing") else "Made by you"})
    return sorted(out, key=lambda x: x["id"], reverse=True)


def _contents(panel: Any, name: str) -> list[dict[str, Any]]:
    rows = panel.uapi("Fileman", "list_files", dir=f"{KEPT}/{name}", show_hidden="0").get("data") or []
    out = []
    for f in rows:
        n = str((f or {}).get("file") or "")
        if n.endswith((".tar.gz", ".sql.gz")):
            out.append({"file": n, "what": "Website files" if n == "website.tar.gz" else "Database " + n[:-7], "bytes": _int(f.get("size"))})
    return sorted(out, key=lambda x: (x["file"] != "website.tar.gz", x["file"]))


def backup_list(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    rows = _backups(panel)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for row, inside in zip(rows[:12], pool.map(lambda r: _contents(panel, r["id"]), rows[:12])):
            row["files"], row["bytes"] = inside, sum(x["bytes"] for x in inside)
    return {"backups": rows[:12], "more": max(0, len(rows) - 12), "job": _job(order_id, line_no), "weekly": _weekly(order_id, line_no)}


def _make(panel: Any, user: str, name: str, databases: bool = True) -> None:
    """Website files as one archive, and each database as one file, together in
    a dated folder outside the web folder."""
    _folder(panel, user, name)
    base = f"/home/{user}/{KEPT}/{name}"
    panel.api2(user, "Fileman", "fileop", op="compress", sourcefiles=f"/home/{user}/public_html",
               destfiles=f"{base}/website.tar.gz", metadata="tar.gz", doubledecode="0")
    if databases:
        for d in panel.uapi("Mysql", "list_databases").get("data") or []:
            db = str((d or {}).get("database") or "")
            if db:
                _said(panel.upload(f"{KEPT}/{name}", f"{db}.sql.gz", panel.raw(f"/getsqlbackup/{urllib.parse.quote(db)}.sql.gz", 300_000_000)), "copy a database")
    if not any(x["file"] == "website.tar.gz" and x["bytes"] > 0 for x in _contents(panel, name)):
        raise ManageError("The copy of your website files did not finish. Check that you have enough free space, then try again.")


def _job(order_id: Any, line_no: Any) -> dict[str, Any] | None:
    """What is running for this website, or how the last job ended."""
    with _store() as con:
        row = con.execute("SELECT what, state, said, at FROM tool_jobs WHERE site=?", (f"{order_id}/{line_no}",)).fetchone()
    if not row or row["state"] == "idle":
        return None
    age = time.time() - row["at"]
    if row["state"] == "working" and age > 90:                 # its worker beats every 20 seconds while alive
        return {"what": row["what"], "state": "failed", "said": "That was interrupted before it finished. Nothing was lost. Please start it again."}
    if row["state"] != "working" and age > 900:
        return None
    return {"what": row["what"], "state": row["state"], "said": row["said"]}


def _work(order_id: Any, line_no: Any, what: str, job: Callable[[], str], wait: bool) -> None:
    """Runs a long job behind the page. One at a time for each website."""
    site, now = f"{order_id}/{line_no}", int(time.time())
    with _store() as con:
        con.execute("INSERT OR IGNORE INTO tool_jobs (site, what, state, said, at) VALUES (?,?,'idle','',0)", (site, what))
        mine = con.execute("UPDATE tool_jobs SET what=?, state='working', said='', at=? WHERE site=? AND (state!='working' OR at<?)",
                           (what, now, site, now - 90)).rowcount
    if not mine:
        raise ManageError("Something is already running for this website. It will be finished in a few minutes.")

    def run() -> None:
        over = threading.Event()

        def beat() -> None:
            while not over.wait(20):
                with _store() as con:
                    con.execute("UPDATE tool_jobs SET at=? WHERE site=? AND state='working'", (int(time.time()), site))
        threading.Thread(target=beat, daemon=True, name="job-beat").start()
        try:
            state, said = "done", job()
        except ManageError as exc:
            state, said = "failed", str(exc)
        except Exception as exc:                                # noqa: BLE001
            log.exception("job failed: %s", type(exc).__name__)
            state, said = "failed", "That did not finish. Send us a message from Support and we will look at it."
        finally:
            over.set()
        forget(order_id, line_no)
        with _store() as con:
            con.execute("UPDATE tool_jobs SET state=?, said=?, at=? WHERE site=?", (state, said, int(time.time()), site))
    if wait:
        run()
    else:
        threading.Thread(target=run, daemon=True, name="tools-job").start()


def job_view(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    order, _, _ = manage._find(email, order_id, line_no)
    return {"job": _job(order["id"], int(line_no))}


def backup_make(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    used, most = _usage(panel).get("disk_usage", (0, 0))
    if most and used > most * 0.9:
        raise ManageError("Your storage is almost full, so there is no room for a backup. Remove some files or old backups, or move to a larger plan.")

    def job() -> str:
        _make(panel, user, _stamp())
        return "Your backup is ready."
    _work(order_id, line_no, "backup", job, _dry(panel))
    return backup_list(email, order_id, line_no, {}, synergy)


def _one_backup(panel: Any, b: dict[str, Any]) -> tuple[str, str]:
    name, file = str(b.get("id") or ""), str(b.get("file") or "")
    if not re.fullmatch(r"\d{8}-\d{6}(-before-restore|-before-removing|-weekly)?", name) or not re.fullmatch(r"[A-Za-z0-9_]+\.(tar|sql)\.gz", file):
        raise ManageError("That backup was not found.")
    if file not in [x["file"] for x in _contents(panel, name)]:
        raise ManageError("That backup was not found.")
    return name, file


def backup_restore(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Puts one part of a backup back, after copying how things are now."""
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    name, file = _one_backup(panel, b)

    def job() -> str:
        safe = _stamp() + "-before-restore"
        _make(panel, user, safe, databases=file != "website.tar.gz")
        full = f"/home/{user}/{KEPT}/{name}/{file}"
        if file == "website.tar.gz":
            panel.api2(user, "Fileman", "fileop", op="extract", sourcefiles=full, destfiles=f"/home/{user}", doubledecode="0")
        else:
            _said(panel.uapi("Backup", "restore_databases", backup=full), "bring that database back")
        what = "Your website files are back as they were on " if file == "website.tar.gz" else f"The database {file[:-7]} is back as it was on "
        return what + _spoken(name) + ". A copy of how it was just before is in the list."
    _work(order_id, line_no, "restore", job, _dry(panel))
    return backup_list(email, order_id, line_no, {}, synergy)


def backup_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Moves a backup the customer no longer wants to the hosting's bin."""
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    name = str(b.get("id") or "")
    if name not in [x["id"] for x in _backups(panel)]:
        raise ManageError("That backup was not found.")
    panel.api2(user, "Fileman", "fileop", op="trash", sourcefiles=f"/home/{user}/{KEPT}/{name}", doubledecode="0")
    forget(order_id, line_no)
    return backup_list(email, order_id, line_no, {}, synergy)


# Weekly backups. On for every website unless its owner switches them off. Made
# at night, kept in the same place as the owner's own, and the two latest are
# kept. Only copies this very routine made are ever cleared away; anything the
# owner made, and every copy from before a restore, stays until they remove it.

KEEP_WEEKLY = 2


def _weekly(order_id: Any, line_no: Any) -> dict[str, Any]:
    kept = _note(order_id, line_no, "weekly")
    return {"on": bool(kept.get("on", True)), "said": str(kept.get("said") or ""), "tried": _int(kept.get("tried"))}


def weekly_set(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    _open(email, order_id, line_no, synergy)
    _note(order_id, line_no, "weekly", dict(_weekly(order_id, line_no), on=bool(b.get("on")), said=""))
    return backup_list(email, order_id, line_no, {}, synergy)


def weekly_one(email: str, order_id: str, line_no: int, synergy: Any) -> str:
    """One website's weekly backup. Returns what happened, in a few words."""
    now = _weekly(order_id, line_no)
    if not now["on"] or now["tried"] > time.time() - 6.5 * 86400:
        return "not due"
    panel, _ = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    rows = [r for r in _backups(panel) if r["id"].endswith("-weekly")]
    used, most = _usage(panel).get("disk_usage", (0, 0))
    held = sum(x["bytes"] for r in _backups(panel) for x in _contents(panel, r["id"]))
    if most and used + max(0, used - held) > most * 0.95:       # a copy could be as large as the site itself
        _note(order_id, line_no, "weekly", {"on": True, "tried": int(time.time()), "said": "The last weekly backup was skipped: there was not enough free storage for it."})
        return "no room"

    def job() -> str:
        _make(panel, user, _stamp() + "-weekly")
        for old in rows[KEEP_WEEKLY - 1:]:
            if re.fullmatch(r"\d{8}-\d{6}-weekly", old["id"]):
                panel.api2(user, "Fileman", "fileop", op="unlink", sourcefiles=f"/home/{user}/{KEPT}/{old['id']}", doubledecode="0")
        return "Your weekly backup is ready."
    try:
        _work(order_id, line_no, "weekly", job, True)
    except ManageError:
        return "busy"
    end = _job(order_id, line_no) or {}
    ok = end.get("state") == "done"
    _note(order_id, line_no, "weekly", {"on": True, "tried": int(time.time()), "said": "" if ok else "The last weekly backup did not finish. We will try again next week, or press Back up now."})
    return "made" if ok else "failed"


def weekly_round(synergy: Any) -> dict[str, int]:
    """Goes once through every paid website. Called at night by the server."""
    with pipeline.db() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM orders WHERE state = 'active' ORDER BY created").fetchall()]
    tally: dict[str, int] = {}
    for oid in ids:
        order = pipeline.get_order(oid) or {}
        for i, line in enumerate(order.get("lines") or []):
            if line.get("type") != "hosting":
                continue
            try:
                how = weekly_one(str(order["email"]).lower(), oid, i, synergy)
            except Exception as exc:                               # noqa: BLE001  one site's trouble never stops the others
                log.warning("weekly backup %s/%s: %s", oid, i, type(exc).__name__)
                how = "failed"
            tally[how] = tally.get(how, 0) + 1
    return tally


def ticket(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """A one-time address for a download, so the browser can save a large file
    by itself. It works once, for two minutes."""
    panel, domain = _open(email, order_id, line_no, synergy)
    if b.get("id"):
        name, file = _one_backup(panel, b)
        path, save = f"{KEPT}/{name}/{file}", f"{domain}-{name}-{file}"
    else:
        path = hostpanel._path(b.get("path"))
        save = path.rsplit("/", 1)[-1]
    code = secrets.token_urlsafe(24)
    with _store() as con:
        con.execute("DELETE FROM tool_tickets WHERE expires < ?", (int(time.time()),))
        con.execute("INSERT INTO tool_tickets (code, expires, held) VALUES (?,?,?)",
                    (hashlib.sha256(code.encode()).hexdigest(), int(time.time()) + 120, json.dumps([email, str(order_id), int(line_no), path, save])))
    return {"ticket": code}


def redeem(code: str, synergy: Any) -> tuple[str, int, Any]:
    known = hashlib.sha256(str(code or "").encode()).hexdigest()
    with _store() as con:
        row = con.execute("SELECT held FROM tool_tickets WHERE code=? AND expires>=?", (known, int(time.time()))).fetchone()
        used = con.execute("DELETE FROM tool_tickets WHERE code=?", (known,)).rowcount
    if not row or not used:
        raise ManageError("That download link has run out. Go back and press Download again.")
    email, order_id, line_no, path, save = json.loads(row["held"])
    panel, _ = _open(email, order_id, line_no, synergy)
    size, pieces = panel.stream(f"/home/{_user(email, order_id, line_no, synergy)}/{path}")
    return save, size, pieces


# ------------------------------------------------------------------------ FTP

def ftp_list(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    got = _together({"rows": lambda: panel.uapi("Ftp", "list_ftp", include_acct_types="main|sub").get("data") or [],
                     "names": lambda: _domains(panel)})
    if got["rows"] is None:
        raise ManageError("We could not read your FTP logins just now. Try again in a moment.")
    ip = str(((got["names"] or {}).get("main_domain") or {}).get("ip") or "")
    rows = []
    for r in got["rows"]:
        kind, name = str(r.get("type") or ""), str(r.get("user") or "")
        if kind == "main":
            rows.insert(0, {"user": name, "main": True, "folder": "Everything"})
        elif name and kind == "sub":
            place = re.sub(r"^/home\d*/[^/]+/?", "", str(r.get("homedir") or "")).strip("/")
            rows.append({"user": name if "@" in name else f"{name}@{domain}", "main": False, "folder": place or "Everything"})
    return {"logins": rows, "server": ip or domain, "port": 21, "domain": domain}


def _ftp_name(b: dict[str, Any]) -> str:
    name = str(b.get("user") or "").strip().lower().split("@")[0]
    if not re.fullmatch(r"[a-z0-9]([a-z0-9._-]{0,24}[a-z0-9])?", name):
        raise ManageError("Use letters, numbers, dots or dashes for the login name.")
    return name


def ftp_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    name = _ftp_name(b)
    folder = hostpanel._path(b.get("folder"))
    _said(panel.uapi("Ftp", "add_ftp", user=name, domain=domain, **{"pass": _secret(b)}, homedir=folder, quota="0", disallowdot="0"), "create that login")
    forget(order_id, line_no)
    return dict(ftp_list(email, order_id, line_no, {}, synergy), made=f"{name}@{domain}")


def ftp_password(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    _said(panel.uapi("Ftp", "passwd", user=_ftp_name(b), domain=domain, **{"pass": _secret(b)}), "change that password")
    return {"ok": True}


def ftp_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Removes the login only. The files it could reach stay where they are."""
    panel, domain = _open(email, order_id, line_no, synergy)
    _said(panel.uapi("Ftp", "delete_ftp", user=_ftp_name(b), domain=domain, destroy="0"), "remove that login")
    forget(order_id, line_no)
    return ftp_list(email, order_id, line_no, {}, synergy)


# -------------------------------------------------------- domains on this site

_NAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")


def _mine(email: str, name: str) -> tuple[str, int] | None:
    """The order and line of a domain this customer registered with us."""
    import accounts
    import names
    for order in accounts._orders_for(email):
        if order["state"] not in manage.LIVE:
            continue
        built = {str(r.get("line")) for r in order.get("results", []) if r.get("state") == "done"}
        for i, line in enumerate(order["lines"]):
            if str(line.get("domain") or "").lower() == name and str(i) in built and (
                    line.get("type") == "domain" or (line.get("type") == "transfer" and names.move_state(order["id"], i) == "here")):
                return order["id"], i
    return None


def _ours(email: str, name: str, synergy: Any) -> bool | str:
    """Whether one press can change this name's records. True when they are kept
    here. For a name registered with us whose records are kept at another
    company, where its own page is ("order/line"), so the owner can be sent
    there to bring them over. False for every other name."""
    found = _mine(email, name)
    if not found:
        return False
    try:
        return _kept(f"records:{name}", 120, lambda: bool(manage.domain_view(email, *found, synergy)["dns"])) or f"{found[0]}/{found[1]}"
    except ManageError:
        return f"{found[0]}/{found[1]}"


def forget_name(name: str) -> None:
    _SEEN.pop(f"records:{name}", None)


def _parent(name: str, roots: list[str]) -> str:
    """Which of this website's domains an address such as shop.example.com is a part of."""
    return next((r for r in sorted(roots, key=len, reverse=True) if name.endswith("." + r)), "")


def domains_view(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    from catalogue import PLANS
    _, line, _ = manage._find(email, order_id, line_no)
    panel, domain = _open(email, order_id, line_no, synergy)
    got = _together({"names": lambda: _domains(panel), "hosts": lambda: panel.uapi("SSL", "installed_hosts").get("data") or [], "made": lambda: _made_of(panel)})
    if got["names"] is None:
        raise ManageError("We could not read your domains just now. Try again in a moment.")
    names, ip = got["names"], str((got["names"].get("main_domain") or {}).get("ip") or "")
    covered = set()
    for h in got["hosts"] or []:
        cert = (h or {}).get("certificate") or {}
        if not _int(cert.get("is_self_signed")) and _int(cert.get("not_after")) > time.time():
            covered |= {str(d).lower() for d in cert.get("domains") or []}
    root = str((names.get("main_domain") or {}).get("documentroot") or "")
    roots = _mail_names(panel, domain)

    def row(name: str, kind: str, folder: str = "") -> dict[str, Any]:
        at = _at(panel, name)
        return {"name": name, "kind": kind, "folder": folder, "here": bool(ip) and at == ip, "points_to": at, "secure": name in covered,
                "ours": False if name.endswith(TEMP) or (ip and at == ip) else _ours(email, _parent(name, roots) if kind == "sub" else name, synergy),
                "parent": _parent(name, roots) if kind == "sub" else "", "temporary": name.endswith(TEMP)}

    def place(path: str) -> str:
        return path.split("/public_html", 1)[-1].strip("/") if "/public_html" in path else path.rsplit("/", 1)[-1]
    todo = [(domain, "main", "")] + [(str(a), "alias", "") for a in names.get("parked_domains") or []]
    for a in names.get("addon_domains") or []:
        todo.append((str(a.get("domain") or ""), "site", place(str(a.get("documentroot") or ""))))
    for a in names.get("sub_domains") or []:
        if str(a.get("documentroot") or "") != root:
            todo.append((str(a.get("domain") or ""), "sub", place(str(a.get("documentroot") or ""))))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(lambda t: row(*t), todo))
    if any(r["here"] and not r["secure"] for r in rows) and hostpanel._RETRIED.get(f"names/{order_id}/{line_no}", 0) < time.time() - 900:
        hostpanel._RETRIED[f"names/{order_id}/{line_no}"] = time.time()
        try:
            panel.uapi("SSL", "start_autossl_check")            # a name that has only just started pointing here has no padlock yet
        except ManageError:
            pass
    plan = PLANS.get(str(line.get("plan_id") or ""))
    return {"domains": rows, "ip": ip, "kind": (got["made"] or {}).get("kind", "unknown"), "sites": {"used": 1 + sum(1 for r in rows if r["kind"] == "site"), "limit": plan.sites if plan else 1}}


def domain_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    from catalogue import PLANS
    _, line, _ = manage._find(email, order_id, line_no)
    panel, domain = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    kind = str(b.get("kind") or "alias")
    name = re.sub(r"^(https?://)?(www\.)?", "", str(b.get("name") or "").strip().lower()).split("/")[0].rstrip(".")
    if kind == "sub":
        parent = str(b.get("root") or domain).strip().lower()
        first = name[:-len(parent) - 1] if name.endswith("." + parent) else name
        if parent not in _mail_names(panel, domain):
            raise ManageError("Add that domain to this website first.")
        if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?", first) or first in ("www", "mail", "webmail", "ftp"):
            raise ManageError("Use letters, numbers and dashes for the first part, such as shop." if first not in ("www", "mail", "webmail", "ftp") else f"{first} is already in use on every domain. Choose another word.")
        folder = hostpanel._path("public_html/" + (str(b.get("folder") or "").strip("/") or first))
        _said(panel.uapi("SubDomain", "addsubdomain", domain=first, rootdomain=parent, dir=folder), "add that address")
        full, found = f"{first}.{parent}", _mine(email, parent)
        if parent.endswith(TEMP):
            _point_temp_name(full, panel, synergy)
        elif found:                                             # its DNS is ours too, so the address can work by itself
            try:
                _point_one(email, found, full, str((_domains(panel).get("main_domain") or {}).get("ip") or ""), synergy)
            except ManageError as exc:
                log.info("part of a domain not pointed: %s", exc)
    else:
        if not _NAME.fullmatch(name) or name == "hostral.com.au" or name.endswith(".hostral.com.au"):
            raise ManageError("Enter the domain name, such as yourbusiness.com.au.")
        if kind == "site":
            plan, now = PLANS.get(str(line.get("plan_id") or "")), _domains(panel)
            if plan and 1 + len(now.get("addon_domains") or []) >= plan.sites:
                raise ManageError(f"Your plan has room for {plan.sites} website" + ("" if plan.sites == 1 else "s") + ". Move to a larger plan to add another.")
            reply = panel.api2(user, "AddonDomain", "addaddondomain", newdomain=name, subdomain=re.sub(r"[^a-z0-9]", "", name)[:40], dir=f"public_html/{name}")
        else:
            reply = panel.api2(user, "Park", "park", domain=name)
        if reply and not _int(reply[0].get("result")):
            text = re.sub(r"<[^>]+>|\(XID [^)]*\)", " ", str(reply[0].get("reason") or "")).strip()
            log.info("domain not added: %s", text[:200])
            raise ManageError("That domain is already on another hosting account here. Remove it there first, or send us a message from Support."
                              if re.search(r"already (exists|configured|owned)|in use", text, re.I) else "Your hosting did not accept that domain. Check the spelling, or send us a message from Support.")
        if b.get("point") and _ours(email, name, synergy) is True:
            _point(email, name, panel, synergy)
    forget(order_id, line_no)
    try:
        panel.uapi("SSL", "start_autossl_check")
    except ManageError:
        pass
    return domains_view(email, order_id, line_no, {}, synergy)


def _point_temp_name(name: str, panel: Any, synergy: Any) -> None:
    ip = str((_domains(panel).get("main_domain") or {}).get("ip") or "")
    if ip:
        try:
            synergy.call("addDNSRecord", domainName="hostral.com.au", recordName=name, recordType="A", recordContent=ip, recordTTL=3600, recordPrio=0)
        except Exception as exc:                            # noqa: BLE001
            log.warning("temporary address %s: record not added: %s", name, exc)


def _unpoint_temp_name(name: str, synergy: Any) -> None:
    """Removes the one record made for a part of a temporary address."""
    if not re.fullmatch(r"[a-z0-9-]+\.site-[0-9a-f]{6}" + re.escape(TEMP), name):
        return
    try:
        for r in manage._records(synergy.call("listDNSZone", domainName="hostral.com.au")):
            if str(r["name"]).lower().rstrip(".") == name and r["type"] == "A":
                synergy.call("deleteDNSRecord", domainName="hostral.com.au", recordID=str(r["id"]))
    except Exception as exc:                                # noqa: BLE001
        log.warning("temporary address %s: record not removed: %s", name, exc)


def _point(email: str, name: str, panel: Any, synergy: Any) -> None:
    """Points a domain registered with us at this hosting: @ and www only.
    Mail records and anything else are left alone."""
    found = _mine(email, name)
    ip = str((_domains(panel).get("main_domain") or {}).get("ip") or "")
    if not found or not ip:
        raise ManageError("We could not point that domain here by itself. Use the address shown and set it by hand.")
    for host in (name, "www." + name):
        _point_one(email, found, host, ip, synergy)


def _point_one(email: str, found: tuple[str, int], host: str, ip: str, synergy: Any) -> None:
    """One A record, replacing whatever A or CNAME that exact name has now."""
    now = manage.domain_view(email, *found, synergy)
    if not now.get("dns") or not ip:
        raise ManageError("That domain's DNS is not managed here. Set an A record where it is managed.")
    have = [r for r in now["records"] if str(r["name"]).lower().rstrip(".") == host and r["type"] in ("A", "CNAME")]
    same = [r for r in have if r["type"] == "A"]
    for r in have:
        if r["type"] == "CNAME":
            manage.dns_delete(email, *found, r["id"], synergy)
    manage.dns_save(email, *found, {"type": "A", "name": host, "content": ip, "ttl": 3600, **({"id": same[0]["id"]} if same else {})}, synergy)


def domain_point(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    name = str(b.get("name") or "").strip().lower()
    now, roots = _domains(panel), _mail_names(panel, _open(email, order_id, line_no, synergy)[1])
    if name in [str(a.get("domain")) for a in now.get("sub_domains") or []]:
        found = _mine(email, _parent(name, roots))
        if not found:
            raise ManageError("That domain's DNS is not managed here. Set an A record where it is managed.")
        _point_one(email, found, name, str((now.get("main_domain") or {}).get("ip") or ""), synergy)
    elif name in roots:
        _point(email, name, panel, synergy)
    else:
        raise ManageError("Add that domain to this website first.")
    forget(order_id, line_no)
    return domains_view(email, order_id, line_no, {}, synergy)


def domain_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Takes a name off this website. Its files stay in their folder, and a
    domain registered with us stays registered."""
    panel, domain = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)
    name, now = str(b.get("name") or "").strip().lower(), _domains(panel)
    if name in [str(x) for x in now.get("parked_domains") or []]:
        reply = panel.api2(user, "Park", "unpark", domain=name)
    elif name in [str(a.get("domain")) for a in now.get("addon_domains") or []]:
        row = next(a for a in now["addon_domains"] if str(a.get("domain")) == name)
        reply = panel.api2(user, "AddonDomain", "deladdondomain", domain=name, subdomain=str(row.get("servername") or "").replace("." + domain, "_" + domain))
    elif name in [str(a.get("domain")) for a in now.get("sub_domains") or []]:
        reply = panel.api2(user, "SubDomain", "delsubdomain", domain=name)
    else:
        raise ManageError("That name was not found on this website.")
    if reply and "result" in reply[0] and not _int(reply[0].get("result")):
        raise ManageError("Your hosting did not accept that. Send us a message from Support and we will do it for you.")
    _unpoint_temp_name(name, synergy)
    forget(order_id, line_no)
    return domains_view(email, order_id, line_no, {}, synergy)


def https_only(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Send every visitor to the secure address, or stop doing so."""
    panel, domain = _open(email, order_id, line_no, synergy)
    on = bool(b.get("on"))
    if on and (hostpanel._ssl(panel) or {}).get("state") != "on":
        raise ManageError("Your certificate has to be on first, or visitors would see a warning.")
    names = [domain] + [str(a) for a in _domains(panel).get("parked_domains") or []]
    _said(panel.uapi("SSL", "toggle_ssl_redirect_for_domains", domains=",".join(names), state="1" if on else "0"), "change that")
    forget(order_id, line_no)
    return {"on": on}


# ---------------------------------------------------- redirects and forwarding

def redirects_list(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    reply = panel.uapi("Mime", "list_redirects")
    _said(reply, "read your redirects")
    out = []
    for r in reply.get("data") or []:
        source, target = str(r.get("source") or r.get("sourceurl") or ""), str(r.get("targeturl") or r.get("destination") or "")
        if target:
            out.append({"from": source or "/", "to": target, "lasting": str(r.get("type") or r.get("kind") or "").startswith(("perm", "301")),
                        "domain": str(r.get("domain") or domain), "root": str(r.get("docroot") or "")})
    return {"redirects": out, "domain": domain}


def redirect_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    source = "/" + str(b.get("from") or "").strip().split("://")[-1].split("/", 1)[-1].lstrip("/") if "/" in str(b.get("from") or "") else "/" + str(b.get("from") or "").strip()
    target = str(b.get("to") or "").strip()
    if not re.fullmatch(r"/[A-Za-z0-9._~/-]{1,200}", source):
        raise ManageError("Enter the old page's address, such as /old-page.")
    if not re.fullmatch(r"https?://[^\s\"'<>\\]{4,500}", target):
        raise ManageError("Enter the full new address, starting with https://.")
    _said(panel.uapi("Mime", "add_redirect", domain=domain, src=source, redirect=target,
                     type="permanent" if b.get("lasting", True) else "temp", redirect_wildcard="0", redirect_www="0"), "add that redirect")
    return redirects_list(email, order_id, line_no, {}, synergy)


def redirect_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    row = next((r for r in redirects_list(email, order_id, line_no, {}, synergy)["redirects"] if r["from"] == str(b.get("from") or "")), None)
    if not row:
        raise ManageError("That redirect was not found.")
    fields = {"domain": row["domain"], "src": row["from"]}
    if row["root"]:
        fields["docroot"] = row["root"]
    _said(panel.uapi("Mime", "delete_redirect", **fields), "remove that redirect")
    return redirects_list(email, order_id, line_no, {}, synergy)


def _mail_names(panel: Any, main: str) -> list[str]:
    now = _domains(panel)
    return [main] + [str(a) for a in now.get("parked_domains") or []] + [str(a.get("domain") or "") for a in now.get("addon_domains") or []]


def _mail_records(panel: Any, name: str, ip: str) -> list[dict[str, Any]]:
    """The records a domain needs for its email to arrive and be trusted, and
    whether each one is already in place."""
    dkim = next(iter(panel.uapi("EmailAuth", "validate_current_dkims", domain=name).get("data") or []), {})
    text = [t for t in _ask_dns(panel, name, "TXT") if t.lower().startswith("v=spf1")]
    mx = [m.split()[-1].lower().rstrip(".") for m in _ask_dns(panel, name, "MX") if m.split()]
    here = f"mail.{name}"
    out = [{"id": "mx", "type": "MX", "name": "@", "content": here, "prio": 0, "why": "Delivers mail to your addresses here",
            "ok": here in mx or name in mx, "now": ", ".join(mx)[:200]},
           {"id": "a", "type": "A", "name": "mail", "content": ip, "prio": 0, "why": "Says where the mail server is", "ok": bool(ip) and _at(panel, here) == ip, "now": ""}]
    spf = f"v=spf1 a mx ip4:{ip} ~all"
    out.append({"id": "spf", "type": "TXT", "name": "@", "content": spf, "prio": 0, "why": "Tells other mail services that we may send for you",
                "ok": any(f"ip4:{ip}" in t for t in text), "now": " ".join(text)[:300]})
    if dkim.get("expected"):
        out.append({"id": "dkim", "type": "TXT", "name": "default._domainkey", "content": str(dkim["expected"]), "prio": 0,
                    "why": "Signs your mail so it is not mistaken for spam", "ok": str(dkim.get("state") or "").upper() == "VALID", "now": ""})
    return out


def mail_view(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    got = _together({"boxes": lambda: panel.uapi("Email", "list_pops_with_disk").get("data") or [], "names": lambda: _domains(panel)})
    if got["boxes"] is None or got["names"] is None:
        raise ManageError("We could not read your email addresses just now. Try again in a moment.")
    names, ip = _mail_names(panel, domain), str((got["names"].get("main_domain") or {}).get("ip") or "")
    own = [n for n in names if not n.endswith(TEMP)]
    more = _together({**{"f:" + n: (lambda n=n: panel.uapi("Email", "list_forwarders", domain=n).get("data") or []) for n in names},
                      **{"r:" + n: (lambda n=n: _kept(_key(order_id, line_no, "mail:" + n), 120, lambda: _mail_records(panel, n, ip), str(b.get("fresh") or "") == "1")) for n in own}})
    forwards = [{"from": str(r.get("dest") or ""), "to": str(r.get("forward") or "")} for n in names for r in more.get("f:" + n) or [] if "@" in str(r.get("forward") or "")]
    return {"domain": domain, "server": _server(panel) or domain,
            "mailboxes": [{"address": str(x.get("email") or ""), "used": str(x.get("humandiskused") or "").replace("\u00a0", " ")} for x in got["boxes"]
                          if isinstance(x, dict) and "@" in str(x.get("email") or "")],
            "forwards": forwards,
            "domains": [{"name": n, "temporary": n.endswith(TEMP), "ours": False if n.endswith(TEMP) else _ours(email, n, synergy), "records": more.get("r:" + n) or []} for n in names]}


def _server(panel: Any) -> str:
    return "mail.example.net" if _dry(panel) else str(getattr(panel, "_host", "")).split(":")[0]


def _address(panel: Any, main: str, value: Any) -> tuple[str, str]:
    """Splits an address, and refuses one at a domain that is not on this site."""
    text = str(value or "").strip().lower()
    local, _, name = text.partition("@")
    name = name or main
    if name not in _mail_names(panel, main):
        raise ManageError("Add that domain to this website first.")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9._-]{0,62}[a-z0-9])?", local):
        raise ManageError("Use letters, numbers, dots or dashes for the name before the @.")
    return local, name


def mail_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    local, name = _address(panel, domain, b.get("address"))
    _said(panel.uapi("Email", "add_pop", email=local, domain=name, password=_secret(b), quota="0"), "create that address")
    forget(order_id, line_no)
    _tell_webmail(panel, domain, order_id, line_no)
    return dict(mail_view(email, order_id, line_no, {}, synergy), made=f"{local}@{name}")


def mail_password(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    local, name = _address(panel, domain, b.get("address"))
    _said(panel.uapi("Email", "passwd_pop", email=local, domain=name, password=_secret(b)), "change that password")
    return {"ok": True}


def mail_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Only at the owner's request, with the address typed to confirm."""
    panel, domain = _open(email, order_id, line_no, synergy)
    local, name = _address(panel, domain, b.get("address"))
    if str(b.get("confirm") or "").strip().lower() != f"{local}@{name}":
        raise ManageError("Type the full address to confirm.")
    _said(panel.uapi("Email", "delete_pop", email=local, domain=name), "remove that address")
    forget(order_id, line_no)
    return mail_view(email, order_id, line_no, {}, synergy)


def mail_fix(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Puts the missing mail records on a domain registered with us. Where mail
    already goes somewhere else, it asks first."""
    panel, domain = _open(email, order_id, line_no, synergy)
    name = str(b.get("name") or "").strip().lower()
    found = _mine(email, name)
    if name not in _mail_names(panel, domain) or not found:
        raise ManageError("That domain's records are not managed here. Copy the records shown to where you manage them.")
    ip = str((_domains(panel).get("main_domain") or {}).get("ip") or "")
    now = manage.domain_view(email, *found, synergy)
    if not now.get("dns"):
        raise ManageError("That domain's records are not managed here. Copy the records shown to where you manage them.")
    have = now["records"]
    others = [r for r in have if r["type"] == "MX" and str(r["name"]).lower().rstrip(".") == name and str(r["content"]).lower().rstrip(".") not in (f"mail.{name}", name)]
    if others and not b.get("move"):
        raise ManageError("Mail for this domain goes to another service now (" + str(others[0]["content"]) + "). Tick the box to move it here.")
    for r in _mail_records(panel, name, ip):
        if r["ok"]:
            continue
        host = name if r["name"] == "@" else f"{r['name']}.{name}"
        mine = [x for x in have if x["type"] == r["type"] and str(x["name"]).lower().rstrip(".") == host]
        if r["id"] == "spf":
            mine = [x for x in mine if "v=spf1" in str(x["content"]).lower()]
            if mine and "ip4:" + ip not in str(mine[0]["content"]):                 # keep whoever else may send, and add us
                old = str(mine[0]["content"]).strip().strip('"')
                r = dict(r, content=re.sub(r"^v=spf1", f"v=spf1 ip4:{ip}", old, flags=re.I))
        if r["id"] == "mx":
            for x in others:
                manage.dns_delete(email, *found, x["id"], synergy)
            mine = []
        manage.dns_save(email, *found, {"type": r["type"], "name": host, "content": r["content"], "ttl": 3600, "prio": r["prio"] or 10,
                                        **({"id": mine[0]["id"]} if mine else {})}, synergy)
    forget(order_id, line_no)
    return mail_view(email, order_id, line_no, {"fresh": "1"}, synergy)


def _tell_webmail(panel: Any, main: str, order_id: Any, line_no: Any) -> None:
    """Hostral Mail has to know which server holds each domain's mailboxes, so
    the domains of a website that has any are written down with its server."""
    server, site = _server(panel), f"{order_id}/{int(line_no)}"
    if not re.fullmatch(r"[a-z0-9.-]{4,200}", server):
        return
    try:
        names = [n.lower() for n in _mail_names(panel, main) if _NAME.fullmatch(n.lower())]
        with _store() as con:
            con.execute("DELETE FROM tool_mail_names WHERE site=?", (site,))
            con.executemany("INSERT INTO tool_mail_names (domain, site, server) VALUES (?,?,?) ON CONFLICT(domain) DO UPDATE SET site=excluded.site, server=excluded.server",
                            [(n, site, server) for n in names])
        write_mail_map()
    except (sqlite3.Error, ManageError) as exc:
        log.warning("webmail list not updated: %s", type(exc).__name__)


def _bought_boxes() -> set[str]:
    """Addresses bought as mailboxes of their own. They live on the mail
    platform even when their domain also belongs to a website here."""
    with pipeline.db() as con:
        rows = con.execute("SELECT lines_json FROM orders WHERE state IN ('paid','provisioning','active','partial','suspended')").fetchall()
    return {str(x["address"]).lower() for r in rows for x in json.loads(r["lines_json"] or "[]") if x.get("type") == "item" and x.get("address")}


def write_mail_map() -> None:
    """The list Hostral Mail reads at sign-in: which server each website's
    domain is on, and which addresses are not there. A second, plainer list
    tells its relay which servers to hold connections to. No passwords."""
    folder = os.path.join(os.path.dirname(pipeline.DB_PATH) or ".", "webmail")
    with _TELLING:
        with _store() as con:
            domains = {r["domain"]: r["server"] for r in con.execute("SELECT domain, server FROM tool_mail_names").fetchall()}
            con.executemany("INSERT OR IGNORE INTO tool_mail_servers (server) VALUES (?)", [(x,) for x in sorted(set(domains.values()))])
            ports = {r["server"]: 1200 + r["id"] for r in con.execute("SELECT id, server FROM tool_mail_servers").fetchall() if r["server"] in domains.values()}
        lists = {"domains.json": json.dumps({"domains": domains, "ports": ports,
                                             "platform": sorted(a for a in _bought_boxes() if a.partition("@")[2] in domains)}, sort_keys=True),
                 "servers.txt": "".join(f"{port} {server}\n" for server, port in sorted(ports.items(), key=lambda x: x[1]))}
        try:
            os.makedirs(folder, mode=0o755, exist_ok=True)
            for name, fresh in lists.items():
                path = os.path.join(folder, name)
                try:
                    with open(path, encoding="utf-8") as f:
                        if f.read() == fresh:
                            continue
                except OSError:
                    pass
                with open(path + ".new", "w", encoding="utf-8") as f:
                    f.write(fresh)
                os.chmod(path + ".new", 0o644)                    # the webmail and the relay run as other users
                os.replace(path + ".new", path)
        except OSError as exc:
            log.warning("webmail list not written: %s", type(exc).__name__)


def mail_home(address: str) -> tuple[str, Callable[[str], None]] | None:
    """For an address that lives on a website's server: that server, and a way
    to set its password. None for addresses on the mail platform."""
    address = address.strip().lower()
    local, _, name = address.partition("@")
    with _store() as con:
        row = con.execute("SELECT site, server FROM tool_mail_names WHERE domain=?", (name,)).fetchone()
    if not row or address in _bought_boxes():
        return None
    order_id, _, line_no = row["site"].partition("/")
    owner = str((pipeline.get_order(order_id) or {}).get("email") or "").lower()

    def change(new: str) -> None:
        from synergy import Synergy
        panel, _ = _open(owner, order_id, line_no, Synergy.from_env())
        _said(panel.uapi("Email", "passwd_pop", email=local, domain=name, password=new), "change that password")
    return row["server"], change


# --------------------------------------- mailboxes bought on their own: their records

def _look_up(synergy: Any, name: str, kind: str) -> list[str]:
    if getattr(synergy, "dry_run", False):
        import pretend
        return pretend.dns(name, kind)
    return _dns(name, kind)


def _box_records(synergy: Any, name: str) -> list[dict[str, Any]]:
    from catalogue import MAIL_SERVER
    mx = [m.split()[-1].lower().rstrip(".") for m in _look_up(synergy, name, "MX") if m.split()]
    text = [t for t in _look_up(synergy, name, "TXT") if t.lower().startswith("v=spf1")]
    out = [{"id": f"mx{i}", "type": "MX", "name": "@", "content": f"mx{i}.{MAIL_SERVER}", "prio": prio, "ok": f"mx{i}.{MAIL_SERVER}" in mx,
            "why": "Delivers mail to this mailbox" if i == 1 else "Takes over if the one above is busy"} for i, prio in ((1, 10), (2, 10), (3, 20), (4, 30))]
    out.append({"id": "spf", "type": "TXT", "name": "@", "content": f"v=spf1 include:spf.{MAIL_SERVER} ~all", "prio": 0,
                "ok": any(f"include:spf.{MAIL_SERVER}" in t for t in text), "why": "Tells other mail services that we may send for you"})
    return out


def _box(email: str, order_id: Any, line_no: Any) -> tuple[str, str]:
    _, line, _ = manage._find(email, order_id, line_no)
    address = str(line.get("address") or "").lower()
    if line.get("type") != "item" or "@" not in address:
        raise ManageError("That is not available for this service.")
    return address, address.partition("@")[2]


def box_view(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    from catalogue import MAIL_SERVER
    address, name = _box(email, order_id, line_no)
    away = [m.split()[-1].rstrip(".") for m in _look_up(synergy, name, "MX") if m.split() and not m.rstrip(".").lower().endswith("." + MAIL_SERVER)]
    return {"address": address, "domain": name, "ours": _ours(email, name, synergy), "server": MAIL_SERVER, "records": _box_records(synergy, name), "away": ", ".join(away)[:200]}


def box_fix(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Puts the records a bought mailbox needs on a domain registered with us."""
    from catalogue import MAIL_SERVER
    _, name = _box(email, order_id, line_no)
    found = _mine(email, name)
    now = manage.domain_view(email, *found, synergy) if found else {}
    if not found or not now.get("dns"):
        raise ManageError("That domain's records are not managed here. Copy the records shown to where you manage them.")
    here = [r for r in now["records"] if str(r["name"]).lower().rstrip(".") == name]
    others = [r for r in here if r["type"] == "MX" and not str(r["content"]).lower().rstrip(".").endswith("." + MAIL_SERVER)]
    if others and not b.get("move"):
        raise ManageError("Mail for this domain goes to another service now (" + str(others[0]["content"]) + "). Tick the box to move it here.")
    for r in others:
        manage.dns_delete(email, *found, r["id"], synergy)
    held = {str(r["content"]).lower().rstrip(".") for r in here if r["type"] == "MX"}
    for r in _box_records(synergy, name):
        if r["type"] == "MX" and r["content"] not in held:
            manage.dns_save(email, *found, {"type": "MX", "name": name, "content": r["content"], "ttl": 3600, "prio": r["prio"]}, synergy)
    spf = next((r for r in here if r["type"] == "TXT" and "v=spf1" in str(r["content"]).lower()), None)
    want = f"include:spf.{MAIL_SERVER}"
    if not spf or want not in str(spf["content"]):
        text = re.sub(r"^v=spf1", f"v=spf1 {want}", str(spf["content"]).strip().strip('"'), flags=re.I) if spf else f"v=spf1 {want} ~all"
        manage.dns_save(email, *found, {"type": "TXT", "name": name, "content": text, "ttl": 3600, **({"id": spf["id"]} if spf else {})}, synergy)
    return box_view(email, order_id, line_no, {}, synergy)


def forward_add(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    local, name = _address(panel, domain, b.get("from"))
    to = str(b.get("to") or "").strip().lower()
    if not re.fullmatch(r"[^@\s,;\"'<>]{1,64}@[a-z0-9.-]{3,250}\.[a-z]{2,24}", to):
        raise ManageError("Enter the email address to forward to.")
    if to == f"{local}@{name}":
        raise ManageError("An address cannot forward to itself.")
    _said(panel.uapi("Email", "add_forwarder", domain=name, email=local, fwdopt="fwd", fwdemail=to), "add that")
    return mail_view(email, order_id, line_no, {}, synergy)


def forward_remove(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    row = next((r for r in mail_view(email, order_id, line_no, {}, synergy)["forwards"] if r["from"] == b.get("from") and r["to"] == b.get("to")), None)
    if not row:
        raise ManageError("That was not found.")
    _said(panel.uapi("Email", "delete_forwarder", address=row["from"], forwarder=row["to"]), "remove that")
    return mail_view(email, order_id, line_no, {}, synergy)


# ------------------------------------------------------------------- the bin

def bin_list(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    notes = str((panel.uapi("Fileman", "get_file_content", dir=".trash", file=".trash_restore").get("data") or {}).get("content") or "")
    was = {}
    for row in notes.splitlines():
        name, sep, path = row.partition("=")
        if sep:
            was[name.strip()] = re.sub(r"^/home\d*/[^/]+/", "", path.strip())
    out = []
    for f in panel.uapi("Fileman", "list_files", dir=".trash", show_hidden="1").get("data") or []:
        name = str((f or {}).get("file") or "")
        if not name or name == ".trash_restore":
            continue
        when = _int(f.get("ctime") or f.get("mtime"))
        out.append({"name": name, "dir": str(f.get("type")) == "dir", "size": "" if str(f.get("type")) == "dir" else str(f.get("humansize") or "").replace("\u00a0", " "),
                    "at": when, "when": datetime.fromtimestamp(when, SYDNEY).strftime("%Y-%m-%d") if when else "", "was": was.get(name, "")})
    return {"files": sorted(out, key=lambda x: -x["at"])[:200]}


def bin_restore(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, _ = _open(email, order_id, line_no, synergy)
    user, name = _user(email, order_id, line_no, synergy), str(b.get("name") or "")
    if name not in [f["name"] for f in bin_list(email, order_id, line_no, {}, synergy)["files"]]:
        raise ManageError("That is not in the bin.")
    rows = panel.api2(user, "Fileman", "fileop", op="restorefile", sourcefiles=f"/home/{user}/.trash/{name}", doubledecode="0")
    if rows and "result" in rows[0] and not _int(rows[0].get("result")):
        raise ManageError("That could not be put back. The folder it came from may be gone.")
    forget(order_id, line_no)
    return bin_list(email, order_id, line_no, {}, synergy)


def bin_empty(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """For good, so only with the word typed."""
    panel, _ = _open(email, order_id, line_no, synergy)
    if str(b.get("confirm") or "").strip().lower() != "empty":
        raise ManageError("Type the word empty to confirm.")
    _said(panel.uapi("Fileman", "empty_trash"), "empty the bin")
    forget(order_id, line_no)
    return bin_list(email, order_id, line_no, {}, synergy)


# ------------------------------------------------------------------- visitors
# Counted from the hosting's own visit log. Addresses are used only to tell
# one visitor from another while counting, and are never kept or shown.

_LINE = re.compile(r'^(\S+) \S+ \S+ \[(\d\d)/(\w{3})/(\d{4}):[^\]]*\] "(\w+) (\S+)[^"]*" (\d{3}) \S+ "([^"]*)" "([^"]*)"')
_BOT = re.compile(r"bot|crawl|spider|slurp|curl|wget|python|java/|go-http|monitor|preview|scan|headless|hostral|facebookexternal|whatsapp|letsencrypt|check|feed|axios|okhttp|httpclient|^-?$", re.I)
_ASSET = re.compile(r"\.(css|js|mjs|map|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|eot|mp4|webm|mp3|pdf|zip|xml|txt|json)$", re.I)
_MONTH = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def _count(text: Any, own: str, days: dict[str, Any], pages: Counter, missing: Counter, sources: Counter) -> None:
    for line in text:
        m = _LINE.match(line)
        if not m:
            continue
        who, d, mon, y, how, path, status, ref, agent = m.groups()
        if how not in ("GET", "POST") or _BOT.search(agent) or "hostral_preview" in path or "/.well-known/" in path:
            continue
        path = path.split("?", 1)[0][:160]
        if _ASSET.search(path) or path.startswith(("/wp-json", "/wp-cron", "/wp-admin", "/cgi-sys")):
            continue
        day = f"{y}-{_MONTH.get(mon, 1):02d}-{d}"
        if status == "404":
            missing[path] += 1
            continue
        if status not in ("200", "304"):
            continue
        slot = days.setdefault(day, [set(), 0])
        slot[0].add(hash((who, agent)))
        slot[1] += 1
        pages[path] += 1
        host = urllib.parse.urlsplit(ref).hostname or ""
        if host and own not in host and not host.replace(".", "").isdigit():
            sources[host.removeprefix("www.")] += 1


def _unzip(body: bytes, limit: int = 40_000_000) -> Any:
    if not body:
        return []
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as z:
            return z.read(limit).decode("utf-8", "replace").splitlines()
    except (OSError, EOFError):
        return body.decode("utf-8", "replace").splitlines() if b"HTTP/" in body[:4000] else []


def visitors(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    user = _user(email, order_id, line_no, synergy)

    def gather() -> dict[str, Any]:
        today = datetime.now(SYDNEY)
        stamp = f"{today.month}_{today.day}_{today.year}"
        last = today.replace(day=1) - timedelta(days=1)
        names = {str(a) for a in _domains(panel).get("parked_domains") or []}
        logs = {f"now-{n}": (lambda n=n: panel.raw(n, 30_000_000, missing=True)) for n in
                (f"/getaccesslog/accesslog_{domain}_{stamp}.gz", f"/getsslaccesslog/sslaccesslog_{domain}_{stamp}.gz")}
        have = {str((f or {}).get("file") or "") for f in panel.uapi("Fileman", "list_files", dir="logs").get("data") or []}
        for when in (today, last):
            for shape in (f"{domain}-{when:%b-%Y}.gz", f"{domain}-ssl_log-{when:%b-%Y}.gz"):
                if shape in have:
                    logs[shape] = lambda shape=shape: panel.fetch(f"/home/{user}/logs/{shape}", 30_000_000)
        days: dict[str, Any] = {}
        pages, missing, sources = Counter(), Counter(), Counter()
        for body in _together(logs).values():
            _count(_unzip(body or b""), domain, days, pages, missing, sources)
        out = []
        for back in range(29, -1, -1):
            day = (today - timedelta(days=back)).strftime("%Y-%m-%d")
            got = days.get(day)
            out.append({"day": day, "visitors": len(got[0]) if got else 0, "pages": got[1] if got else 0})
        return {"days": out, "top": pages.most_common(8), "missing": missing.most_common(6), "sources": sources.most_common(6), "names": len(names)}
    data = dict(_kept(_key(order_id, line_no, "visitors"), 600, gather, str(b.get("fresh") or "") == "1"))
    data["traffic"] = _usage(panel).get("bandwidth", (0, 0))[0]
    return data


_ERR_WHEN = re.compile(r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d)")
_ERR_NOISE = re.compile(r"\[(404|403|500)\.shtml\]|/(404|403|500)\.shtml|restart marker|lsphp_restart", re.I)      # the web server talking to itself


def _error_row(entry: str, date: int, domain: str) -> tuple[str, str] | None:
    if not entry or _ERR_NOISE.search(entry):
        return None
    m = _ERR_WHEN.search(entry)
    when = f"{m[1]} {m[2]}" if m else (datetime.fromtimestamp(date, SYDNEY).strftime("%Y-%m-%d %H:%M") if date else "")
    text = re.sub(r"^\s*\d{4}-\d\d-\d\d[ T][\d:.]+\s*", "", entry)
    text = re.sub(r"^\s*(\[[^\]]*\]\s*:?\s*)+", "", text)
    text = re.sub(r"/home\d*/[a-z0-9]+/(public_html/)?", "", text)
    text = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b", "a visitor", text).strip()
    m = re.match(r"File not found \[(.*?)\]", text) or re.match(r"File does not exist: (\S+)", text)
    if m:
        text = "/" + m[1].replace(domain, "").lstrip("/") + " was asked for, but there is no such file"
    return (when, text[:260]) if text else None


def errors(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    panel, domain = _open(email, order_id, line_no, synergy)
    rows: dict[str, dict[str, Any]] = {}
    for row in (panel.uapi("Stats", "get_site_errors", domain=domain, maxlines="300").get("data") or [])[:300]:
        got = _error_row(str((row or {}).get("entry") or ""), _int((row or {}).get("date")), domain)
        if not got:
            continue
        kept = rows.setdefault(got[1], {"when": got[0], "text": got[1], "times": 0})
        kept["times"] += 1
        kept["when"] = max(kept["when"], got[0])
    return {"errors": sorted(rows.values(), key=lambda r: r["when"], reverse=True)[:60]}


# ------------------------------------------------------------- more for files

def file_do(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Rename, copy, move, zip or unzip inside the web folder."""
    panel, _ = _open(email, order_id, line_no, synergy)
    user, what = _user(email, order_id, line_no, synergy), str(b.get("do") or "")
    full = hostpanel._path(b.get("path"))
    if full == "public_html" and what != "zip":
        raise ManageError("The website folder itself cannot be changed.")
    folder, name = full.rsplit("/", 1) if "/" in full else ("", full)
    base = f"/home/{user}/"
    if what == "rename":
        to = f"{folder}/{hostpanel._name(b.get('to'))}"
        op = {"op": "rename", "destfiles": base + to}
    elif what == "move":
        to = hostpanel._path(b.get("to")) + "/" + name
        op = {"op": "move", "destfiles": base + to}
    elif what == "copy":
        stem, dot, end = name.rpartition(".")
        to = f"{folder}/{(stem + '-copy.' + end) if dot and stem else name + '-copy'}"
        op = {"op": "copy", "destfiles": base + to}
    elif what == "zip":
        to = f"{folder or 'public_html'}/{name}-{_stamp()}.zip"
        op = {"op": "compress", "destfiles": base + to, "metadata": "zip"}
    elif what == "unzip":
        if not name.lower().endswith((".zip", ".tar.gz", ".tgz", ".tar")):
            raise ManageError("Only zip and tar files can be unpacked.")
        to = folder
        op = {"op": "extract", "destfiles": base + folder}
    else:
        raise ManageError("That is not something we can do to a file.")
    if what in ("rename", "move", "copy", "zip"):
        there = {str((f or {}).get("file") or "") for f in panel.uapi("Fileman", "list_files", dir=to.rsplit("/", 1)[0], show_hidden="1").get("data") or []}
        if to.rsplit("/", 1)[1] in there:
            raise ManageError("There is already something with that name there.")
    rows = panel.api2(user, "Fileman", "fileop", sourcefiles=base + full, doubledecode="0", **op)
    if rows and "result" in rows[0] and not _int(rows[0].get("result")):
        raise ManageError(str(rows[0].get("reason") or "That did not work.")[:160])
    forget(order_id, line_no)
    return {"to": to}


# What the dashboard may ask for: name and method -> the function above.
CALLS: dict[tuple[str, str], Callable[..., dict[str, Any]]] = {
    ("overview", "GET"): overview,
    ("databases", "GET"): db_list, ("databases", "POST"): db_add, ("databases", "DELETE"): db_remove, ("dbpassword", "POST"): db_password,
    ("php", "GET"): php_view, ("php", "POST"): php_save,
    ("wordpress", "GET"): wp_view, ("wordpress", "POST"): wp_install, ("wordpress", "DELETE"): wp_remove, ("wpopen", "POST"): wp_open,
    ("job", "GET"): job_view,
    ("backups", "GET"): backup_list, ("backups", "POST"): backup_make, ("backups", "DELETE"): backup_remove, ("restore", "POST"): backup_restore,
    ("ticket", "POST"): ticket,
    ("ftp", "GET"): ftp_list, ("ftp", "POST"): ftp_add, ("ftp", "DELETE"): ftp_remove, ("ftppassword", "POST"): ftp_password,
    ("names", "GET"): domains_view, ("names", "POST"): domain_add, ("names", "DELETE"): domain_remove, ("point", "POST"): domain_point,
    ("https", "POST"): https_only,
    ("redirects", "GET"): redirects_list, ("redirects", "POST"): redirect_add, ("redirects", "DELETE"): redirect_remove,
    ("mail", "GET"): mail_view, ("mail", "POST"): mail_add, ("mail", "DELETE"): mail_remove, ("mailpassword", "POST"): mail_password, ("mailfix", "POST"): mail_fix,
    ("forwards", "POST"): forward_add, ("forwards", "DELETE"): forward_remove,
    ("box", "GET"): box_view, ("boxfix", "POST"): box_fix,
    ("bin", "GET"): bin_list, ("bin", "POST"): bin_restore, ("bin", "DELETE"): bin_empty,
    ("weekly", "POST"): weekly_set, ("scan", "POST"): scan, ("wpaddress", "POST"): wp_address,
    ("visitors", "GET"): visitors, ("errors", "GET"): errors, ("file", "POST"): file_do,
}
