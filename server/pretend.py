"""A make-believe hosting account, used only in dry runs and tests.

It answers the same questions as the real control panel, in the same shapes,
and remembers what it is told, so every page of the dashboard can be tried
from end to end without touching anybody's website.
"""
from __future__ import annotations

import gzip
import io
import json
import posixpath
import random
import re
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

STATE: dict[str, dict[str, Any]] = {}
IP = "203.0.113.9"
SYDNEY = ZoneInfo("Australia/Sydney")

_HOME = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>Welcome</title></head>
<body><h1>Hello</h1><p>A page made by hand.</p></body></html>"""


def _php() -> dict[str, Any]:
    options = {
        "upload_max_filesize": {"type": "list", "range": "2M,8M,32M,64M,128M,256M,512M", "default": "2M"},
        "post_max_size": {"type": "list", "range": "2M,8M,32M,64M,128M,256M,512M", "default": "8M"},
        "memory_limit": {"type": "list", "range": "64M,128M,256M,512M,1G", "default": "128M"},
        "max_execution_time": {"type": "value", "default": "300"},
        "max_input_vars": {"type": "value", "default": "3000"},
        "display_errors": {"type": "bool", "default": "Off"},
    }
    extras = [("bcmath", "enabled"), ("gd", "enabled"), ("imagick", "disabled"), ("intl", "enabled"), ("ioncube_loader", "disabled"), ("mbstring", "enabled"),
              ("mysqli", "disabled"), ("nd_mysqli", "enabled"), ("mysqlnd", "enabled"), ("opcache", "enabled"), ("redis", "disabled"), ("soap", "disabled"),
              ("sodium", "build-in"), ("zip", "enabled")]
    rows = []
    for v in ("7.4", "8.0", "8.1", "8.2", "8.3", "8.4", "8.5"):
        rows.append({"version": v, "status": "enabled", "options": json.loads(json.dumps(options)),
                     "extensions": [{"name": n, "state": s} for n, s in extras]})
    return {"result": "success", "selected_version": "8.3", "default_version": "8.3", "available_versions": rows}


def dns(name: str, kind: str) -> list[str]:
    """The public DNS, as far as records were added in this dry run."""
    import synergy
    out = []
    for rows in synergy._PRETEND_DNS.values():
        for r in rows:
            if str(r.get("hostName") or r.get("recordName") or "").rstrip(".") == name and str(r.get("type") or r.get("recordType") or "").upper() == kind:
                body = str(r.get("content") or r.get("recordContent") or "")
                out.append(f"{r.get('prio') or r.get('recordPrio') or 0} {body}" if kind == "MX" else body)
    return out


class Pretend:
    """Stands in for sites.Panel."""

    pretend = True

    def __init__(self, key: str, domain: str = "example.com.au") -> None:
        self.domain = domain
        self.s = STATE.setdefault(key, {
            "boxes": {}, "ssl": False, "force": False, "files": {"public_html/index.html": _HOME}, "bin": {},
            "dbs": {}, "dbusers": set(), "ftp": {}, "redirects": [], "forwards": [], "alias": [], "sites": {}, "subs": {},
            "php": _php(), "wp": {}, "cron": []})

    def ip_of(self, name: str) -> str:
        """Where a name points: this hosting's own names, and whatever the
        dry run's DNS says; anything else is on somebody else's server."""
        if name == self.domain or name.endswith("." + self.domain):
            return IP
        return next(iter(self.dns(name, "A")), "198.51.100.7")

    def dns(self, name: str, kind: str) -> list[str]:
        return dns(name, kind)

    def look(self, address: str) -> dict[str, Any]:
        return {"up": True, "status": 200, "title": "Welcome", "https": True, "frame": True, "ms": 240, "points_to": IP}

    # ------------------------------------------------------------- the panel

    def uapi(self, module: str, function: str, **f: str) -> dict[str, Any]:
        name = f"_{module}_{function}".lower()
        call = getattr(self, name, None)
        return call(f) if call else {"status": 1}

    def _ok(self, data: Any = None) -> dict[str, Any]:
        return {"status": 1, "data": data}

    def _no(self, why: str) -> dict[str, Any]:
        return {"status": 0, "errors": [why]}

    def _quota_get_quota_info(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok({"megabytes_used": "12.40", "megabyte_limit": "5120.00"})

    def _resourceusage_get_usages(self, f: dict[str, str]) -> dict[str, Any]:
        s = self.s
        size = sum(len(b) for b in s["files"].values() if b is not None)
        rows = [("disk_usage", 412_000_000 + size, 5_368_709_120), ("filesusage", 347 + len(s["files"]), 300000), ("bandwidth", 1_845_000_000, None),
                ("mysql_databases", len(s["dbs"]), None), ("email_accounts", len(s["boxes"]), None), ("ftp_accounts", len(s["ftp"]), None),
                ("lvecpu", 3, 100), ("lvememphy", 88_000_000, 1_073_741_824)]
        return self._ok([{"id": i, "usage": u, "maximum": m, "description": i} for i, u, m in rows])

    # mailboxes and forwarding
    def _email_list_pops_with_disk(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok([{"email": k, "humandiskused": "0 bytes"} for k in sorted(self.s["boxes"])])

    def _email_add_pop(self, f: dict[str, str]) -> dict[str, Any]:
        addr = f"{f['email']}@{f['domain']}"
        if addr in self.s["boxes"]:
            return self._no(f"The account {addr} already exists.")
        self.s["boxes"][addr] = True
        return self._ok()

    def _email_delete_pop(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["boxes"].pop(f"{f['email']}@{f['domain']}", None)
        return self._ok()

    def _emailauth_validate_current_dkims(self, f: dict[str, str]) -> dict[str, Any]:
        host = "default._domainkey." + f["domain"]
        want = "v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAexample;"
        return self._ok([{"domain": host, "expected": want, "state": "VALID" if want in self.dns(host, "TXT") else "MISSING", "records": []}])

    def _fileman_empty_trash(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["bin"].clear()
        return self._ok()

    def _email_list_forwarders(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok([{"dest": a, "forward": b} for a, b in self.s["forwards"] if a.endswith("@" + f["domain"])])

    def _email_add_forwarder(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["forwards"].append((f"{f['email']}@{f['domain']}", f["fwdemail"]))
        return self._ok([{"email": f["email"], "forward": f["fwdemail"]}])

    def _email_delete_forwarder(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["forwards"] = [x for x in self.s["forwards"] if x != (f["address"], f["forwarder"])]
        return self._ok()

    # certificates and addresses
    def _ssl_installed_hosts(self, f: dict[str, str]) -> dict[str, Any]:
        names = [self.domain, "www." + self.domain] + self.s["alias"]
        return self._ok([{"certificate": {"is_self_signed": 0 if self.s["ssl"] else 1, "domains": names,
                                          "not_after": int(time.time()) + 80 * 86400}}])

    def _ssl_start_autossl_check(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["ssl"] = True
        return self._ok()

    def _ssl_is_autossl_check_in_progress(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok(0)

    def _ssl_toggle_ssl_redirect_for_domains(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["force"] = f["state"] == "1"
        return self._ok(f["domains"].split(","))

    def _domaininfo_domains_data(self, f: dict[str, str]) -> dict[str, Any]:
        root = "/home/demo/public_html"
        return self._ok({
            "main_domain": {"domain": self.domain, "documentroot": root, "ip": IP, "is_https_redirecting": int(self.s["force"])},
            "parked_domains": list(self.s["alias"]),
            "addon_domains": [{"domain": d, "documentroot": f"/home/demo/{p}", "servername": f"{re.sub('[^a-z0-9]', '', d)}.{self.domain}"} for d, p in self.s["sites"].items()],
            "sub_domains": [{"domain": d, "documentroot": f"/home/demo/{p}"} for d, p in self.s["subs"].items()]})

    def _subdomain_addsubdomain(self, f: dict[str, str]) -> dict[str, Any]:
        name = f"{f['domain']}.{f['rootdomain']}"
        if name in self.s["subs"]:
            return self._no(f"The subdomain, {name} has already been added.")
        self.s["subs"][name] = f["dir"]
        self._mkdirs(f["dir"])
        return self._ok()

    # files
    def _fileman_list_files(self, f: dict[str, str]) -> dict[str, Any]:
        d, out = f.get("dir", "public_html").strip("/"), []
        if d == ".trash":
            tops = {p for p in self.s["bin"] if not any(p.startswith(q + "/") for q in self.s["bin"] if q != p)}
            return self._ok([{"file": posixpath.basename(p), "type": "dir" if self.s["bin"][p] is None else "file", "humansize": "1 KB", "ctime": int(time.time())} for p in sorted(tops)])
        for path, body in sorted(self.s["files"].items()):
            if posixpath.dirname(path) == d:
                isdir = body is None
                out.append({"file": posixpath.basename(path), "type": "dir" if isdir else "file", "size": 4096 if isdir else len(body),
                            "mtime": int(time.time()), "humansize": f"{max(1, len(body or '') // 1024)} KB"})
        return self._ok(out)

    def _fileman_get_file_content(self, f: dict[str, str]) -> dict[str, Any]:
        if f["file"] == ".trash_restore":
            return self._ok({"content": "\n".join(f"{posixpath.basename(p)}=/home/demo/{p}" for p in self.s["bin"])})
        body = self.s["files"].get(f"{f['dir']}/{f['file']}")
        if isinstance(body, bytes):
            body = body.decode("utf-8", "replace")
        return self._ok({"content": body}) if isinstance(body, str) else self._no("not found")

    def _fileman_save_file_content(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["files"][f"{f['dir']}/{f['file']}"] = f.get("content", "")
        return self._ok()

    # databases
    def _mysql_get_restrictions(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok({"prefix": "demo_", "max_database_name_length": 64, "max_username_length": 47})

    def _mysql_get_server_information(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok({"host": "localhost", "is_remote": 0, "version": "11.4.14-MariaDB"})

    def _mysql_list_databases(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok([{"database": d, "disk_usage": 1_572_864, "users": sorted(u)} for d, u in sorted(self.s["dbs"].items())])

    def _mysql_create_database(self, f: dict[str, str]) -> dict[str, Any]:
        if f["name"] in self.s["dbs"]:
            return self._no(f"The database {f['name']} already exists.")
        self.s["dbs"][f["name"]] = set()
        return self._ok()

    def _mysql_create_user(self, f: dict[str, str]) -> dict[str, Any]:
        if f["name"] in self.s["dbusers"]:
            return self._no("That login already exists.")
        self.s["dbusers"].add(f["name"])
        return self._ok()

    def _mysql_set_privileges_on_database(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["dbs"][f["database"]].add(f["user"])
        return self._ok()

    def _mysql_delete_database(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["dbs"].pop(f["name"], None)
        return self._ok()

    def _mysql_delete_user(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["dbusers"].discard(f["name"])
        return self._ok()

    def _backup_restore_databases(self, f: dict[str, str]) -> dict[str, Any]:
        path = re.sub(r"^/home/[^/]+/", "", f["backup"])
        if path not in self.s["files"]:
            return self._no("That copy was not found.")
        name = posixpath.basename(path)[:-7]
        self.s["dbs"].setdefault(name, set())
        self.s["restored"] = name
        return self._ok()

    # file transfer logins
    def _ftp_list_ftp(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok([{"user": "demo", "type": "main", "homedir": "/home/demo"}]
                        + [{"user": u, "type": "sub", "homedir": "/home/demo/" + p} for u, p in sorted(self.s["ftp"].items())])

    def _ftp_add_ftp(self, f: dict[str, str]) -> dict[str, Any]:
        if f["user"] in self.s["ftp"]:
            return self._no("That login already exists.")
        self.s["ftp"][f["user"]] = f["homedir"]
        return self._ok()

    def _ftp_delete_ftp(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["ftp"].pop(f["user"], None)
        return self._ok()

    # redirects
    def _mime_list_redirects(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok([dict(r) for r in self.s["redirects"]])

    def _mime_add_redirect(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["redirects"].append({"domain": f["domain"], "source": f["src"], "sourceurl": f["src"], "targeturl": f["redirect"],
                                    "type": "permanent" if f["type"] == "permanent" else "temporary", "docroot": "/home/demo/public_html"})
        return self._ok()

    def _mime_delete_redirect(self, f: dict[str, str]) -> dict[str, Any]:
        self.s["redirects"] = [r for r in self.s["redirects"] if r["source"] != f["src"]]
        return self._ok()

    def _stats_get_bandwidth(self, f: dict[str, str]) -> dict[str, Any]:
        return self._ok([{"protocol": "http", "bytes": 52428800}])

    def _stats_get_site_errors(self, f: dict[str, str]) -> dict[str, Any]:
        who = f"[198.51.100.7:HTTP2-1#APVH_{self.domain}:443]"
        return self._ok([{"entry": f"2026-12-25 18:10:42.688124 [INFO] [975391] [T0] {who} File not found [404.shtml] "},
                         {"entry": f"2026-12-25 18:10:42.688102 [INFO] [975391] [T0] {who} File not found [robots.txt] "},
                         {"entry": f"2026-12-25 17:02:11.120001 [INFO] [975391] [T0] {who} File not found [robots.txt] "},
                         {"date": int(time.time()) - 90000, "entry": "2026-12-24 09:12:10 [error] [client 198.51.100.9:812] PHP Warning: Undefined variable $menu in /home/demo/public_html/header.php on line 14"}])

    # ------------------------------------------------------- the older calls

    def _mkdirs(self, path: str) -> None:
        parts = path.strip("/").split("/")
        for i in range(2, len(parts) + 1):
            self.s["files"].setdefault("/".join(parts[:i]), None)

    def _inside(self, path: str) -> str:
        return re.sub(r"^/home/[^/]+/?", "", path)

    def api2(self, user: str, module: str, function: str, **f: str) -> list[dict[str, Any]]:
        import manage
        s, files = self.s, self.s["files"]
        if (module, function) == ("Cron", "listcron"):
            return [dict(j, count=i + 1) for i, j in enumerate(s["cron"])] + [{"count": len(s["cron"]) + 1}]
        if (module, function) == ("Cron", "add_line"):
            s["cron"].append({k: f.get(k, "*") for k in ("minute", "hour", "day", "month", "weekday", "command")})
            return [{"status": 1}]
        if (module, function) == ("Cron", "remove_line"):
            i = int(f.get("line", "0")) - 1
            if 0 <= i < len(s["cron"]):
                s["cron"].pop(i)
            return [{"status": 1}]
        if (module, function) == ("Park", "park"):
            if f["domain"] in s["alias"] or f["domain"] in s["sites"]:
                return [{"result": 0, "reason": f"{f['domain']} already exists in the userdata"}]
            s["alias"].append(f["domain"])
            return [{"result": 1}]
        if (module, function) == ("Park", "unpark"):
            s["alias"] = [a for a in s["alias"] if a != f["domain"]]
            return [{"result": 1}]
        if (module, function) == ("AddonDomain", "addaddondomain"):
            s["sites"][f["newdomain"]] = f["dir"]
            self._mkdirs(f["dir"])
            return [{"result": 1}]
        if (module, function) == ("AddonDomain", "deladdondomain"):
            s["sites"].pop(f["domain"], None)
            return [{"result": 1}]
        if (module, function) == ("SubDomain", "delsubdomain"):
            s["subs"].pop(f["domain"], None)
            return [{"result": 1}]
        if (module, function) == ("Fileman", "mkdir"):
            path = self._inside(f"{f['path']}/{f['name']}")
            if path in files:
                raise manage.ManageError("The directory already exists.")
            files[path] = None
            return [{"result": 1}]
        if (module, function) == ("Fileman", "fileop"):
            src, dst = self._inside(f.get("sourcefiles", "")), self._inside(f.get("destfiles", ""))
            inner = {p: b for p, b in files.items() if p == src or p.startswith(src + "/")}
            op = f.get("op")
            if op == "trash":
                for p, b in inner.items():
                    s["bin"][p] = b
                    files.pop(p)
            elif op == "restorefile":
                name = posixpath.basename(src)
                top = next(p for p in s["bin"] if posixpath.basename(p) == name)
                for p in [p for p in s["bin"] if p == top or p.startswith(top + "/")]:
                    files[p] = s["bin"].pop(p)
            elif op == "unlink":
                for p in inner:
                    files.pop(p)
            elif op in ("rename", "move"):
                for p, b in inner.items():
                    files.pop(p)
                    files[dst + p[len(src):]] = b
            elif op == "copy":
                into = dst if dst not in files or files[dst] is not None else f"{dst}/{posixpath.basename(src)}"
                for p, b in inner.items():
                    files[into + p[len(src):]] = b
            elif op == "compress":
                keep = {p[len(posixpath.dirname(src)) + 1 if posixpath.dirname(src) else 0:]: (b if isinstance(b, str) else None if b is None else b.decode("latin-1")) for p, b in inner.items()}
                files[dst] = gzip.compress(json.dumps(keep).encode())
            elif op == "extract":
                body = files.get(src)
                for p, b in json.loads(gzip.decompress(body if isinstance(body, bytes) else str(body).encode("latin-1"))).items():
                    files[f"{dst}/{p}".strip("/")] = b
            return [{"result": 1}]
        return []

    def upload(self, folder: str, name: str, body: bytes) -> dict[str, Any]:
        try:
            self.s["files"][f"{folder}/{name}"] = body.decode("utf-8")
        except UnicodeDecodeError:
            self.s["files"][f"{folder}/{name}"] = body
        return {"status": 1}

    def _body(self, full_path: str) -> bytes:
        body = self.s["files"].get(self._inside(full_path)) or ""
        return body if isinstance(body, bytes) else body.encode()

    def fetch(self, full_path: str, limit: int) -> bytes:
        return self._body(full_path)

    def stream(self, full_path: str) -> tuple[int, Any]:
        body = self._body(full_path)
        return len(body), iter([body])

    def read(self, name: str) -> str | None:
        body = self.s["files"].get("public_html/" + name)
        return body if isinstance(body, str) else None

    def write(self, name: str, content: str) -> None:
        self.s["files"]["public_html/" + name] = content

    # ------------------------------------------- PHP, apps, copies and logs

    def php(self, method: str, **p: str) -> dict[str, Any]:
        raw = self.s["php"]
        if method == "get":
            return json.loads(json.dumps(raw))
        if p.get("current_version"):
            raw["selected_version"] = p["current_version"]
        row = next(v for v in raw["available_versions"] if v["version"] == p.get("version", raw["selected_version"]))
        for k, v in json.loads(p.get("options") or "{}").items():
            row["options"][k]["value"] = v
        if p.get("extensions"):                              # the list given is the whole list: anything left out goes off
            wanted = json.loads(p["extensions"])
            for e in row["extensions"]:
                if e["state"] != "build-in":
                    e["state"] = wanted.get(e["name"], "disabled")
        return {"result": "success"}

    def apps(self, query: str, fields: dict[str, str] | None = None) -> dict[str, Any]:
        if "act=installations" in query:
            return {"installations": {"26": dict(self.s["wp"])}}
        if "act=sign_on" in query:
            return {"sign_on_url": f"https://{self.domain}/sapp-wp-signon.php?pass=once"}
        if "act=remove" in query:
            gone = self.s["wp"].pop(re.search(r"insid=(\w+)", query).group(1))         # type: ignore[union-attr]
            base = "public_html" + ("/" + gone["softdirectory"] if gone["softdirectory"] else "")
            for p in [p for p in self.s["files"] if p.startswith(base + "/wp-") or p == base + "/index.php"]:
                self.s["files"].pop(p)
            self.s["dbs"].pop(gone["softdb"], None)
            return {"done": 1}
        if "act=software" in query and fields:
            mine = next(v for v in self.s["php"]["available_versions"] if v["version"] == self.s["php"]["selected_version"])
            if not any(e["name"] in ("mysqli", "nd_mysqli") and e["state"] == "enabled" for e in mine["extensions"]):
                return {"error": ["Required PHP extension not found : <b>mysqli</b>"]}
            base = "public_html" + ("/" + fields["softdirectory"] if fields["softdirectory"] else "")
            self._mkdirs(base)
            for n in ("index.php", "wp-config.php", "wp-login.php"):
                self.s["files"][f"{base}/{n}"] = "<?php // WordPress"
            which, db = f"26_{10000 + len(self.s['wp'])}", "demo_" + fields["softdb"]
            self.s["dbs"][db] = {db}
            url = ("https://" if fields["softproto"] == "3" else "http://") + self.domain + ("/" + fields["softdirectory"] if fields["softdirectory"] else "")
            self.s["wp"][which] = {"insid": which, "sid": "26", "softurl": url, "ver": "7.2", "softpath": "/home/demo/" + base, "softdirectory": fields["softdirectory"], "softdb": db, "itime": str(int(time.time()))}
            return {"done": 1, "insid": which}
        return {}

    def raw(self, path: str, limit: int, missing: bool = False) -> bytes:
        if path.startswith("/getsqlbackup/"):
            return gzip.compress(b"-- a copy of the database\n")
        if path.startswith("/getsslaccesslog/"):
            return gzip.compress(self._log(days=30).encode())
        return b""

    def _log(self, days: int) -> str:
        """Thirty days of believable visits, the same each time."""
        dice, out = random.Random(self.domain), io.StringIO()
        phone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
        for back in range(days - 1, -1, -1):
            day = datetime.now(SYDNEY) - timedelta(days=back)
            for v in range(int(8 + (days - back) * 0.7 + dice.random() * 9)):
                who, ref = f"198.51.100.{dice.randrange(1, 250)}", dice.choice(["-", "https://www.google.com/", "https://www.facebook.com/", "-", "https://www.google.com/"])
                for page in dice.sample(["/", "/", "/services", "/contact", "/about", "/prices"], dice.randrange(1, 4)):
                    out.write(f'{who} - - [{day:%d/%b/%Y}:{dice.randrange(7, 23):02d}:{dice.randrange(60):02d}:00 +1100] "GET {page} HTTP/2.0" 200 5120 "{ref}" "{phone}"\n')
                    out.write(f'{who} - - [{day:%d/%b/%Y}:10:00:01 +1100] "GET /style.css HTTP/2.0" 200 900 "-" "{phone}"\n')
            out.write(f'203.0.113.77 - - [{day:%d/%b/%Y}:03:00:00 +1100] "GET / HTTP/1.1" 200 5120 "-" "Mozilla/5.0 (compatible; Googlebot/2.1)"\n')
            if back % 9 == 0:
                out.write(f'198.51.100.3 - - [{day:%d/%b/%Y}:12:00:00 +1100] "GET /old-price-list HTTP/2.0" 404 200 "-" "{phone}"\n')
        return out.getvalue()
