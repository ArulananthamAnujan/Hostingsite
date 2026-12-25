"""The website builder: a customer designs their site in the dashboard and
publishes it to their own hosting.

  draft     kept here, one per hosting service, saved as often as they like
  publish   written to the hosting account as index.html, through the same
            one-time control panel sign-in the dashboard already uses

Nothing on the customer's hosting is ever deleted. If a home page is already
there and the builder did not make it, it is first copied to a dated file
beside it, so it can always be put back.
"""
from __future__ import annotations

import html as htmllib
import http.cookiejar
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import manage
import orders as pipeline

MAX_PROJECT = 3_000_000      # the editor's own record of the design
MAX_HTML = 1_000_000
MAX_CSS = 400_000
MARK = '<meta name="generator" content="Hostral Site Builder">'
_PRETEND: dict[str, dict[str, str]] = {}      # dry run: what "hosting" holds


class SiteError(manage.ManageError):
    pass


def _table() -> None:
    with pipeline.db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS site_drafts (
            order_id TEXT NOT NULL, line_no INTEGER NOT NULL, email TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', project TEXT NOT NULL DEFAULT '',
            html TEXT NOT NULL DEFAULT '', css TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL DEFAULT 0, published_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (order_id, line_no))""")


def _hosting(email: str, order_id: Any, line_no: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    order, line, _ = manage._find(email, order_id, line_no)
    if line.get("type") != "hosting":
        raise SiteError("The website builder comes with hosting plans.")
    return order, line


def _row(order_id: str, line_no: int) -> dict[str, Any] | None:
    _table()
    with pipeline.db() as con:
        cur = con.execute("SELECT title, project, html, css, updated_at, published_at FROM site_drafts "
                          "WHERE order_id=? AND line_no=?", (order_id, line_no))
        r = cur.fetchone()
    if not r:
        return None
    return dict(zip(("title", "project", "html", "css", "updated_at", "published_at"), tuple(r)))


def _when(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts)) if ts else ""


def load(email: str, order_id: Any, line_no: Any) -> dict[str, Any]:
    order, line = _hosting(email, order_id, line_no)
    row = _row(order["id"], int(line_no)) or {}
    return {"domain": line.get("domain", ""), "title": row.get("title", ""),
            "project": row.get("project", ""), "saved": _when(row.get("updated_at", 0)),
            "published": _when(row.get("published_at", 0)),
            "unpublished_changes": bool(row and row.get("updated_at", 0) > row.get("published_at", 0))}


def save(email: str, order_id: Any, line_no: Any, data: dict[str, Any]) -> dict[str, Any]:
    order, _ = _hosting(email, order_id, line_no)
    title = re.sub(r"\s+", " ", str(data.get("title") or "")).strip()[:80]
    project, page, css = str(data.get("project") or ""), str(data.get("html") or ""), str(data.get("css") or "")
    if not page.strip():
        raise SiteError("There is nothing on the page yet. Add something, then save.")
    if len(project) > MAX_PROJECT or len(page) > MAX_HTML or len(css) > MAX_CSS:
        raise SiteError("This page is too large to save. Large pictures are the usual cause: "
                        "use smaller ones, or link to pictures already on your hosting.")
    try:
        json.loads(project)
    except ValueError:
        raise SiteError("The design could not be read. Reload the builder and try again.") from None
    _table()
    now = int(time.time())
    with pipeline.db() as con:
        con.execute("""INSERT INTO site_drafts (order_id, line_no, email, title, project, html, css, updated_at)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(order_id, line_no) DO UPDATE SET
            title=excluded.title, project=excluded.project, html=excluded.html, css=excluded.css,
            updated_at=excluded.updated_at""", (order["id"], int(line_no), email, title, project, page, css, now))
    return {"saved": _when(now)}


def document(title: str, body: str, css: str) -> str:
    """The finished page, as it is written to hosting."""
    body = re.sub(r"^\s*<body[^>]*>|</body>\s*$", "", body.strip(), flags=re.I)
    return ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"{MARK}\n<title>{htmllib.escape(title or 'Home')}</title>\n"
            f"<style>\n{css.replace('</style', '<\\/style')}\n</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n")


def secrets_hex() -> str:
    import secrets
    return secrets.token_hex(12)


class Panel:
    """A signed-in session on one hosting account's control panel, opened with
    the one-time link the supplier hands out. It can read and write files in
    the account's web folder, and nothing else is asked of it."""

    def __init__(self, login_url: str) -> None:
        if not login_url.startswith("https://"):
            raise SiteError("We could not reach your hosting just now. Try again in a moment.")
        jar = http.cookiejar.CookieJar()
        self._open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)).open
        try:
            with self._open(login_url, timeout=30) as r:
                landed = r.geturl()
        except (urllib.error.URLError, OSError) as exc:
            raise SiteError("We could not reach your hosting just now. Try again in a moment.") from exc
        m = re.search(r"/cpsess\d+", landed) or re.search(r"/cpsess\d+", login_url)
        if not m:
            raise SiteError("Your hosting did not let the builder in. Send us a message from Support and we will publish it for you.")
        u = urllib.parse.urlsplit(landed)
        self._root = f"https://{u.netloc}{m.group(0)}/execute/"
        self._base = self._root + "Fileman/"

    def uapi(self, module: str, function: str, **fields: str) -> dict[str, Any]:
        """Any control-panel function, e.g. uapi("Email", "list_pops_with_disk")."""
        data = urllib.parse.urlencode(fields).encode()
        try:
            with self._open(urllib.request.Request(f"{self._root}{module}/{function}", data=data), timeout=60) as r:
                reply = json.loads(r.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SiteError("Your hosting did not answer. Try again in a moment.") from exc
        return reply if isinstance(reply, dict) else {}

    def _do(self, function: str, **fields: str) -> dict[str, Any]:
        data = urllib.parse.urlencode(fields).encode()
        try:
            with self._open(urllib.request.Request(self._base + function, data=data), timeout=60) as r:
                reply = json.loads(r.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SiteError("Your hosting did not answer. Try again in a moment.") from exc
        return reply if isinstance(reply, dict) else {}

    def api2(self, user: str, module: str, function: str, **fields: str) -> list[dict[str, Any]]:
        """The older call style, still the only way to reach a few tools
        (scheduled tasks, moving a file to the bin, new folders)."""
        q = {"cpanel_jsonapi_user": user, "cpanel_jsonapi_apiversion": "2",
             "cpanel_jsonapi_module": module, "cpanel_jsonapi_func": function, **fields}
        url = self._root.replace("/execute/", "/json-api/cpanel")
        try:
            with self._open(urllib.request.Request(url, data=urllib.parse.urlencode(q).encode()), timeout=60) as r:
                reply = json.loads(r.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SiteError("Your hosting did not answer. Try again in a moment.") from exc
        result = (reply or {}).get("cpanelresult") or {}
        if result.get("error"):
            raise SiteError(str(result["error"])[:200])
        data = result.get("data")
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    def upload(self, folder: str, name: str, body: bytes) -> dict[str, Any]:
        edge = "----hostral" + secrets_hex()
        parts = (f"--{edge}\r\nContent-Disposition: form-data; name=\"dir\"\r\n\r\n{folder}\r\n"
                 f"--{edge}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\n1\r\n"
                 f"--{edge}\r\nContent-Disposition: form-data; name=\"file-1\"; filename=\"{name}\"\r\n"
                 "Content-Type: application/octet-stream\r\n\r\n").encode() + body + f"\r\n--{edge}--\r\n".encode()
        req = urllib.request.Request(self._root + "Fileman/upload_files", data=parts,
                                     headers={"Content-Type": f"multipart/form-data; boundary={edge}"})
        try:
            with self._open(req, timeout=120) as r:
                reply = json.loads(r.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SiteError("Your hosting did not take that file. Try again in a moment.") from exc
        return reply if isinstance(reply, dict) else {}

    def fetch(self, full_path: str, limit: int) -> bytes:
        url = self._root.replace("/execute/", "/download") + "?skipencode=1&file=" + urllib.parse.quote(full_path)
        try:
            with self._open(url, timeout=120) as r:
                data = r.read(limit + 1)
        except (urllib.error.URLError, OSError) as exc:
            raise SiteError("Your hosting did not send that file. Try again in a moment.") from exc
        if len(data) > limit:
            raise SiteError("That file is too large to download here. Use the File manager tool for it.")
        return data

    def read(self, name: str) -> str | None:
        reply = self._do("get_file_content", dir="public_html", file=name)
        if not reply.get("status"):
            return None
        return str((reply.get("data") or {}).get("content") or "")

    def write(self, name: str, content: str) -> None:
        reply = self._do("save_file_content", dir="public_html", file=name, content=content,
                         from_charset="UTF-8", to_charset="UTF-8")
        if not reply.get("status"):
            raise SiteError("Your hosting would not save the page. Send us a message from Support and we will publish it for you.")


class _PretendPanel:
    def __init__(self, key: str) -> None:
        self.files = _PRETEND.setdefault(key, {})

    def read(self, name: str) -> str | None:
        return self.files.get(name)

    def write(self, name: str, content: str) -> None:
        self.files[name] = content


def publish(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    order, line = _hosting(email, order_id, line_no)
    row = _row(order["id"], int(line_no))
    if not row or not row["html"].strip():
        raise SiteError("Save your page first, then publish it.")
    page = document(row["title"] or line.get("domain", ""), row["html"], row["css"])
    url = manage.panel_link(email, order_id, line_no, synergy)
    panel: Any = _PretendPanel(order["id"] + "/" + str(line_no)) if getattr(synergy, "dry_run", False) else Panel(url)
    kept = ""
    before = panel.read("index.html")
    if before and before.strip() and MARK not in before:
        kept = "index-before-builder-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + ".html"
        panel.write(kept, before)            # the old home page is kept, never removed
    panel.write("index.html", page)
    now = int(time.time())
    with pipeline.db() as con:
        con.execute("UPDATE site_drafts SET published_at=? WHERE order_id=? AND line_no=?", (now, order["id"], int(line_no)))
    return {"published": _when(now), "domain": line.get("domain", ""), "kept": kept}


# ------------------------------------------------------------ first draft
# "Write it for me": the customer answers a few questions and gets a first
# page in their own words to edit. With a key for Google's Gemini service on
# the server (HOSTRAL_AI_KEY) the wording is written by that service; without
# one, or if it does not answer, the built-in writer below is used instead,
# so the feature never depends on the outside service being up.

def _tidy(value: Any, limit: int) -> str:
    text = re.sub(r"<[^>]*>", "", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _plain_copy(f: dict[str, str]) -> dict[str, Any]:
    items = [x.strip(" .") for x in re.split(r",|;|\n| and ", f["does"]) if len(x.strip(" .")) > 2][:3]
    while len(items) < 3:
        items.append(["Friendly, local service", "Clear prices", "Work done properly"][len(items)])
    place = f" in {f['where']}" if f["where"] else ""
    kind = f["kind"] or "Local business"
    return {"headline": f"{kind}{place}", "intro": f"{f['name']}: {f['does'].rstrip('.')}.",
            "services": [{"name": i[:1].upper() + i[1:], "text": "Tell us what you need and we will give you a straight answer and a clear price."} for i in items],
            "about": f"{f['name']} is a {kind.lower()}{place}. Get in touch and you will deal with the people who do the work.",
            "cta": "Get in touch", "by": "writer"}


def _ai_copy(f: dict[str, str]) -> dict[str, Any] | None:
    key = os.environ.get("HOSTRAL_AI_KEY", "").strip()
    if not key:
        return None
    model = os.environ.get("HOSTRAL_AI_MODEL", "gemini-flash-latest").strip()
    ask = ("Write the words for a small Australian business's one-page website. Use plain Australian English, "
           "short sentences, no hype, no exclamation marks. Use only the facts given: do not invent years in business, "
           "awards, prices, staff names, reviews or guarantees. Reply with JSON only, with exactly these keys: "
           "headline (at most 9 words), intro (at most 35 words), services (a list of exactly 3 objects, each with "
           "name (at most 4 words) and text (at most 24 words)), about (at most 55 words), cta (at most 4 words).\n\n"
           f"Business name: {f['name']}\nKind of business: {f['kind']}\nWhat it does: {f['does']}\nWhere: {f['where']}")
    body = json.dumps({"contents": [{"parts": [{"text": ask}]}],
                       "generationConfig": {"responseMimeType": "application/json", "temperature": 0.6}}).encode()
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent",
                                 data=body, headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            reply = json.loads(r.read().decode("utf-8", "replace"))
        got = json.loads(reply["candidates"][0]["content"]["parts"][0]["text"])
        services = [{"name": _tidy(x.get("name"), 60), "text": _tidy(x.get("text"), 240)} for x in got["services"][:3]]
        out = {"headline": _tidy(got["headline"], 120), "intro": _tidy(got["intro"], 400), "services": services,
               "about": _tidy(got["about"], 600), "cta": _tidy(got.get("cta") or "Get in touch", 40), "by": "ai"}
        if len(services) == 3 and all(x["name"] and x["text"] for x in services) and out["headline"] and out["intro"]:
            return out
    except Exception as exc:                       # noqa: BLE001 - fall back to the built-in writer
        print("first draft: the writing service did not answer:", type(exc).__name__, flush=True)
    return None


def draft(email: str, order_id: Any, line_no: Any, b: dict[str, Any]) -> dict[str, Any]:
    _hosting(email, order_id, line_no)
    f = {"name": _tidy(b.get("name"), 80), "kind": _tidy(b.get("kind"), 60), "does": _tidy(b.get("does"), 600),
         "where": _tidy(b.get("where"), 80)}
    if not f["name"]:
        raise SiteError("Add your business name.")
    if len(f["does"]) < 10:
        raise SiteError("Tell us in a sentence what your business does.")
    copy = _ai_copy(f) or _plain_copy(f)
    copy["name"] = f["name"]
    return copy
