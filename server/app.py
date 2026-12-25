"""
Provisioning webhook for Hostral Hosting.

Blesta calls this when a storage service is created, suspended, unsuspended
or cancelled. It runs on your own server, holds the Backblaze master key in
its environment, and never exposes it to a browser.

Run:  gunicorn -w 2 -b 127.0.0.1:8080 app:app
Put it behind nginx with TLS, and let only the billing server reach it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import time
import threading
import sqlite3
from functools import wraps

from flask import Flask, Response, jsonify, request

from b2 import B2Client, B2Error, Tenant

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("provision")

app = Flask(__name__)
SHARED_SECRET = os.environ.get("PROVISION_SECRET", "")
DB_PATH = os.environ.get("PROVISION_DB", "/var/lib/hostral/provision.db")


# ---------------------------------------------------------------- state

def db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS tenants (
               service_id   TEXT PRIMARY KEY,
               customer_ref TEXT NOT NULL,
               bucket_id    TEXT NOT NULL,
               bucket_name  TEXT NOT NULL,
               key_id       TEXT NOT NULL,
               endpoint     TEXT NOT NULL,
               quota_gb     INTEGER NOT NULL,
               state        TEXT NOT NULL DEFAULT 'active',
               created      TEXT NOT NULL DEFAULT (datetime('now'))
           )"""
    )
    return conn


def save_tenant(service_id: str, customer_ref: str, t: Tenant, state: str = "active") -> None:
    with db() as conn:
        conn.execute(
            """INSERT INTO tenants (service_id, customer_ref, bucket_id, bucket_name, key_id, endpoint, quota_gb, state)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(service_id) DO UPDATE SET
                 bucket_id=excluded.bucket_id, bucket_name=excluded.bucket_name,
                 key_id=excluded.key_id, quota_gb=excluded.quota_gb, state=excluded.state""",
            (service_id, customer_ref, t.bucket_id, t.bucket_name, t.key_id, t.endpoint, t.quota_gb, state),
        )


def load_tenant(service_id: str) -> tuple[Tenant, sqlite3.Row] | tuple[None, None]:
    with db() as conn:
        row = conn.execute("SELECT * FROM tenants WHERE service_id=?", (service_id,)).fetchone()
    if not row:
        return None, None
    return (
        Tenant(
            bucket_id=row["bucket_id"],
            bucket_name=row["bucket_name"],
            key_id=row["key_id"],
            application_key="",  # never stored; keys are write-once
            endpoint=row["endpoint"],
            quota_gb=row["quota_gb"],
        ),
        row,
    )


# ---------------------------------------------------------------- auth

STATIC_KEY = os.environ.get("PROVISION_API_KEY", "")


def signed(fn):
    """Authenticate the caller.

    Preferred: an HMAC-SHA256 of the raw body in X-Signature, keyed on
    PROVISION_SECRET. Nothing replayable travels over the wire.

    Fallback for Blesta's Universal Module, which cannot compute an HMAC:
    a static token in X-Api-Key, enabled only when PROVISION_API_KEY is set.
    If you use it, restrict this service in nginx to the billing server's IP
    and keep it on TLS, because the token is replayable on its own.
    """

    @wraps(fn)
    def wrapper(*a, **kw):
        if not SHARED_SECRET and not STATIC_KEY:
            log.error("neither PROVISION_SECRET nor PROVISION_API_KEY is set; refusing every call")
            return jsonify(error="server not configured"), 500

        if SHARED_SECRET:
            sent = request.headers.get("X-Signature", "")
            expected = hmac.new(SHARED_SECRET.encode(), request.get_data(), hashlib.sha256).hexdigest()
            if hmac.compare_digest(sent, expected):
                return fn(*a, **kw)

        if STATIC_KEY and hmac.compare_digest(request.headers.get("X-Api-Key", ""), STATIC_KEY):
            return fn(*a, **kw)

        log.warning("rejected call from %s", request.remote_addr)
        return jsonify(error="not authorised"), 401

    return wrapper


def body() -> dict:
    try:
        return json.loads(request.get_data() or b"{}")
    except ValueError:
        return {}


# ---------------------------------------------------------------- routes

@app.get("/health")
def health():
    return jsonify(ok=True)


@app.post("/provision")
@signed
def provision():
    """Create the customer's bucket and key. Safe to retry."""
    d = body()
    service_id = str(d.get("service_id") or "")
    customer_ref = str(d.get("customer_ref") or "")
    quota_gb = int(d.get("quota_gb") or 0)
    if not service_id or not customer_ref or quota_gb <= 0:
        return jsonify(error="service_id, customer_ref and quota_gb are required"), 400

    existing, row = load_tenant(service_id)
    if existing:
        # Already provisioned. Return what we know rather than making a second bucket.
        return jsonify(status="exists", bucket=existing.bucket_name, endpoint=existing.endpoint), 200

    try:
        tenant = B2Client().provision(customer_ref, quota_gb)
    except B2Error as e:
        log.exception("provision failed for %s", customer_ref)
        return jsonify(error=str(e), code=e.code), 502

    save_tenant(service_id, customer_ref, tenant)
    # The application key is shown once, here. Blesta stores it against the
    # service and shows it to the customer; it is not kept in this database.
    return jsonify(
        status="created",
        bucket=tenant.bucket_name,
        endpoint=tenant.endpoint,
        key_id=tenant.key_id,
        application_key=tenant.application_key,
        quota_gb=tenant.quota_gb,
    ), 201


@app.post("/usage")
@signed
def usage():
    """Current usage, and stop writes if the quota is passed."""
    d = body()
    tenant, row = load_tenant(str(d.get("service_id") or ""))
    if not tenant:
        return jsonify(error="unknown service"), 404
    try:
        result = B2Client().enforce_quota(tenant, grace=float(d.get("grace") or 1.0))
    except B2Error as e:
        return jsonify(error=str(e), code=e.code), 502
    if result["action"] == "writes_stopped":
        with db() as conn:
            conn.execute(
                "UPDATE tenants SET key_id=?, state='over_quota' WHERE service_id=?",
                (result["new_key_id"], row["service_id"]),
            )
    return jsonify(result)


