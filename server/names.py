"""Domain names after the sale.

  joining   a name bought with (or for) a website or a mailbox is connected to
            it by itself. Only what is missing is filled in: a record that is
            already there is never changed
  moving    a name on its way here from another company is followed until it
            arrives or is refused, and its owner is told either way
  servers   which name servers a name uses, and bringing its records here
  leaving   the code another company needs to take the name away from us
  contacts  who the name is registered to, and how to reach them

Every call first proves the name is on one of this customer's own orders.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import hosttools
import mailer
import manage
import orders as pipeline
from manage import ManageError
from synergy import SynergyError

log = logging.getLogger("names")

HERE = {"ok", "clienttransferprohibited", "clienthold", "clientupdateprohibited", "clientdeleteprohibited", "expired", "inactive", "active", "registered"}
REFUSED = {"transfer_rejected", "transfer_cancelled", "transfer_rejected_registry", "transfer_timeout",
           "ok_transfer_rejected", "ok_transfer_cancelled", "ok_transfer_timeout"}
WAITS = (60, 300, 900, 3600, 4 * 3600, 12 * 3600, 24 * 3600)      # between attempts at joining a name up


def _store() -> Any:
    con = pipeline.db()
    con.execute("CREATE TABLE IF NOT EXISTS name_moves (order_id TEXT NOT NULL, line INTEGER NOT NULL, domain TEXT NOT NULL, "
                "state TEXT NOT NULL, looked REAL NOT NULL DEFAULT 0, began REAL NOT NULL, PRIMARY KEY (order_id, line))")
    con.execute("CREATE TABLE IF NOT EXISTS name_joins (email TEXT NOT NULL, domain TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0, "
                "due REAL NOT NULL, PRIMARY KEY (email, domain))")
    return con


# ------------------------------------------------------------------ moving here

def move_state(order_id: Any, line_no: Any) -> str:
    """'here', 'refused', or 'moving' for a name being moved to us."""
    with _store() as con:
        row = con.execute("SELECT state FROM name_moves WHERE order_id=? AND line=?", (str(order_id), int(line_no))).fetchone()
    return row["state"] if row else "moving"


def follow_moves(synergy: Any, every: float = 1800) -> dict[str, int]:
    """Asks after every name still on its way. Each answer is final once: the
    owner is told, and a name that arrived becomes manageable."""
    done = {"here": 0, "refused": 0, "moving": 0}
    with pipeline.db() as con:
        rows = con.execute("SELECT id, email, business, lines_json, result_json FROM orders WHERE state IN ('active','partial','provisioning') "
                           "AND lines_json LIKE '%\"transfer\"%'").fetchall()
    for row in rows:
        built = {str(r.get("line")): r for r in json.loads(row["result_json"] or "[]")}
        for i, line in enumerate(json.loads(row["lines_json"] or "[]")):
            if line.get("type") != "transfer" or (built.get(str(i)) or {}).get("state") != "done":
                continue
            name = str(line.get("domain") or "").lower()
            with _store() as con:
                con.execute("INSERT OR IGNORE INTO name_moves (order_id, line, domain, state, began) VALUES (?,?,?,'moving',?)", (row["id"], i, name, time.time()))
                now = con.execute("SELECT state, looked, began FROM name_moves WHERE order_id=? AND line=?", (row["id"], i)).fetchone()
                if now["state"] != "moving" or now["looked"] > time.time() - every:
                    continue
                con.execute("UPDATE name_moves SET looked=? WHERE order_id=? AND line=?", (time.time(), row["id"], i))
            state = _asked(name, synergy, time.time() - now["began"])
            done[state] += 1
            if state == "moving":
                continue
            with _store() as con:          # only the one that marks it sends the email
                mine = con.execute("UPDATE name_moves SET state=? WHERE order_id=? AND line=? AND state='moving'", (state, row["id"], i)).rowcount
            if mine:
                _tell(row, name, state)
                if state == "here":
                    join_later(str(row["email"]), name)
    return done


def _asked(name: str, synergy: Any, age: float) -> str:
    try:
        info = synergy.call("domainInfo", domainName=name)
    except SynergyError as exc:
        # Not in our account at all. Early on that only means the request has
        # not been filed yet; after ten days it means it never will be.
        gone = re.search(r"does not exist|unable to retrieve domain", exc.message, re.I)
        return "refused" if gone and age > 10 * 86400 else "moving"
    words = {str(info.get(k) or "").strip().lower().replace(" ", "_") for k in ("domain_status", "transfer_status", "status")}
    if words & REFUSED:
        return "refused"
    return "here" if str(info.get("domain_status") or "").strip().lower().replace(" ", "") in HERE else "moving"


def _tell(order: Any, name: str, state: str) -> None:
    try:
        if state == "here":
            mailer.transfer_done(order["email"], order["business"], name)
        else:
            mailer.transfer_refused(order["email"], order["business"], name)
            mailer.owner_notice(f"A transfer was refused: {name}", f"The move of {name} to us was refused, cancelled or ran out of time.\n\n"
                                f"Customer: {order['email']}\nOrder:    {order['id']}\n\nThey have been told, and asked to reply with a new code. "
                                "If they no longer want it, refund the transfer.", reply_to=order["email"])
    except mailer.MailError as exc:
        log.error("news about %s not sent: %s", name, exc)


# --------------------------------------------------- joining up what belongs together

def _at(email: str, name: str) -> tuple[tuple[str, int] | None, tuple[str, int] | None]:
    """This customer's website whose own address is this name, and a mailbox
    of theirs at it."""
    import accounts
    site = box = None
    for order in accounts._orders_for(email):
        if order["state"] not in manage.LIVE:
            continue
        built = {str(r.get("line")): r.get("state") for r in order.get("results", [])}
        for i, line in enumerate(order["lines"]):
            if built.get(str(i)) != "done":
                continue
            if line.get("type") == "hosting" and str(line.get("domain") or "").lower() == name:
                site = site or (order["id"], i)
            if line.get("type") == "item" and str(line.get("address") or "").lower().endswith("@" + name):
                box = box or (order["id"], i)
    return site, box


def join_later(email: str, name: str, wait: float = 0) -> None:
    with _store() as con:
        con.execute("INSERT INTO name_joins (email, domain, tries, due) VALUES (?,?,0,?) ON CONFLICT(email, domain) DO UPDATE SET tries=0, due=excluded.due",
                    (email.lower(), name.lower(), time.time() + wait))


def forget_join(name: str) -> None:
    hosttools.forget_name(name.lower())
    with _store() as con:
        con.execute("DELETE FROM name_joins WHERE domain=?", (name.lower(),))


def after_order(order_id: str) -> None:
    """Notes every name an order touches, to be joined up."""
    order = pipeline.get_order(order_id)
    if not order:
        return
    names = set()
    for line in order["lines"]:
        if line.get("type") in ("domain", "hosting") and line.get("domain") and not line.get("temp"):
            names.add(str(line["domain"]).lower())
        if line.get("type") == "item" and line.get("address"):
            names.add(str(line["address"]).partition("@")[2].lower())
    for name in names:
        join_later(order["email"], name)


def join(email: str, name: str, synergy: Any) -> bool:
    """Connects a name registered with us to the customer's website and mail,
    where nothing is set yet. True when there is nothing left to do."""
    found = hosttools._mine(email, name)
    site, box = _at(email, name)
    if not found or not (site or box):
        return True
    now = manage.domain_view(email, *found, synergy)
    if not now["dns"]:
        if now["moved_in"]:                     # it came with name servers of its own; the owner decides when to change them
            return True
        synergy.use_our_dns(name)               # a new name whose switch to our records did not take the first time
        hosttools.forget_name(name)
        now = manage.domain_view(email, *found, synergy)
        if not now["dns"]:
            raise ManageError("The records of this name are not ready yet.")

    def there(host: str, kinds: tuple[str, ...]) -> bool:
        return any(str(r["name"]).lower().rstrip(".") == host and r["type"] in kinds for r in now["records"])
    if site and not there(name, ("A", "AAAA", "CNAME")):
        panel, _ = hosttools._open(email, *site, synergy)
        hosttools._point(email, name, panel, synergy)
    if not there(name, ("MX",)):
        if box:
            hosttools.box_fix(email, *box, {}, synergy)
        elif site:
            hosttools.mail_fix(email, *site, {"name": name}, synergy)
    if site:
        hosttools.forget(*site)
    return True


def run_joins(synergy: Any, only: str | None = None) -> int:
    """Works through the names waiting to be joined up. One that is not ready
    is tried again later, further apart each time, for about two days; after
    that its page in the dashboard still offers it in one press."""
    with _store() as con:
        rows = con.execute("SELECT email, domain, tries, due FROM name_joins WHERE due <= ?" + (" AND email = ?" if only else ""),
                           (time.time(), only.lower()) if only else (time.time(),)).fetchall()
    joined = 0
    for r in rows:
        with _store() as con:                   # held for ten minutes, so two workers never do the same one
            if not con.execute("UPDATE name_joins SET due=? WHERE email=? AND domain=? AND due=?", (time.time() + 600, r["email"], r["domain"], r["due"])).rowcount:
                continue
        try:
            ok = join(r["email"], r["domain"], synergy)
        except (ManageError, SynergyError) as exc:
            log.info("%s not joined up yet: %s", r["domain"], exc)
            ok = False
        except Exception:                       # noqa: BLE001  one bad name must not stop the others
            log.exception("joining %s", r["domain"])
            ok = False
        with _store() as con:
            if ok or r["tries"] >= len(WAITS):
                con.execute("DELETE FROM name_joins WHERE email=? AND domain=?", (r["email"], r["domain"]))
            else:
                con.execute("UPDATE name_joins SET tries=tries+1, due=? WHERE email=? AND domain=?", (time.time() + WAITS[r["tries"]], r["email"], r["domain"]))
        joined += ok
    return joined


# ------------------------------------------------------------------ name servers

_HOST = re.compile(r"(?=.{4,200}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
PARTS = ("www", "mail", "webmail", "smtp", "imap", "pop", "ftp", "cpanel", "autodiscover", "autoconfig", "m", "shop", "store", "blog", "app", "api", "portal",
         "members", "booking", "bookings", "help", "support", "remote", "vpn", "dev", "staging", "test", "cdn", "static", "img", "email", "news", "go", "links",
         "lyncdiscover", "sip", "enterpriseregistration", "enterpriseenrollment", "msoid", "calendar", "drive", "docs", "status")
TEXTS = ("_dmarc", "default._domainkey", "google._domainkey", "k1._domainkey", "k2._domainkey", "k3._domainkey", "s1._domainkey", "s2._domainkey", "selector1._domainkey",
         "selector2._domainkey", "mail._domainkey", "dkim._domainkey", "zoho._domainkey", "zmail._domainkey", "mandrill._domainkey", "smtp._domainkey", "mx._domainkey",
         "krs._domainkey", "fm1._domainkey", "fm2._domainkey", "fm3._domainkey", "protonmail._domainkey", "protonmail2._domainkey", "protonmail3._domainkey",
         "_github-challenge", "_acme-challenge", "_mta-sts", "_smtp._tls")
SERVICES = ("_autodiscover._tcp", "_sip._tls", "_sipfederationtls._tcp", "_imaps._tcp", "_submission._tcp", "_caldavs._tcp", "_carddavs._tcp")


def _public(synergy: Any, name: str, kind: str) -> list[str]:
    return hosttools._look_up(synergy, name, kind)


def find_records(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """The records a name has now, as far as they can be seen from outside. No
    one can list them all: a part with an unusual name stays unseen, so the
    owner is shown this list before anything is switched."""
    name = manage._domain(email, order_id, line_no)
    asks = [(name, k) for k in ("A", "AAAA", "MX", "TXT", "CAA")] + [(f"{p}.{name}", "ANY") for p in PARTS] + [(f"{t}.{name}", "TEXT") for t in TEXTS] + [(f"{s}.{name}", "SRV") for s in SERVICES]
    odd = f"{secrets.token_hex(6)}.{name}"

    def ask(what: tuple[str, str]) -> list[dict[str, Any]]:
        host, kind = what
        out = []
        kinds = ("CNAME", "A", "AAAA") if kind == "ANY" else ("CNAME", "TXT") if kind == "TEXT" else (kind,)
        for k in kinds:
            for v in _public(synergy, host, k):
                prio, body = (v.partition(" ")[0], v.partition(" ")[2]) if k in ("MX", "SRV") and " " in v else ("0", v)
                out.append({"type": k, "name": host, "content": body.rstrip(".") if k in ("MX", "CNAME", "SRV") else body, "prio": int(prio) if prio.isdigit() else 0})
            if k == "CNAME" and out:                # an alias stands alone
                break
        return out
    with ThreadPoolExecutor(max_workers=16) as pool:
        catch = {(r["type"], r["content"]) for r in pool.submit(ask, (odd, "ANY")).result()}      # a name that answers for everything
        found = [r for got in pool.map(ask, asks) for r in got]
    seen, out = set(), []
    for r in ([{"type": k, "name": f"*.{name}", "content": c, "prio": 0} for k, c in sorted(catch)] + found):
        key = (r["type"], r["name"], r["content"])
        if key in seen or (r["name"] not in (name, f"*.{name}") and (r["type"], r["content"]) in catch):
            continue
        seen.add(key)
        out.append(r)
    now = _public(synergy, name, "NS")
    return {"domain": name, "found": out, "servers": sorted(now)}


def use_ours(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """Keeps this name's records here from now on, starting with a copy of the
    ones it has. The copy is read before the switch and written straight after
    it, so a website or mailbox that works keeps working."""
    name = manage._domain(email, order_id, line_no)
    had = find_records(email, order_id, line_no, {}, synergy)["found"] if b.get("copy", True) else []
    try:
        synergy.use_our_dns(name)
    except SynergyError as exc:
        raise manage._plain(exc, "change the name servers") from exc
    forget_join(name)
    now = manage.domain_view(email, order_id, line_no, synergy)
    held = {(r["type"], str(r["name"]).lower().rstrip("."), str(r["content"]).strip('"').rstrip(".")) for r in now["records"]}
    missed = []
    for r in had:
        if (r["type"], r["name"], r["content"].rstrip(".")) in held:
            continue
        try:
            manage.dns_save(email, order_id, line_no, {**r, "ttl": 3600}, synergy)
        except ManageError:
            missed.append(f"{r['type']} {r['name']}")
    if missed:
        log.warning("%s: %d records not copied", name, len(missed))
    return dict(manage.domain_view(email, order_id, line_no, synergy), copied=len(had) - len(missed), missed=missed[:20])


def set_servers(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    name = manage._domain(email, order_id, line_no)
    wanted = []
    for s in b.get("servers") if isinstance(b.get("servers"), list) else []:
        s = str(s or "").strip().lower().rstrip(".")
        if s and s not in wanted:
            wanted.append(s)
    if not 2 <= len(wanted) <= 6:
        raise ManageError("Enter at least two name servers.")
    for s in wanted:
        if not _HOST.fullmatch(s):
            raise ManageError(f"{s[:80]} is not a name server's name. They look like ns1.example.com.")
    try:
        synergy.update_nameservers(name, wanted)
    except SynergyError as exc:
        raise manage._plain(exc, "change the name servers") from exc
    forget_join(name)
    return manage.domain_view(email, order_id, line_no, synergy)


# ------------------------------------------------------------------ leaving

def leave_code(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """The code another company needs. The password is asked for again, because
    whoever holds this code can take the name, and the owner is always told."""
    import accounts
    name = manage._domain(email, order_id, line_no)
    try:
        accounts.prove(email, b.get("password"))
    except accounts.AccountError as exc:
        raise ManageError(str(exc)) from exc
    try:
        info = synergy.call("domainInfo", domainName=name)
        if not re.search(r"\.(au|uk)$", name) and "transferprohibited" in str(info.get("domain_status") or "").lower():
            synergy.call("unlockDomain", domainName=name)
    except SynergyError as exc:
        raise manage._plain(exc, "read the transfer code") from exc
    code = str(info.get("domainPassword") or "").strip()
    if not code:
        raise ManageError("The registry has no transfer code for this name yet. Send us a message and we will get one for you.")
    try:
        mailer.send(email, f"The transfer code for {name} was shown",
                    "\n".join(["Hello,", "", f"Someone signed in to your Hostral account just asked for the transfer code of {name}.",
                               "With that code, another company can take the name over from us.", "",
                               "If it was you, there is nothing to do. If it was not, change your Hostral password now and",
                               "reply to this email straight away.", "", "Hostral"]))
    except mailer.MailError as exc:
        log.error("transfer code notice for %s not sent: %s", name, exc)
    return {"domain": name, "code": code}


# ------------------------------------------------------------------ contacts

FIELDS = ("firstname", "lastname", "organisation", "email", "phone", "address", "suburb", "state", "postcode", "country")
STATES = ("ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA")


def contacts(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    name = manage._domain(email, order_id, line_no)
    try:
        hidden = str(synergy.call("domainInfo", domainName=name).get("idProtect") or "").lower() == "enabled"
        who = synergy.call("listProtectedContacts" if hidden else "listContacts", domainName=name).get("registrant") or {}
    except SynergyError as exc:
        raise manage._plain(exc, "read the contact details") from exc
    out = {f: str(who.get(f) or "") for f in FIELDS}
    out["address"] = out["address"] or ", ".join(str(who.get(f"address{i}") or "") for i in (1, 2, 3) if who.get(f"address{i}"))
    return {"domain": name, "contact": out, "states": list(STATES)}


def contacts_save(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> dict[str, Any]:
    """New details for reaching the owner. The owner itself, the organisation
    a name is registered to, is not changed here: the registry treats that as
    handing the name to someone else."""
    now = contacts(email, order_id, line_no, {}, synergy)["contact"]
    v = {f: str(b.get(f) if b.get(f) is not None else now[f]).strip()[:200] for f in FIELDS}
    v["organisation"] = now["organisation"]
    if not all(v[f] for f in ("firstname", "lastname", "email", "phone", "address", "suburb", "postcode")):
        raise ManageError("Fill in every box.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v["email"]):
        raise ManageError("Enter a full email address.")
    if any(ord(c) < 32 for f in FIELDS for c in v[f]):
        raise ManageError("Use plain text only.")
    v["country"] = (v["country"] or "AU").upper()
    if v["country"] == "AU":
        v["state"] = v["state"].upper()
        if v["state"] not in STATES:
            raise ManageError("Choose a state.")
        digits = re.sub(r"\D", "", v["phone"])
        digits = digits[2:] if v["phone"].startswith("+61") else digits[1:] if digits.startswith("0") else digits
        if len(digits) != 9:
            raise ManageError("Enter an Australian phone number with its area code, such as 03 9000 1234.")
        v["phone"] = "+61." + digits
    elif not re.fullmatch(r"\+\d{1,3}\.\d{5,15}", v["phone"]):
        raise ManageError("Write the phone number like +64.41234567.")
    fields: dict[str, Any] = {}
    for who in ("registrant", "admin", "technical", "billing"):
        for f in FIELDS:
            fields[f"{who}_{f}"] = [v[f]] if f == "address" else v[f]
    try:
        synergy.call("updateContact", domainName=manage._domain(email, order_id, line_no), **fields)
    except SynergyError as exc:
        raise manage._plain(exc, "save those details") from exc
    return {"domain": manage._domain(email, order_id, line_no), "contact": v, "states": list(STATES)}


CALLS = {
    ("records", "GET"): find_records, ("ourdns", "POST"): use_ours, ("nameservers", "POST"): set_servers,
    ("leave", "POST"): leave_code, ("contact", "GET"): contacts, ("contact", "POST"): contacts_save,
}
