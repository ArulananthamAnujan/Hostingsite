"""
The order pipeline: take an order, charge it, then build it at the supplier.

The order of those three is the whole point. Nothing is provisioned until
Stripe says the money arrived, and nothing is charged twice because both
the checkout call and the fulfilment step are keyed on the order id.

An order moves forward only:

    new -> awaiting_payment -> paid -> provisioning -> active
                                            |
                                            +-> partial  (some lines failed)

A line that fails is recorded with its error and left alone. Nothing is
rolled back automatically: deleting a cPanel account or cancelling a domain
because a later line failed would destroy a customer's site over a bad
mailbox. Failures surface in the admin area and are finished by hand or by
calling fulfil() again, which skips the lines already done.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import sqlite3
import time
from typing import Any

import certs
from binarylane import BinaryLane, ServerError, hostname_ok, IMAGES as SERVER_IMAGES
from catalogue import ITEMS, MAIL_PLANS, MAIL_SERVER, PLANS, cents, storage_cost, storage_price, tld_of
from drive import Drive, DriveError
import mailer
from payments import LineItem, PaymentError, Stripe
from synergy import AuEligibility, Contact, Synergy, SynergyError, is_au

log = logging.getLogger("orders")

DB_PATH = os.environ.get("PROVISION_DB", "/var/lib/hostral/provision.db")
NAMESERVERS = os.environ.get(
    "HOSTRAL_NAMESERVERS", "ns1.nameserver.net.au,ns2.nameserver.net.au,ns3.nameserver.net.au"
).split(",")


class OrderError(RuntimeError):
    pass


# ---------------------------------------------------------------- storage

def db() -> sqlite3.Connection:
    directory = os.path.dirname(DB_PATH)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS orders (
               id            TEXT PRIMARY KEY,
               email         TEXT NOT NULL,
               business      TEXT NOT NULL,
               contact_json  TEXT NOT NULL,
               lines_json    TEXT NOT NULL,
               total_cents   INTEGER NOT NULL,
               cost_cents    INTEGER NOT NULL,
               state         TEXT NOT NULL,
               checkout_id   TEXT,
               checkout_url  TEXT,
               payment_ref   TEXT,
               result_json   TEXT NOT NULL DEFAULT '[]',
               error         TEXT,
               created       TEXT NOT NULL DEFAULT (datetime('now')),
               updated       TEXT NOT NULL DEFAULT (datetime('now'))
           )"""
    )
    return conn


def _row_to_order(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "business": row["business"],
        "state": row["state"],
        "total": row["total_cents"] / 100,
        "cost": row["cost_cents"] / 100,
        "lines": json.loads(row["lines_json"]),
        "results": json.loads(row["result_json"]),
        "checkout_url": row["checkout_url"],
        "error": row["error"],
        "created": row["created"],
    }