@app.post("/resize")
@signed
def resize():
    """Change the sold quota. An upgrade also restores writes."""
    d = body()
    service_id = str(d.get("service_id") or "")
    quota_gb = int(d.get("quota_gb") or 0)
    tenant, row = load_tenant(service_id)
    if not tenant:
        return jsonify(error="unknown service"), 404
    if quota_gb <= 0:
        return jsonify(error="quota_gb is required"), 400

    out = {"status": "resized", "quota_gb": quota_gb}
    if row["state"] == "over_quota" and quota_gb > tenant.quota_gb:
        try:
            key = B2Client().restore_writes(tenant, old_key_id=tenant.key_id)
        except B2Error as e:
            return jsonify(error=str(e), code=e.code), 502
        out |= {"key_id": key["key_id"], "application_key": key["application_key"], "writes": "restored"}
        with db() as conn:
            conn.execute(
                "UPDATE tenants SET quota_gb=?, key_id=?, state='active' WHERE service_id=?",
                (quota_gb, key["key_id"], service_id),
            )
        return jsonify(out)

    with db() as conn:
        conn.execute("UPDATE tenants SET quota_gb=? WHERE service_id=?", (quota_gb, service_id))
    return jsonify(out)


@app.post("/suspend")
@signed
def suspend():
    """Non-payment. Revoke the key; the data stays."""
    d = body()
    tenant, row = load_tenant(str(d.get("service_id") or ""))
    if not tenant:
        return jsonify(error="unknown service"), 404
    try:
        B2Client().revoke_key(tenant.key_id)
    except B2Error as e:
        return jsonify(error=str(e), code=e.code), 502
    with db() as conn:
        conn.execute("UPDATE tenants SET state='suspended' WHERE service_id=?", (row["service_id"],))
    return jsonify(status="suspended", bucket=tenant.bucket_name)


@app.post("/unsuspend")
@signed
def unsuspend():
    d = body()
    tenant, row = load_tenant(str(d.get("service_id") or ""))
    if not tenant:
        return jsonify(error="unknown service"), 404
    try:
        key = B2Client().restore_writes(tenant)
    except B2Error as e:
        return jsonify(error=str(e), code=e.code), 502
    with db() as conn:
        conn.execute(
            "UPDATE tenants SET key_id=?, state='active' WHERE service_id=?",
            (key["key_id"], row["service_id"]),
        )
    return jsonify(status="active", key_id=key["key_id"], application_key=key["application_key"])


@app.post("/terminate")
@signed
def terminate():
    """Cancellation. Keys die now; data is kept unless you explicitly say otherwise."""
    d = body()
    tenant, row = load_tenant(str(d.get("service_id") or ""))
    if not tenant:
        return jsonify(error="unknown service"), 404
    try:
        result = B2Client().terminate(tenant, delete_data=bool(d.get("delete_data")))
    except B2Error as e:
        return jsonify(error=str(e), code=e.code), 502
    with db() as conn:
        conn.execute("UPDATE tenants SET state='terminated' WHERE service_id=?", (row["service_id"],))
    return jsonify(result)


# ---------------------------------------------------------------- orders
#
# The three routes below are the order pipeline: the website posts an order,
# Stripe tells us it was paid, and only then does anything get built at a
# supplier. /orders is the one route a customer's browser reaches, so it is
# rate limited and takes no authentication; everything else stays signed.

import accounts
import catalogue
import mailer
import orders as order_pipeline
from orders import OrderError
from payments import PaymentError, Stripe, paid_order_id, subscription_event
from synergy import Synergy, SynergyError

SITE_URL = os.environ.get("HOSTRAL_SITE_URL", "https://hostral.com.au")
_recent: dict[str, list[float]] = {}

# The shopfront is on one hostname and this service on another, so a browser
# will refuse to post an order unless told the site is allowed to. Only the
# two order routes are opened, and only to our own site: everything else on
# this server stays unreachable from any web page.
ALLOWED_ORIGINS = {SITE_URL, SITE_URL.replace("https://", "https://www.")} | {
    o.strip() for o in os.environ.get("HOSTRAL_EXTRA_ORIGINS", "").split(",") if o.strip()}


@app.after_request
def cors(reply):
    origin = request.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS and request.path.startswith(("/orders", "/domains", "/contact", "/config", "/account", "/chat", "/desk")) \
            and not request.path.endswith("/fulfil"):
        reply.headers["Access-Control-Allow-Origin"] = origin
        reply.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        reply.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Chat-Token, X-Desk-Key"
        reply.headers["Vary"] = "Origin"
    return reply


def _rate_limited(ip: str, limit: int = 10, window: int = 300) -> bool:
    import time as _time
    now = _time.time()
    hits = [t for t in _recent.get(ip, []) if now - t < window]
    hits.append(now)
    _recent[ip] = hits
    if len(_recent) > 10_000:          # keep the table from growing forever
        _recent.clear()
    return len(hits) > limit


def _b2_for_orders(order_id: str, quota_gb: int) -> dict:
    """Storage lines go through the same B2 path as everything else."""
    tenant = B2Client().provision(order_id, quota_gb)
    save_tenant(f"{order_id}-storage", order_id, tenant)
    return {"bucket": tenant.bucket_name, "endpoint": tenant.endpoint,
            "key_id": tenant.key_id, "quota_gb": tenant.quota_gb}


def _client_ip() -> str:
    """The visitor's address. nginx sits in front, so remote_addr is always
    127.0.0.1; the real address is in the header nginx sets."""
    return (request.headers.get("X-Real-IP")
            or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.remote_addr or "unknown")


_domain_cache: dict[str, tuple[float, dict]] = {}


@app.get("/domains/check")
def domain_check():
    """Is this name free, in each extension we sell? Asked of the registry
    live: the site must never call a name available on a guess."""
    import re as _re, time as _time
    from concurrent.futures import ThreadPoolExecutor
    name = _re.sub(r"[^a-z0-9-]", "", str(request.args.get("name", "")).lower()).strip("-")
    if not (2 <= len(name) <= 63):
        return jsonify(error="enter a name of 2 to 63 letters, digits or hyphens"), 400
    now = _time.time()
    hit = _domain_cache.get(name)
    if hit and now - hit[0] < 120:
        if request.args.get("stream"):
            import json as _j
            return Response("".join(_j.dumps(r) + "\n" for r in hit[1]["results"]), mimetype="application/x-ndjson",
                            headers={"Cache-Control": "no-store"})
        return jsonify(hit[1])
    if _rate_limited("dom:" + _client_ip(), limit=30, window=300):
        return jsonify(error="too many searches; try again in a few minutes"), 429
    synergy = Synergy.from_env()

    def one(tld: str) -> dict:
        full = name + tld
        try:
            return {"domain": full, "tld": tld, "available": bool(synergy.check_domain(full)["available"])}
        except Exception as exc:  # could not ask: say so, never guess
            log.warning("domain check failed for %s: %s", full, exc)
            return {"domain": full, "tld": tld, "available": None}

    if request.args.get("stream"):
        # Each ending is sent the moment the registry answers for it, so the
        # visitor sees the fast ones without waiting for the slowest.
        import json as _json
        from concurrent.futures import as_completed

        def lines():
            results = []
            pool = ThreadPoolExecutor(max_workers=6)
            try:
                for done in as_completed([pool.submit(one, t) for t in catalogue.TLDS.keys()]):
                    r = done.result()
                    results.append(r)
                    yield _json.dumps(r) + "\n"
            finally:
                pool.shutdown(wait=False)
            if len(results) == len(catalogue.TLDS) and all(r["available"] is not None for r in results):
                if len(_domain_cache) > 2000:
                    _domain_cache.clear()
                order = list(catalogue.TLDS.keys())
                results.sort(key=lambda r: order.index(r["tld"]))
                _domain_cache[name] = (_time.time(), {"name": name, "results": results})

        return Response(lines(), mimetype="application/x-ndjson",
                        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(one, list(catalogue.TLDS.keys())))
    out = {"name": name, "results": results}
    if all(r["available"] is not None for r in results):
        if len(_domain_cache) > 2000:
            _domain_cache.clear()
        _domain_cache[name] = (now, out)
    return jsonify(out)


@app.post("/orders")
def place_order():
    """Price an order and return a Stripe payment page. Nothing is built
    here: the customer has not paid yet."""
    if _rate_limited(_client_ip()):
        return jsonify(error="too many orders from this address; try again shortly"), 429
    d = body()
    # Never take money for something that cannot be delivered yet.
    if any(isinstance(l, dict) and str(l.get("type", "")).lower() == "storage" for l in (d.get("lines") or [])) \
            and not (os.environ.get("DRIVE_URL") or os.environ.get("DRIVE_DRY_RUN")):
        return jsonify(error="Hostral Drive is not open for orders yet. "
                             "Use the contact form and we will tell you the day it opens."), 503
    # Never take money for a transfer the registry will refuse.
    for line in (d.get("lines") or []):
        if isinstance(line, dict) and line.get("type") == "transfer":
            name = str(line.get("domain") or "").strip().lower()
            try:
                Synergy.from_env().can_transfer(name, str(line.get("auth") or "").strip())
            except SynergyError as exc:
                if exc.status in ("NETWORK", "ERR_LOGIN", "ERR_AUTH") or str(exc.status).startswith("HTTP_"):
                    return jsonify(error="We could not check that transfer just now. Try again in a minute."), 503
                return jsonify(error=f"{name} cannot be transferred yet. Check the transfer code, and that the "
                                     "domain is unlocked at your current provider."), 409
    # Never take money for a name that is already registered.
    for line in (d.get("lines") or []):
        if isinstance(line, dict) and str(line.get("type", "")).lower() == "domain" and line.get("domain"):
            name = str(line["domain"]).lower().strip()
            try:
                free = Synergy.from_env().check_domain(name)["available"]
            except SynergyError:
                log.exception("could not check %s before payment", name)
                return jsonify(error="we could not check that domain just now; please try again in a minute"), 503
            if not free:
                return jsonify(error=f"{name} is already registered. Choose another name, "
                                     "or order hosting on its own if the domain is yours."), 409
    try:
        result = order_pipeline.create_order(
            email=str(d.get("email") or ""),
            business=str(d.get("business") or ""),
            contact=d.get("contact") or {},
            lines=d.get("lines") or [],
            stripe=Stripe.from_env(),
            success_url=SITE_URL + "/?order={ORDER_ID}",
            cancel_url=SITE_URL + "/?cancelled={ORDER_ID}",
        )
    except OrderError as e:
        return jsonify(error=str(e)), 400
    except PaymentError as e:
        log.exception("checkout failed")
        return jsonify(error=str(e)), 502
    return jsonify(result), 201


_BUILDING: set[str] = set()
_BUILDING_LOCK = threading.Lock()