def get_order(order_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return _row_to_order(row) if row else None


def _set_state(order_id: str, state: str, **columns: Any) -> None:
    sets = ", ".join(["state = ?", "updated = datetime('now')"]
                     + [f"{k} = ?" for k in columns])
    with db() as conn:
        conn.execute(f"UPDATE orders SET {sets} WHERE id = ?",
                     [state, *columns.values(), order_id])


# ---------------------------------------------------------------- pricing

def price_order(lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    """Re-price every line from the catalogue. Whatever price the browser
    sent is discarded: that field is the one an attacker edits first."""
    if not lines:
        raise OrderError("an order needs at least one line")
    if len(lines) > 20:
        raise OrderError("too many lines in one order")

    priced: list[dict[str, Any]] = []
    for raw in lines:
        kind = str(raw.get("type", "")).lower()

        if kind == "hosting":
            plan = PLANS.get(str(raw.get("plan_id")))
            if not plan:
                raise OrderError(f"unknown plan {raw.get('plan_id')!r}")
            temp = bool(raw.get("temp"))
            domain = _temp_domain() if temp else _clean_domain(raw.get("domain"))
            if not temp and (domain == TEMP_ZONE or domain.endswith("." + TEMP_ZONE)):
                raise OrderError("That address belongs to Hostral. Enter your own domain, "
                                 "or choose the free temporary address.")
            priced.append({"type": "hosting", "plan_id": plan.id, "name": plan.name,
                           "domain": domain, "price": plan.price, "cost": round(plan.cost, 2),
                           "cycle": "monthly", "state": "pending", **({"temp": True} if temp else {})})

        elif kind == "domain":
            domain = _clean_domain(raw.get("domain"))
            tld = tld_of(domain)
            if not tld:
                raise OrderError(f"{domain} is not an extension we sell")
            years = int(raw.get("years") or 1)
            if not 1 <= years <= 10:
                raise OrderError("domains register for one to ten years")
            priced.append({"type": "domain", "name": domain, "domain": domain,
                           "years": years, "price": round(tld.price * years, 2),
                           "cost": round(tld.cost * years, 2),
                           "cycle": "annual", "state": "pending"})

        elif kind == "transfer":
            # A domain the customer already owns, moved to us. One year is
            # added to it, at the same price as a year's registration.
            domain = _clean_domain(raw.get("domain"))
            tld = tld_of(domain)
            if not tld:
                raise OrderError(f"{domain} is not an extension we can transfer")
            auth = str(raw.get("auth") or "").strip()
            if not 4 <= len(auth) <= 64 or any(c.isspace() for c in auth):
                raise OrderError("Enter the transfer code (also called an EPP or auth code) from your current provider")
            priced.append({"type": "transfer", "name": f"{domain} transfer", "domain": domain, "years": 1,
                           "price": round(tld.price, 2), "cost": round(tld.cost, 2),
                           "cycle": "annual", "state": "pending", "_auth": auth})

        elif kind == "storage":
            gb = int(raw.get("gb") or 0)
            if not 10 <= gb <= 100_000:
                raise OrderError("storage runs from 10 GB to 100 TB")
            priced.append({"type": "storage", "name": f"Drive {gb} GB", "gb": gb,
                           "price": storage_price(gb), "cost": storage_cost(gb),
                           "cycle": "monthly", "state": "pending"})

        elif kind == "item":
            item = ITEMS.get(str(raw.get("item_id")))
            if not item:
                raise OrderError(f"unknown product {raw.get('item_id')!r}")
            quantity = int(raw.get("quantity") or 1)
            if not 1 <= quantity <= 100:
                raise OrderError("quantity must be between 1 and 100")
            address = None
            server_opts = {}
            if item.id in certs.PRODUCTS:
                try:
                    server_opts = {"names": certs.names_for(item.id, raw.get("domain"))}
                except certs.CertError as exc:
                    raise OrderError(str(exc)) from exc
                server_opts["domain"] = server_opts["names"][0]
            elif item.id == "vps-self":
                host = str(raw.get("hostname") or "").strip().lower()
                os_name = str(raw.get("os") or "").strip().lower()
                if BinaryLane.configured():
                    # Built the moment it is paid for, so what to build is needed now.
                    if not hostname_ok(host):
                        raise OrderError("Give your server a name, such as web1 or server.yourbusiness.com.au")
                    if os_name not in SERVER_IMAGES:
                        raise OrderError("Choose the system for your server: Ubuntu, Debian or AlmaLinux")
                if hostname_ok(host) and os_name in SERVER_IMAGES:
                    server_opts = {"hostname": host, "os": os_name}
            if item.id in MAIL_PLANS:
                # A mailbox is made the moment it is paid for, so the address
                # has to be known, and one order line is one mailbox.
                address = str(raw.get("address") or "").strip().lower()
                local, _, dom = address.partition("@")
                if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", local or "") or local.endswith("."):
                    raise OrderError("Enter the email address you want, such as info@yourbusiness.com.au")
                _clean_domain(dom)
                quantity = 1
            priced.append({"type": "item", "item_id": item.id, "name": item.name,
                           **({"address": address, "domain": address.split("@")[1]} if address else {}),
                           **server_opts,
                           "quantity": quantity, "price": round(item.price * quantity, 2),
                           "cost": round(item.cost * quantity, 2),
                           "cycle": item.cycle, "state": "pending"})
        else:
            raise OrderError(f"unknown line type {kind!r}")

    total = sum(cents(line["price"]) for line in priced)
    cost = sum(cents(line["cost"]) for line in priced)
    return priced, total, cost


# A customer with no domain yet gets a free address under our own name, so the
# site can be built and seen straight away. It is a record in our own zone
# that points at the server their hosting was created on.
TEMP_ZONE = "hostral.com.au"
TEMP_LABEL = "sites"


def _temp_domain() -> str:
    return f"site-{secrets.token_hex(3)}.{TEMP_LABEL}.{TEMP_ZONE}"


def _point_temp(synergy: Synergy, domain: str, account: dict[str, Any]) -> bool:
    """Add the A record for a temporary address. True when it is in place."""
    import socket
    ip = ""
    info: dict[str, Any] = {}
    try:
        if account.get("hoid"):
            info = synergy.hosting_info(str(account["hoid"])) or {}
    except SynergyError as exc:
        log.warning("temporary address %s: could not read the service: %s", domain, exc)
    for key in ("serverIPAddress", "serverIP", "dedicatedIPv4", "ipAddress", "ip"):
        value = str(info.get(key) or account.get(key) or "")
        if re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", value):
            ip = value
            break
    if not ip:
        host = str(info.get("server") or account.get("server") or "")
        try:
            ip = socket.gethostbyname(host) if host else ""
        except OSError:
            ip = ""
    if not ip:
        log.error("temporary address %s: no server address found", domain)
        return False
    try:
        for name in (domain, "www." + domain):
            synergy.call("addDNSRecord", domainName=TEMP_ZONE, recordName=name, recordType="A",
                         recordContent=ip, recordTTL=3600, recordPrio=0)
    except SynergyError as exc:
        log.error("temporary address %s: record not added: %s", domain, exc)
        return False
    return True


def _certificate_on(panel: Any) -> bool:
    for h in panel.uapi("SSL", "installed_hosts").get("data") or []:
        cert = (h or {}).get("certificate") or {}
        if not int(cert.get("is_self_signed") or 0) and int(cert.get("not_after") or 0) > time.time():
            return True
    return False


def _certificate_try(synergy: Synergy, hoid: str, domain: str) -> bool:
    """One request for the free certificate. True once the site has it."""
    import sites
    url = str(synergy.call("hostingGetLogin", identifier=hoid, hoid=hoid).get("url") or "")
    panel = sites.Panel(url)
    if _certificate_on(panel):
        return True
    panel.uapi("SSL", "start_autossl_check")
    return False


def _start_certificate(synergy: Synergy, account: dict[str, Any]) -> None:
    """Ask the new hosting account for its free certificate straight away,
    and keep asking behind the scenes. A brand-new address is often not
    visible to the hosting server for its first hour, so the first request
    commonly fails (seen live, 25 Dec 2026); the later ones are what get the
    padlock on without the customer having to do anything. Never fails the
    order."""
    if getattr(synergy, "dry_run", False) or not account.get("hoid"):
        return
    hoid, domain = str(account["hoid"]), str(account.get("domain") or "")

    def keep_asking() -> None:
        for wait in (0, 600, 1800, 3600, 7200, 14400):
            time.sleep(wait)
            try:
                if _certificate_try(synergy, hoid, domain):
                    log.info("certificate for %s is on", domain)
                    return
            except Exception as exc:              # noqa: BLE001 - best effort only
                log.warning("certificate for %s not started: %s", domain, exc)
        log.error("certificate for %s still not issued after eight hours", domain)

    if os.environ.get("HOSTRAL_NO_WATCHERS") == "1":
        return
    import threading
    threading.Thread(target=keep_asking, name="cert-" + hoid, daemon=True).start()
    account["ssl_started"] = True


def temp_sites_this_week() -> int:
    """Temporary addresses all draw on one weekly allowance of new
    certificates for our own domain (the issuer allows about 50), so the
    count is watched and the owner is told well before it runs out."""
    with db() as conn:
        rows = conn.execute("SELECT lines_json FROM orders WHERE state IN ('active','partial','provisioning','paid') "
                            "AND created > datetime('now','-7 days')").fetchall()
    return sum(1 for r in rows for line in json.loads(r[0] or "[]") if line.get("temp"))


def _clean_domain(value: Any) -> str:
    domain = str(value or "").strip().lower().removeprefix("http://").removeprefix("https://")
    domain = domain.split("/")[0].removeprefix("www.")
    if not domain or "." not in domain or " " in domain:
        raise OrderError(f"{value!r} is not a domain name")
    if len(domain) > 253 or not all(
        part and len(part) <= 63 and part.strip("-") == part
        and all(c.isalnum() or c == "-" for c in part)
        for part in domain.split(".")
    ):
        raise OrderError(f"{value!r} is not a valid domain name")
    return domain


# ---------------------------------------------------------------- taking it

def create_order(email: str, business: str, contact: dict[str, Any],
                 lines: list[dict[str, Any]], stripe: Stripe,
                 success_url: str, cancel_url: str) -> dict[str, Any]:
    """Price it, record it, and hand back a Stripe payment page."""
    if "@" not in str(email or ""):
        raise OrderError("a valid email address is required")
    if not str(business or "").strip():
        raise OrderError("a business name is required")

    priced, total, cost = price_order(lines)

    # Validate the registrant details now rather than after taking money.
    if any(line["type"] == "domain" for line in priced):
        _registrant(contact)
        for line in priced:
            if line["type"] == "domain" and is_au(line["domain"]):
                _eligibility(contact)

    _set_renewals(priced)

    order_id = "ord_" + secrets.token_hex(8)
    for line in priced:                      # the code never goes into the order itself
        code = line.pop("_auth", None)
        if code:
            _keep_transfer_code(order_id, line["domain"], code)
    with db() as conn:
        conn.execute(
            """INSERT INTO orders (id, email, business, contact_json, lines_json,
                                   total_cents, cost_cents, state)
               VALUES (?,?,?,?,?,?,?,'new')""",
            (order_id, email, business, json.dumps(contact), json.dumps(priced), total, cost),
        )

    try:
        # The customer comes back to the site carrying their own order number,
        # which is all the status page needs to look it up.
        success_url = success_url.replace("{ORDER_ID}", order_id)
        cancel_url = cancel_url.replace("{ORDER_ID}", order_id)
        checkout = stripe.create_checkout(
            order_id=order_id,
            email=email,
            items=[LineItem(line["name"], cents(line["price"]), interval=line.get("renews"))
                   for line in priced],
            success_url=success_url,
            cancel_url=cancel_url,
        )
    except PaymentError as exc:
        _set_state(order_id, "failed", error=f"checkout: {exc}")
        raise

    _set_state(order_id, "awaiting_payment",
               checkout_id=checkout["id"], checkout_url=checkout["url"])
    log.info("order %s raised for %s, $%.2f", order_id, email, total / 100)
    return {"order_id": order_id, "checkout_url": checkout["url"], "total": total / 100}


def _set_renewals(priced: list[dict[str, Any]]) -> None:
    """Decide how each line renews. Hosting, storage and mailboxes renew
    monthly; a one-year domain and a certificate renew yearly. Stripe bills
    one interval per subscription, so in an order that mixes the two the
    monthly lines win and the yearly ones are charged once and flagged for a
    renewal invoice by hand."""
    for line in priced:
        if line.get("cycle") == "monthly":
            line["renews"] = "month"
        elif line.get("cycle") == "annual" and int(line.get("years") or 1) == 1:
            line["renews"] = "year"
        else:
            line["renews"] = None
    if {"month", "year"} <= {line["renews"] for line in priced}:
        # One subscription renews on one date. Rather than charge the yearly
        # part once and chase it by hand next year, keep them as two orders.
        raise OrderError("Please order monthly services (hosting, mailboxes, storage) and yearly ones "
                         "(domains, certificates) separately, so each renews on its own date.")


def find_by_subscription(subscription_id: str | None) -> dict[str, Any] | None:
    if not subscription_id:
        return None
    with db() as conn:
        row = conn.execute("SELECT * FROM orders WHERE payment_ref = ? ORDER BY created DESC",
                           (subscription_id,)).fetchone()
    return _row_to_order(row) if row else None


def _build_mailbox(line: dict[str, Any], contact: dict[str, Any], order: dict[str, Any],
                   synergy: Synergy) -> dict[str, Any]:
    """Create the mailbox and send its owner how to use it. The password is
    made here, goes into the email, and is kept nowhere."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    password = "".join(secrets.choice(alphabet) for _ in range(14)) + secrets.choice("!#*+-") + secrets.choice("23456789")
    made = synergy.mailbox_purchase(
        plan_name=MAIL_PLANS[line["item_id"]], address=line["address"], password=password,
        contact_email=order["email"],
        first_name=contact.get("first_name") or order["business"], last_name=contact.get("last_name") or "-")
    detail = {"address": line["address"], "hoid": made.get("hoid"), "server": MAIL_SERVER}
    try:
        import hosttools
        hosttools.write_mail_map()                 # Hostral Mail must not look for this one on a website's server
    except Exception as exc:                       # noqa: BLE001  the mailbox exists; this only helps its sign-in
        log.warning("webmail list not updated: %s", type(exc).__name__)
    try:
        mailer.mailbox_welcome(order["email"], order["business"], line["address"], password, MAIL_SERVER)
        detail["welcome_sent"] = True
    except mailer.MailError as exc:
        log.error("mailbox welcome for order %s not sent: %s", order["id"], exc)
        detail["welcome_sent"] = False
    return detail


def _build_server(line: dict[str, Any], order: dict[str, Any]) -> dict[str, Any]:
    """Create the customer's server and send them how to reach it. The root
    password is made here, goes into the email, and is kept nowhere."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    password = "".join(secrets.choice(alphabet) for _ in range(20)) + secrets.choice("!#*+-") + secrets.choice("23456789")
    try:
        detail = BinaryLane.from_env().create_server(line["hostname"], line["os"], password)
    except ServerError as exc:
        raise OrderError(str(exc.message)) from exc
    try:
        mailer.server_welcome(order["email"], order["business"], detail["hostname"], detail.get("ip"), line["os"], password)
        detail["welcome_sent"] = True
    except mailer.MailError as exc:
        log.error("server welcome for order %s not sent: %s", order["id"], exc)
        detail["welcome_sent"] = False
    return detail


def _servers(order: dict[str, Any]) -> list[dict[str, Any]]:
    """The virtual servers built on this order."""
    return [r["detail"] for r in order.get("results", [])
            if r.get("state") == "done" and (r.get("detail") or {}).get("server_id")]


# Transfer codes are the key to someone's domain. They are needed once, after
# payment, so they are kept apart from the order and removed once used.

def _transfer_table(conn: Any) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS transfer_codes (order_id TEXT, domain TEXT, code TEXT, PRIMARY KEY (order_id, domain))")


def _keep_transfer_code(order_id: str, domain: str, code: str) -> None:
    with db() as conn:
        _transfer_table(conn)
        conn.execute("INSERT OR REPLACE INTO transfer_codes VALUES (?,?,?)", (order_id, domain, code))


def _take_transfer_code(order_id: str, domain: str) -> str | None:
    with db() as conn:
        _transfer_table(conn)
        row = conn.execute("SELECT code FROM transfer_codes WHERE order_id = ? AND domain = ?", (order_id, domain)).fetchone()
    return row["code"] if row else None


def _forget_transfer_code(order_id: str, domain: str) -> None:
    with db() as conn:
        _transfer_table(conn)
        conn.execute("DELETE FROM transfer_codes WHERE order_id = ? AND domain = ?", (order_id, domain))


def _switchable(order: dict[str, Any]) -> list[dict[str, Any]]:
    """Every built service on the order that can be switched off and on:
    hosting accounts and mailboxes. Each carries what is needed to find it."""
    built = {r.get("line"): r for r in order.get("results", []) if r.get("state") == "done"}
    out = []
    for index, line in enumerate(order.get("lines", [])):
        result = built.get(str(index))
        if not result:
            continue
        detail = result.get("detail") or {}
        if line.get("type") == "hosting" and line.get("domain"):
            out.append({"label": line["domain"], "domain": line["domain"], "username": None,
                        "hoid": detail.get("hoid")})
        elif line.get("type") == "item" and line.get("address"):
            local, _, dom = line["address"].partition("@")
            out.append({"label": line["address"], "domain": dom, "username": local,
                        "hoid": detail.get("hoid")})
    return out


def _identifier(service: dict[str, Any], synergy: Synergy) -> str:
    """The supplier's own id for the service. It is stored when the service
    is made; if it was not, it is looked up rather than guessed."""
    if service.get("hoid"):
        return service["hoid"]
    found = synergy.find_service(service["domain"], service.get("username"))
    if found and found.get("hoid"):
        return found["hoid"]
    return service["domain"]


def _teams(order: dict[str, Any]) -> list[dict[str, Any]]:
    """The Drive teams built on this order."""
    out = []
    for r in order.get("results", []):
        d = r.get("detail") or {}
        if r.get("state") == "done" and r.get("type") == "storage" and d.get("group"):
            out.append(d)
    return out


def suspend_for_nonpayment(order_id: str, synergy: Synergy, state: str = "suspended") -> list[str]:
    """Switch the customer's hosting off. Nothing is deleted: files, mail and
    databases stay exactly as they were, and paying switches it back on."""
    order = get_order(order_id)
    if not order:
        raise OrderError(f"no such order {order_id}")
    done = []
    for service in _switchable(order):
        synergy.hosting_suspend(_identifier(service, synergy), "Payment overdue")
        done.append(service["label"])
    for team in _teams(order):
        Drive.from_env().suspend_team(team["group"])
        done.append(f"Drive team {team.get('folder') or team['group']}")
    for server in _servers(order):
        BinaryLane.from_env().power_off(server["server_id"])
        done.append(f"Server {server.get('hostname') or server['server_id']}")
    _set_state(order_id, state)
    return done


def restore_after_payment(order_id: str, synergy: Synergy) -> list[str]:
    order = get_order(order_id)
    if not order or order["state"] != "suspended":
        return []
    done = []
    for service in _switchable(order):
        synergy.hosting_unsuspend(_identifier(service, synergy))
        done.append(service["label"])
    for team in _teams(order):
        Drive.from_env().restore_team(team["group"])
        done.append(f"Drive team {team.get('folder') or team['group']}")
    for server in _servers(order):
        BinaryLane.from_env().power_on(server["server_id"])
        done.append(f"Server {server.get('hostname') or server['server_id']}")
    _set_state(order_id, "active")
    return done


def mark_paid(order_id: str, payment_ref: str | None = None) -> dict[str, Any] | None:
    """Called only from a verified Stripe webhook. Moving an order to paid
    twice is harmless; provisioning it twice is not, so the state guard
    below is what makes a replayed webhook a no-op."""
    order = get_order(order_id)
    if not order:
        log.warning("webhook for unknown order %s", order_id)
        return None
    if order["state"] not in ("new", "awaiting_payment"):
        log.info("order %s already past payment (%s)", order_id, order["state"])
        return order
    _set_state(order_id, "paid", payment_ref=payment_ref)
    return get_order(order_id)


# ---------------------------------------------------------------- building it

def fulfil(order_id: str, synergy: Synergy, b2_provision=None) -> dict[str, Any]:
    """Build everything the customer paid for. Safe to call again: a line
    already done is skipped."""
    order = get_order(order_id)
    if not order:
        raise OrderError(f"no such order {order_id}")
    if order["state"] in ("new", "awaiting_payment"):
        raise OrderError("that order has not been paid for")

    _set_state(order_id, "provisioning")
    contact = json.loads(_contact_json(order_id))
    lines = order["lines"]
    results = {r["line"]: r for r in order["results"]}

    for index, line in enumerate(lines):
        key = str(index)
        if results.get(key, {}).get("state") == "done":
            continue
        try:
            results[key] = {"line": key, "type": line["type"], "name": line["name"],
                            "state": "done", "at": _now(),
                            "detail": _build(line, contact, order, synergy, b2_provision)}
            log.info("order %s line %s (%s) done", order_id, key, line["name"])
        except (SynergyError, OrderError, ValueError) as exc:
            results[key] = {"line": key, "type": line["type"], "name": line["name"],
                            "state": "failed", "at": _now(), "error": str(exc)}
            log.error("order %s line %s (%s) failed: %s", order_id, key, line["name"], exc)

        with db() as conn:
            conn.execute("UPDATE orders SET result_json = ?, updated = datetime('now') "
                         "WHERE id = ?",
                         (json.dumps(list(results.values())), order_id))

    failed = [r for r in results.values() if r["state"] == "failed"]
    state = "partial" if failed else "active"
    _set_state(order_id, state,
               error="; ".join(r["error"] for r in failed)[:500] if failed else None)
    return get_order(order_id)


def _build(line: dict[str, Any], contact: dict[str, Any], order: dict[str, Any],
           synergy: Synergy, b2_provision) -> dict[str, Any]:
    kind = line["type"]

    if kind == "hosting":
        plan = PLANS[line["plan_id"]]
        try:
            account = synergy.hosting_purchase(
                plan_name=plan.synergy_plan,
                domain=line["domain"],
                email=order["email"],
                first_name=contact.get("first_name"),
                last_name=contact.get("last_name"),
            )
        except SynergyError as exc:
            # An earlier attempt that was cut off part-way can have created the
            # account already (seen live, 25 Dec 2026). Pick that account up
            # rather than fail the line; its password was never seen, so the
            # customer sets one from their account.
            if "already exists" not in str(exc).lower():
                raise
            found = synergy.find_service(line["domain"])
            if not found or not found.get("hoid"):
                raise
            log.warning("order %s: hosting for %s already existed, adopting it", order["id"], line["domain"])
            account = {"username": found.get("username"), "domain": line["domain"], "email": order["email"],
                       "password": None, "hoid": found.get("hoid"), "server": found.get("server"), "adopted": True}
        if line.get("temp"):
            account["temp"] = True
            account["temp_ready"] = _point_temp(synergy, line["domain"], account)
        _start_certificate(synergy, account)
        # Synergy has no welcome email for hosting, so this server sends it,
        # from Hostral. The password goes to the customer and nowhere else.
        password = account.pop("password", None)
        try:
            mailer.hosting_welcome(order["email"], order["business"], plan.name,
                                   line["domain"], account.get("username") or "", password)
            account["welcome_sent"] = True
        except mailer.MailError as exc:
            # The account exists and is paid for; do not fail the line over
            # an email. It shows in the admin view so the password can be
            # reset in the supplier panel and sent by hand.
            log.error("welcome email for order %s not sent: %s", order["id"], exc)
            account["welcome_sent"] = False
        return account

    if kind == "domain":
        check = synergy.check_domain(line["domain"])
        if not check["available"]:
            raise OrderError(f"{line['domain']} was taken before the order was paid")
        au = _eligibility(contact) if is_au(line["domain"]) else None
        registered = synergy.register_domain(
            domain=line["domain"], years=line["years"],
            contact=_registrant(contact), nameservers=[n.strip() for n in NAMESERVERS if n.strip()],
            au=au,
        )
        try:
            synergy.use_our_dns(line["domain"])
        except SynergyError as exc:           # tried again when the name is joined up (names.py)
            log.warning("order %s: %s does not keep its records here yet: %s", order["id"], line["domain"], exc)
        try:
            mailer.domain_welcome(order["email"], order["business"], line["domain"], line["years"])
        except mailer.MailError as exc:
            log.error("domain email for order %s not sent: %s", order["id"], exc)
        return registered

    if kind == "transfer":
        auth = _take_transfer_code(order["id"], line["domain"])
        if not auth:
            raise OrderError("the transfer code for this order is no longer held; ask the customer for it again")
        contact_plus = dict(contact, email=order["email"], organisation=order["business"])
        started = synergy.transfer_domain(line["domain"], auth, contact_plus)
        _forget_transfer_code(order["id"], line["domain"])
        try:
            mailer.transfer_started(order["email"], order["business"], line["domain"])
        except mailer.MailError as exc:
            log.error("transfer email for order %s not sent: %s", order["id"], exc)
        return started

    if kind == "storage":
        # What the customer bought is a drive they sign into, not a bucket.
        try:
            result = Drive.from_env().create_team(
                team_id=order["id"],
                name=order["business"],
                admin_email=order["email"],
                quota_gb=int(line["gb"]),
            )
        except DriveError as exc:
            raise OrderError(str(exc.message)) from exc
        return result

    if kind == "item":
        # Mailboxes, Microsoft 365 seats, SSL and VPS are ordered in the
        # Synergy panel for now. The order is recorded so nothing is lost,
        # and the admin area shows it as waiting.
        if line.get("item_id") in MAIL_PLANS:
            return _build_mailbox(line, contact, order, synergy)
        if line.get("item_id") in certs.PRODUCTS and line.get("names"):
            try:
                return certs.order(line, contact, order, synergy)
            except certs.CertError as exc:
                raise OrderError(str(exc)) from exc
        if line.get("item_id") == "vps-self" and line.get("hostname") and BinaryLane.configured():
            return _build_server(line, order)
        raise OrderError(f"{line['name']} is provisioned by hand in the Synergy panel")

    raise OrderError(f"nothing knows how to build a {kind} line")


# ---------------------------------------------------------------- helpers

def _contact_json(order_id: str) -> str:
    with db() as conn:
        row = conn.execute("SELECT contact_json FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not row:
        raise OrderError(f"no such order {order_id}")
    return row["contact_json"]


def _registrant(contact: dict[str, Any]) -> Contact:
    try:
        registrant = Contact(
            first_name=contact.get("first_name", ""),
            last_name=contact.get("last_name", ""),
            email=contact.get("email", ""),
            phone=contact.get("phone", ""),
            address=contact.get("address", ""),
            suburb=contact.get("suburb", ""),
            state=contact.get("state", ""),
            postcode=contact.get("postcode", ""),
            country=contact.get("country", "AU"),
            organisation=contact.get("organisation"),
        )
        registrant.check()
    except SynergyError as exc:
        raise OrderError(str(exc.message)) from exc
    return registrant


def _eligibility(contact: dict[str, Any]) -> AuEligibility:
    try:
        eligibility = AuEligibility(
            registrant_name=contact.get("registrant_name") or contact.get("organisation", ""),
            eligibility_type=contact.get("eligibility_type", ""),
            registrant_id=contact.get("abn") or contact.get("registrant_id"),
            registrant_id_type=contact.get("registrant_id_type") or (
                "ABN" if contact.get("abn") else None),
            eligibility_name=contact.get("eligibility_name"),
            eligibility_id=contact.get("eligibility_id"),
            eligibility_id_type=contact.get("eligibility_id_type"),
        )
        eligibility.check()
    except SynergyError as exc:
        raise OrderError(str(exc.message)) from exc
    return eligibility


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