@app.post("/webhooks/stripe")
def stripe_webhook():
    """Stripe's word that the money arrived. Unsigned bodies are ignored.

    Stripe retries for days if we do not answer 200, so a failure to build
    something is answered 200 with the order left in `partial` rather than
    inviting an endless retry of a payment that did succeed.
    """
    try:
        stripe = Stripe.from_env()
        event = stripe.verify_webhook(request.get_data(),
                                      request.headers.get("Stripe-Signature", ""))
    except PaymentError as e:
        log.warning("rejected webhook from %s: %s", request.remote_addr, e)
        return jsonify(error="bad signature"), 400

    later = subscription_event(event)
    if later:
        return _subscription_changed(later)

    order_id = paid_order_id(event)
    if not order_id:
        return jsonify(ignored=event.get("type")), 200

    session = event.get("data", {}).get("object", {})
    order = order_pipeline.mark_paid(
        order_id, payment_ref=session.get("subscription") or session.get("payment_intent"))
    if not order:
        return jsonify(error="unknown order"), 200
    if order["state"] not in ("paid", "provisioning", "partial"):
        return jsonify(status=order["state"]), 200

    session_ref = session.get("payment_intent") or session.get("subscription")

    def build() -> str:
        try:
            done = order_pipeline.fulfil(order_id, Synergy.from_env(), b2_provision=_b2_for_orders)
        except (SynergyError, OrderError, B2Error) as e:
            log.exception("fulfilment failed for %s", order_id)
            _tell_owner(order_id, session_ref, crashed=str(e))
            return "failed"
        except Exception:
            log.exception("fulfilment crashed for %s", order_id)
            _tell_owner(order_id, session_ref, crashed="unexpected error, see the server log")
            return "failed"
        finally:
            with _BUILDING_LOCK:
                _BUILDING.discard(order_id)
        _tell_owner(order_id, session_ref)
        try:                                   # connect a new name to the website and mailbox it was bought with
            import names
            names.after_order(order_id)
            names.run_joins(Synergy.from_env(), only=done["email"])
        except Exception:
            log.exception("joining up order %s", order_id)
        try:
            used = order_pipeline.temp_sites_this_week()
            if used >= 35 and any(line.get("temp") for line in done.get("lines", [])):
                mailer.owner_notice(f"Temporary addresses: {used} used this week",
                                    f"{used} new sites have been given a temporary address in the last seven days. "
                                    "The certificate issuer allows about 50 new certificates a week for hostral.com.au; "
                                    "past that, new temporary sites get no padlock until the week rolls over. "
                                    "Customers with their own domain are not affected.")
        except Exception:
            log.exception("could not check the temporary address count")
        return done["state"]

    with _BUILDING_LOCK:
        if order_id in _BUILDING:
            return jsonify(status="provisioning"), 200
        _BUILDING.add(order_id)
    # Creating a hosting account can take the supplier longer than Stripe (or
    # this server's worker) will wait, and a request cut off part-way leaves
    # the order half built. So Stripe is answered at once and the building
    # happens behind it; the customer's page polls the order until it is done.
    if os.environ.get("HOSTRAL_NO_WATCHERS") == "1":
        return jsonify(status=build()), 200
    threading.Thread(target=build, name="build-" + order_id, daemon=True).start()
    return jsonify(status="provisioning"), 200


def _subscription_changed(ev: dict):
    """A renewal that failed, a renewal that was paid, or a subscription that
    ended. Always answered 200: Stripe retries anything else for days."""
    order = (order_pipeline.get_order(ev["order_id"]) if ev.get("order_id") else None) \
        or order_pipeline.find_by_subscription(ev.get("subscription"))
    if not order:
        return jsonify(ignored=ev["kind"], reason="no matching order"), 200
    oid, obj = order["id"], ev["object"]
    who = f"{order['business']} <{order['email']}> ({oid})"
    try:
        if ev["kind"] == "invoice.payment_failed":
            mailer.owner_notice(
                f"Payment failed: {order['business']}",
                f"A renewal payment failed for {who}.\n\nAttempt: {obj.get('attempt_count', '?')}\n"
                f"Amount:  ${(obj.get('amount_due') or 0) / 100:.2f}\n\n"
                "Stripe will retry and email the customer. If every retry fails the subscription "
                "ends and the hosting is suspended automatically. Nothing is deleted.",
                reply_to=order["email"])
            return jsonify(status="noted"), 200

        if ev["kind"] == "invoice.paid":
            if obj.get("billing_reason") == "subscription_create":
                return jsonify(status="first invoice"), 200
            back = order_pipeline.restore_after_payment(oid, Synergy.from_env())
            if back:
                mailer.owner_notice(f"Paid and switched back on: {order['business']}",
                                    f"{who} has paid. Hosting restored for: {', '.join(back)}.",
                                    reply_to=order["email"])
            return jsonify(status="renewed", restored=back), 200

        # customer.subscription.deleted: cancelled, or every retry failed.
        off = order_pipeline.suspend_for_nonpayment(oid, Synergy.from_env(), state="cancelled")
        other = [l["name"] for l in order["lines"] if l["type"] != "hosting"]
        mailer.owner_notice(
            f"ACTION NEEDED: subscription ended, {order['business']}",
            f"The subscription for {who} has ended (cancelled, or payment failed for good).\n\n"
            + (f"Hosting suspended automatically: {', '.join(off)}\n" if off else "No hosting to suspend.\n")
            + (f"Still to deal with by hand: {', '.join(other)} "
               "(turn off domain auto-renew, close mailboxes, cancel certificates).\n" if other else "")
            + "\nNothing has been deleted. Terminate the services yourself once you are sure.",
            reply_to=order["email"])
        return jsonify(status="cancelled", suspended=off), 200
    except Exception as exc:  # never make Stripe retry over our own fault
        log.exception("subscription event %s for %s failed", ev["kind"], oid)
        try:
            mailer.owner_notice(f"ACTION NEEDED: could not process {ev['kind']} for {order['business']}",
                                f"{who}\n\nThe server hit an error: {exc}\nCheck this customer by hand.")
        except Exception:
            pass
        return jsonify(status="error"), 200


def _bearer() -> str:
    return request.headers.get("Authorization", "").removeprefix("Bearer ").strip()


@app.post("/account/register")
def account_register():
    d = body()
    if _rate_limited("reg:" + _client_ip(), limit=6, window=3600):
        return jsonify(error="too many attempts; try again in an hour"), 429
    try:
        accounts.register(d.get("email"), d.get("password"), d.get("name"))
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 400
    except mailer.MailError:
        log.exception("confirmation email could not be sent")
        return jsonify(error="we could not send the confirmation email just now; please try again shortly"), 502
    return jsonify(ok=True), 201


@app.post("/account/verify")
def account_verify():
    try:
        return jsonify(token=accounts.verify(body().get("token"))), 200
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 400


@app.post("/account/login")
def account_login():
    d = body()
    if _rate_limited("login:" + _client_ip(), limit=20, window=600):
        return jsonify(error="too many attempts; try again in ten minutes"), 429
    try:
        token = accounts.sign_in(d.get("email"), d.get("password"), d.get("code"))
    except accounts.CodeNeeded as e:
        return jsonify(error=str(e), need_code=True), 401
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    except mailer.MailError:
        return jsonify(error="confirm your email address first; we could not resend the link just now"), 502
    return jsonify(token=token), 200


@app.post("/account/forgot")
def account_forgot():
    """Always answers the same, so it cannot be used to find out whose
    address has an account."""
    d = body()
    email = str(d.get("email") or "").strip().lower()
    if _rate_limited("forgot:" + _client_ip(), limit=6, window=3600) \
            or _rate_limited("forgot:" + email, limit=3, window=3600):
        return jsonify(error="too many attempts; try again in an hour"), 429
    try:
        accounts.forgot(email)
    except mailer.MailError:
        log.exception("reset email could not be sent")
        return jsonify(error="we could not send the email just now; please try again shortly"), 502
    return jsonify(ok=True), 200


@app.post("/account/reset")
def account_reset():
    d = body()
    try:
        return jsonify(token=accounts.reset(d.get("token"), d.get("password"))), 200
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 400


@app.get("/account")
def account_view():
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    import hosttools
    services = accounts.services(email)
    hosttools.warm(email, services, Synergy.from_env())
    return jsonify(email=email, name=accounts.profile(email)["name"], services=services,
                   orders=accounts.orders(email),
                   portal=os.environ.get("HOSTRAL_PORTAL_URL", "").strip() or None)


def _watch_certificates() -> None:
    """Every quarter of an hour, see whether any waiting certificate has been
    issued, and tell its owner. Safe with several workers: only the one that
    marks a certificate issued sends the email."""
    import certs
    while True:
        time.sleep(900)
        try:
            certs.check(Synergy.from_env())
        except Exception as exc:                      # never let the watcher die
            log.warning("certificate check failed: %s", exc)


def _watch_names() -> None:
    """Every minute, joins up names that are due; every ten, asks after names
    that are being moved here."""
    import names
    turn = 0
    while True:
        time.sleep(60)
        turn += 1
        try:
            names.run_joins(Synergy.from_env())
            if turn % 10 == 0:
                names.follow_moves(Synergy.from_env())
        except Exception as exc:                      # never let the watcher die
            log.warning("names: %s", exc)


def _weekly_backups() -> None:
    """Between two and five in the morning in Sydney, goes through the websites
    whose weekly backup is due. A site already done this week is passed over,
    so a restart never makes a second copy."""
    import hosttools
    while True:
        time.sleep(1200)
        if 2 <= hosttools.datetime.now(hosttools.SYDNEY).hour < 5:
            try:
                log.info("weekly backups: %s", hosttools.weekly_round(Synergy.from_env()))
            except Exception as exc:                  # never let the watcher die
                log.warning("weekly backups failed: %s", exc)


if os.environ.get("HOSTRAL_NO_WATCHERS") != "1":
    threading.Thread(target=_watch_certificates, daemon=True, name="certs").start()
    threading.Thread(target=_weekly_backups, daemon=True, name="weekly").start()
    threading.Thread(target=_watch_names, daemon=True, name="names").start()
    threading.Thread(target=lambda: __import__("hosttools").write_mail_map(), daemon=True, name="mail-map").start()


@app.get("/account/cert/<cert_id>")
def account_cert(cert_id: str):
    """The issued certificate with its key, for the customer who bought it."""
    import certs
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    try:
        certs.check(Synergy.from_env(), email)
        return jsonify(certs.bundle(email, cert_id, Synergy.from_env())), 200
    except certs.CertError as e:
        return jsonify(error=str(e)), 400


# Requests that keep this server or someone else's busy for a while, and how
# often one customer may make them in an hour.
HEAVY = {"scan": 12, "records": 20, "speed": 40, "testcopy": 10, "leave": 10, "ourdns": 10, "nameservers": 20}


@app.route("/account/service/<order_id>/<line_no>/<what>", methods=["GET", "POST", "DELETE"])
def account_service(order_id: str, line_no: str, what: str):
    """Self-service on one of the customer's own services."""
    import manage
    import hostpanel
    import hosttools
    import names
    import sites
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    if request.method != "GET" and _rate_limited("svc:" + email, limit=300, window=3600):
        return jsonify(error="That is a lot of changes; try again in an hour."), 429
    if what in HEAVY and _rate_limited(f"heavy:{what}:{email}", limit=HEAVY[what], window=3600):
        return jsonify(error="That has been asked for many times this hour. Try again a little later."), 429
    syn = Synergy.from_env()
    try:
        call = hosttools.CALLS.get((what, request.method)) or names.CALLS.get((what, request.method))
        if call:
            asked = request.args.to_dict() if request.method == "GET" else body()
            return jsonify(call(email, order_id, line_no, asked if isinstance(asked, dict) else {}, syn)), 200
        if what == "panel" and request.method == "POST":
            tool = (request.get_json(silent=True) or {}).get("tool")
            return jsonify(url=hostpanel.tool_link(email, order_id, line_no, tool, syn)), 200
        if what == "host" and request.method == "GET":
            return jsonify(hostpanel.view(email, order_id, line_no, syn)), 200
        if what == "ssl" and request.method == "POST":
            return jsonify(hostpanel.ssl_start(email, order_id, line_no, syn)), 200
        if what == "files" and request.method == "GET":
            if request.args.get("download"):
                name, data = hostpanel.file_download(email, order_id, line_no, request.args.get("download"), syn)
                return Response(data, mimetype="application/octet-stream",
                                headers={"Content-Disposition": "attachment; filename=\"" + name.replace('"', "") + "\""})
            if request.args.get("open"):
                return jsonify(hostpanel.file_read(email, order_id, line_no, request.args.get("open"), syn)), 200
            return jsonify(hostpanel.files_list(email, order_id, line_no, request.args.get("folder"), syn)), 200
        if what == "files" and request.method == "POST":
            if request.args.get("upload"):
                return jsonify(hostpanel.file_upload(email, order_id, line_no, request.args.get("folder"),
                                                     request.args.get("upload"), request.get_data(), syn)), 200
            fb = request.get_json(silent=True) or {}
            if fb.get("newfolder"):
                hostpanel.folder_new(email, order_id, line_no, fb, syn)
                return jsonify(ok=True), 200
            return jsonify(hostpanel.file_write(email, order_id, line_no, fb, syn)), 200
        if what == "files" and request.method == "DELETE":
            hostpanel.file_bin(email, order_id, line_no, (request.get_json(silent=True) or {}).get("path"), syn)
            return jsonify(ok=True), 200
        if what == "cron":
            cb = request.get_json(silent=True) or {}
            if request.method == "POST":
                hostpanel.cron_add(email, order_id, line_no, cb, syn)
            elif request.method == "DELETE":
                hostpanel.cron_remove(email, order_id, line_no, cb.get("id"), syn)
            return jsonify(hostpanel.cron_list(email, order_id, line_no, syn)), 200
        if what == "testcopy" and request.method == "POST":
            return jsonify(hostpanel.test_copy(email, order_id, line_no, syn)), 200
        if what == "draft" and request.method == "POST":
            if _rate_limited("draft:" + email, limit=12, window=3600):
                return jsonify(error="That is a lot of drafts; try again in an hour."), 429
            return jsonify(sites.draft(email, order_id, line_no, request.get_json(silent=True) or {})), 200
        if what == "stats" and request.method == "GET":
            return jsonify(hostpanel.stats(email, order_id, line_no, syn)), 200
        if what == "speed" and request.method == "POST":
            return jsonify(hostpanel.speed(email, order_id, line_no, syn)), 200
        if what == "mailbox":
            box = request.get_json(silent=True) or {}
            if request.method == "POST" and box.get("change"):
                hostpanel.mailbox_password(email, order_id, line_no, box, syn)
                return jsonify(ok=True), 200
            if request.method == "POST":
                return jsonify(hostpanel.mailbox_add(email, order_id, line_no, box, syn)), 200
            if request.method == "DELETE":
                hostpanel.mailbox_remove(email, order_id, line_no, box, syn)
                return jsonify(ok=True), 200
        if what == "password" and request.method == "POST":
            return jsonify(manage.new_password(email, order_id, line_no, syn)), 200
        if what == "domain" and request.method == "GET":
            return jsonify(manage.domain_view(email, order_id, line_no, syn)), 200
        if what == "dns" and request.method == "POST":
            manage.dns_save(email, order_id, line_no, body(), syn)
            return jsonify(manage.domain_view(email, order_id, line_no, syn)), 200
        if what == "dns" and request.method == "DELETE":
            manage.dns_delete(email, order_id, line_no, body().get("id"), syn)
            return jsonify(manage.domain_view(email, order_id, line_no, syn)), 200
        if what == "plan" and request.method == "GET":
            return jsonify(manage.plans_for(email, order_id, line_no)), 200
        if what == "plan" and request.method == "POST":
            return jsonify(manage.change_plan(email, order_id, line_no, body().get("plan_id"), syn, Stripe.from_env())), 200
        if what == "site" and request.method == "GET":
            return jsonify(sites.load(email, order_id, line_no)), 200
        if what == "site" and request.method == "POST":
            return jsonify(sites.save(email, order_id, line_no, body())), 200
        if what == "publish" and request.method == "POST":
            return jsonify(sites.publish(email, order_id, line_no, syn)), 200
        if what == "privacy" and request.method == "POST":
            manage.privacy(email, order_id, line_no, bool(body().get("on")), syn)
            return jsonify(manage.domain_view(email, order_id, line_no, syn)), 200
    except manage.ManageError as e:
        return jsonify(error=str(e)), 400
    return jsonify(error="not found"), 404


@app.get("/account/download/<code>")
def account_download(code: str):
    """A file from the customer's hosting, saved straight by the browser. The
    address was made a moment ago for this customer and works once."""
    import hosttools
    import manage
    try:
        name, size, pieces = hosttools.redeem(code, Synergy.from_env())
    except manage.ManageError as e:
        return Response(str(e), status=410, mimetype="text/plain")
    heads = {"Content-Disposition": "attachment; filename=\"" + re.sub(r"[^A-Za-z0-9 ._()-]", "_", name) + "\"",
             "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if size:
        heads["Content-Length"] = str(size)
    return Response(pieces, mimetype="application/octet-stream", headers=heads)


@app.get("/account/invoices")
def account_invoices():
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    return jsonify(invoices=accounts.invoices(email, Stripe.from_env())), 200


@app.route("/account/twostep", methods=["GET", "POST", "DELETE"])
def account_twostep():
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    if request.method != "GET" and _rate_limited("2fa:" + email, limit=12, window=900):
        return jsonify(error="too many attempts; try again in 15 minutes"), 429
    try:
        if request.method == "GET":
            return jsonify(on=accounts.totp_state(email)), 200
        if request.method == "DELETE":
            accounts.totp_off(email, body().get("password"))
            return jsonify(on=False), 200
        if body().get("code"):
            accounts.totp_confirm(email, body().get("code"))
            return jsonify(on=True), 200
        return jsonify(on=False, **accounts.totp_begin(email)), 200
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 400


@app.post("/account/profile")
def account_profile():
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    try:
        return jsonify(ok=True, name=accounts.rename(email, body().get("name"))), 200
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 400


@app.post("/account/password")
def account_password():
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    if _rate_limited("pw:" + email, limit=8, window=900):
        return jsonify(error="too many attempts; try again in 15 minutes"), 429
    try:
        accounts.change_password(email, _bearer(), body().get("current"), body().get("new"))
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True), 200


@app.post("/webmail/password/<key>")
def webmail_password(key: str):
    """Called by Hostral Mail's own password page, never by a browser. The key
    in the path is shared only with the webmail; the current password, checked
    against the mail platform, is what proves the mailbox is theirs."""
    import mailpw
    want = os.environ.get("HOSTRAL_WEBMAIL_KEY", "")
    if len(want) < 24 or not hmac.compare_digest(key.encode(), want.encode()):
        return Response("not found", 404, mimetype="text/plain")
    user = (request.form.get("user") or "").strip().lower()
    if _rate_limited("mailpw:" + user, limit=6, window=900) or _rate_limited("mailpw-all", limit=120, window=900):
        return Response("too many attempts; try again in 15 minutes", 429, mimetype="text/plain")
    try:
        import hosttools
        mailpw.change(user, request.form.get("curpass"), request.form.get("newpass"), Synergy.from_env, home=hosttools.mail_home)
    except mailpw.MailPwError as e:
        return Response(str(e), 400, mimetype="text/plain")
    except SynergyError:
        return Response("The password could not be changed just now.", 502, mimetype="text/plain")
    return Response("ok", 200, mimetype="text/plain")


@app.post("/account/request")
def account_request():
    try:
        email = accounts.who(_bearer())
        if _rate_limited("req:" + email, limit=6, window=3600):
            return jsonify(error="that is a lot of requests; we have them and will reply"), 429
        d = body()
        accounts.request_change(email, d.get("order_id"), d.get("message"))
        if d.get("kind") == "move":
            # Site moves also go on the support desk, where the people on
            # shift see them straight away. The reply goes by email.
            try:
                import chat
                chat.start("Site move request", email,
                           str(d.get("message") or "")[:1500] + "\n\nReply to this customer by EMAIL, not in this chat.")
            except Exception:
                log.exception("site move request could not be put on the desk")
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401 if "sign" in str(e).lower() else 400
    except mailer.MailError:
        return jsonify(error="we could not send that just now; please try again shortly"), 502
    return jsonify(ok=True), 201


@app.route("/account/team/<order_id>", methods=["GET", "POST", "DELETE"])
def account_team(order_id: str):
    """The buyer of a Drive team sees its people, adds one, or removes one."""
    try:
        email = accounts.who(_bearer())
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 401
    try:
        if request.method == "POST":
            if _rate_limited("team:" + email, limit=40, window=3600):
                return jsonify(error="that is a lot of changes; try again in an hour"), 429
            added = accounts.team_add(email, order_id, body().get("email"))
            return jsonify(ok=True, **added, team=accounts.team(email, order_id)), 201
        if request.method == "DELETE":
            accounts.team_remove(email, order_id, body().get("login"))
        return jsonify(accounts.team(email, order_id)), 200
    except accounts.AccountError as e:
        return jsonify(error=str(e)), 400


@app.post("/account/logout")
def account_logout():
    accounts.sign_out(_bearer())
    return jsonify(ok=True), 200


# ---------------------------------------------------------------- live chat

def _chat_token() -> str:
    return request.headers.get("X-Chat-Token", "")


@app.post("/chat/start")
def chat_start():
    import chat
    if _rate_limited("chatstart:" + _client_ip(), limit=6, window=3600):
        return jsonify(error="Too many new chats from here. Try again later."), 429
    b = body()
    try:
        made = chat.start(b.get("name"), b.get("email"), b.get("text"))
    except chat.ChatError as e:
        return jsonify(error=str(e)), 400
    try:
        mailer.owner_notice(f"New chat from {str(b.get('name'))[:60]}",
                            "\n".join(["A visitor has started a chat on hostral.com.au and is waiting.", "",
                                       f"Name:  {str(b.get('name'))[:60]}", f"Email: {str(b.get('email') or '-')[:120]}", "",
                                       str(b.get("text"))[:600], "", "Answer at https://hostral.com.au/#/desk"]))
    except Exception as exc:
        log.warning("chat notice not sent: %s", exc)
    return jsonify(made), 201


@app.post("/chat/send")
def chat_send():
    import chat
    if _rate_limited("chatsend:" + _client_ip(), limit=40, window=300):
        return jsonify(error="Slow down a little."), 429
    try:
        return jsonify(chat.say(_chat_token(), body().get("text"))), 201
    except chat.ChatError as e:
        return jsonify(error=str(e)), 400


@app.get("/chat/poll")
def chat_poll():
    import chat
    try:
        return jsonify(messages=chat.poll(_chat_token(), request.args.get("after"))), 200
    except chat.ChatError as e:
        return jsonify(error=str(e)), 404


@app.route("/desk/<path:what>", methods=["GET", "POST"])
def desk(what: str):
    """The support desk. Staff sign in with the desk password."""
    import chat
    if _rate_limited("desk:" + _client_ip(), limit=600, window=300):
        return jsonify(error="slow down"), 429
    if not chat.desk_ok(request.headers.get("X-Desk-Key")):
        if _rate_limited("deskbad:" + _client_ip(), limit=10, window=900):
            return jsonify(error="Too many wrong attempts. Try again in 15 minutes."), 429
        return jsonify(error="That desk password is not right."), 401
    try:
        if what == "threads":
            return jsonify(threads=chat.desk_threads()), 200
        if what == "twostep" and request.method == "POST":
            try:
                accounts.totp_staff_off(body().get("email"), body().get("agent"))
            except accounts.AccountError as e:
                return jsonify(error=str(e)), 400
            return jsonify(ok=True), 200
        parts = what.split("/")
        if len(parts) == 2 and parts[0] == "thread":
            if request.method == "POST":
                b = body()
                if b.get("close"):
                    chat.desk_close(parts[1])
                    return jsonify(ok=True), 200
                return jsonify(chat.desk_reply(parts[1], b.get("agent"), b.get("text"))), 201
            return jsonify(chat.desk_read(parts[1], request.args.get("after"))), 200
    except (chat.ChatError, ValueError) as e:
        return jsonify(error=str(e)), 400
    return jsonify(error="not found"), 404


@app.get("/config")
def public_config():
    """What the public page needs to know that is not secret."""
    from binarylane import BinaryLane
    return jsonify(portal=os.environ.get("HOSTRAL_PORTAL_URL", "").strip() or None,
                   servers=BinaryLane.configured())


def _confirm_to_customer(o: dict) -> None:
    """A receipt in our own words: what they bought and what happens next."""
    done = {r.get("name"): r for r in o.get("results", [])}
    rows = []
    for line in o.get("lines", []):
        ready = done.get(line.get("name"), {}).get("state") == "done"
        cycle = {"month": "a month", "year": "a year"}.get(line.get("renews"), "once")
        rows.append(f"  - {line.get('name')}: ${float(line.get('price') or 0):.2f} {cycle}. "
                    + (f"({line['address']}) " if line.get("address") else "")
                    + ("Ready now." if ready else "Our team is setting this up and will email you within one business day."))
    site = SITE_URL
    mailer.send(o["email"], f"Your Hostral order {o['id']}",
                "\n".join([f"Hello {o.get('business') or ''},", "", "Thank you. We have your payment and your order:", ""]
                           + rows
                           + ["", f"Total today: ${float(o.get('total') or 0):.2f} (GST included)", "",
                              "Everything is in your dashboard: your website, domains, email and invoices.", f"  {site}/#/account",
                              "Sign in with this email address, or create an account with it if you have not yet.",
                              "", "Questions? Reply to this email. A person reads it.", "", "Hostral"]))


def _tell_owner(order_id: str, payment_ref: str | None, crashed: str | None = None) -> None:
    """Every paid order reaches a person, with what was built and what was
    not. Without this a paid order for something made by hand sits unseen."""
    try:
        o = order_pipeline.get_order(order_id) or {}
        try:
            if o.get("email"):
                _confirm_to_customer(o)
        except Exception:
            log.exception("could not send the order confirmation for %s", order_id)
        done = {r.get("name"): r for r in o.get("results", [])}
        rows = []
        for line in o.get("lines", []):
            r = done.get(line.get("name"), {})
            state = r.get("state", "not started")
            renews = {"month": "renews monthly", "year": "renews yearly"}.get(
                line.get("renews"), "RENEW BY HAND: invoice next year" if line.get("renewal_by_hand") else "one-off")
            rows.append(f"  - {line.get('name')}  ${line.get('price')}  [{state}]  ({renews})"
                        + (f"\n      {r.get('error')}" if r.get("error") else ""))
        needs_hands = o.get("state") != "active" or crashed
        mailer.owner_notice(
            ("ACTION NEEDED: " if needs_hands else "New order: ") + f"{o.get('business', '')} ({order_id})",
            f"Order {order_id} has been paid.\n\n"
            f"Customer: {o.get('business')}\nEmail:    {o.get('email')}\n"
            f"Total:    ${float(o.get('total') or 0):.2f}\nStripe:   {payment_ref or '-'}\n"
            f"State:    {o.get('state')}\n\nLines:\n" + "\n".join(rows)
            + (f"\n\nFulfilment stopped with: {crashed}" if crashed else "")
            + ("\n\nSomething on this order was not built automatically. Finish it by hand "
               "and email the customer." if needs_hands else "\n\nEverything was built automatically."),
            reply_to=o.get("email"))
    except Exception:
        log.exception("could not notify the owner about %s", order_id)


@app.post("/contact")
def contact():
    """The site's contact form. It lands in the owner's inbox."""
    if _rate_limited("contact:" + _client_ip(), limit=5, window=600):
        return jsonify(error="too many messages; please try again later"), 429
    d = body()
    name = str(d.get("name") or "").strip()[:120]
    email = str(d.get("email") or "").strip()[:200]
    phone = str(d.get("phone") or "").strip()[:60]
    if not name or ("@" not in email and len(phone) < 6):
        return jsonify(error="add your name and an email address or phone number"), 400
    if any(c in email for c in "\r\n"):
        return jsonify(error="that email address is not valid"), 400
    try:
        mailer.owner_notice(
            f"Website enquiry from {name}",
            f"Name:     {name}\nBusiness: {str(d.get('business') or '').strip()[:200]}\n"
            f"Email:    {email}\nPhone:    {phone}\n\n{str(d.get('message') or '').strip()[:4000]}",
            reply_to=email if "@" in email else None)
    except mailer.MailError:
        log.exception("contact form could not be delivered")
        return jsonify(error="we could not send that just now; please email us instead"), 502
    return jsonify(ok=True), 201


@app.get("/orders/<order_id>")
def order_status(order_id):
    """What the customer's browser polls after paying. Deliberately thin:
    no contact details, no keys, no supplier identifiers."""
    order = order_pipeline.get_order(order_id)
    if not order:
        return jsonify(error="unknown order"), 404
    return jsonify(
        order_id=order["id"],
        state=order["state"],
        total=order["total"],
        lines=[{"name": line["name"], "type": line["type"]} for line in order["lines"]],
        progress=[{"name": r["name"], "state": r["state"]} for r in order["results"]],
    )


@app.post("/orders/<order_id>/fulfil")
@signed
def refulfil(order_id):
    """Finish an order that part-failed, after fixing whatever caused it.
    Lines already built are skipped."""
    try:
        done = order_pipeline.fulfil(order_id, Synergy.from_env(), b2_provision=_b2_for_orders)
    except (SynergyError, OrderError, B2Error) as e:
        return jsonify(error=str(e)), 502
    return jsonify(status=done["state"], progress=done["results"])


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080)
