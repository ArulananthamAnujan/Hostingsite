"""
Stripe Checkout for Hostral Hosting.

Two halves. create_checkout() turns an order into a Stripe-hosted payment
page and hands back the URL. verify_webhook() proves that the "it was paid"
callback really came from Stripe, which is the only thing standing between
your provisioning and anyone who can guess the URL.

Talking to Stripe over plain HTTPS rather than their SDK keeps the
dependency list to requests, and the two calls used here are stable.

The secret key never leaves this process. The publishable key is the only
one a browser should ever see, and this service does not need it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any

import requests

log = logging.getLogger("payments")

API = "https://api.stripe.com/v1"
TIMEOUT = 30
TOLERANCE = 300  # seconds a webhook signature stays valid, as Stripe recommends


_PRODUCTS: dict[str, str | None] = {}     # Stripe products already made, for this process


class PaymentError(RuntimeError):
    pass


@dataclass
class LineItem:
    description: str
    amount_cents: int      # in cents, GST inclusive
    quantity: int = 1
    interval: str | None = None   # "month" or "year" for lines that renew; None is charged once


@dataclass
class Stripe:
    secret_key: str
    webhook_secret: str = ""
    currency: str = "aud"
    dry_run: bool = False

    @classmethod
    def from_env(cls) -> "Stripe":
        key = os.environ.get("STRIPE_SECRET_KEY", "")
        hook = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
        dry = os.environ.get("STRIPE_DRY_RUN", "").lower() in ("1", "true", "yes")
        if not dry and not key:
            raise PaymentError("set STRIPE_SECRET_KEY, or STRIPE_DRY_RUN=1 to run without it")
        if key.startswith("pk_"):
            raise PaymentError("that is a publishable key; STRIPE_SECRET_KEY must start with sk_")
        return cls(secret_key=key, webhook_secret=hook, dry_run=dry)

    @property
    def live(self) -> bool:
        return self.secret_key.startswith("sk_live_")

    # -- checkout ----------------------------------------------------------

    # -- what the customer's bank statement says ----------------------------
    #
    # The Stripe account is shared with another business, so its own
    # statement name is not ours to change. Stripe instead takes the name for
    # a subscription charge from the product being paid for. Each thing we
    # sell is therefore kept as a Stripe product carrying "HOSTRAL", made the
    # first time it is sold. The key needs "Products: write" for this; with a
    # key that lacks it, checkout carries on exactly as before and the
    # statement shows the account's own name.

    def _product(self, description: str) -> str | None:
        name = os.environ.get("HOSTRAL_STATEMENT_NAME", "HOSTRAL").strip().upper()[:22]
        if len(name) < 5:
            return None
        slug = re.sub(r"[^a-z0-9]+", "-", description.lower()).strip("-")[:60]
        pid = f"hostral-{slug}-{hashlib.sha1((description + name).encode()).hexdigest()[:8]}"
        if pid in _PRODUCTS:
            return _PRODUCTS[pid]
        if _PRODUCTS.get("__refused__"):
            return None
        try:
            reply = requests.post(f"{API}/products", auth=(self.secret_key, ""), timeout=TIMEOUT,
                                  data={"id": pid, "name": description, "statement_descriptor": name})
        except requests.RequestException:
            return None
        if reply.status_code < 300 or "already exists" in reply.text:
            _PRODUCTS[pid] = pid
            return pid
        if reply.status_code in (401, 403):
            # The key may not make products. Stop asking until the service restarts.
            log.warning("stripe key cannot create products; statements will show the account name")
            _PRODUCTS["__refused__"] = "yes"
        else:
            log.warning("stripe refused product %s: %s", pid, reply.text[:200])
        return None

    def change_price(self, subscription_id: str, old_cents: int, new_name: str, new_cents: int) -> dict[str, Any]:
        """Move one line of a subscription to a new monthly price. Stripe
        charges or credits the difference for the rest of the month on the
        next invoice. Returns what is needed to put it back."""
        if self.dry_run:
            return {"item": "si_dry", "old_cents": old_cents}
        if not str(subscription_id).startswith("sub_"):
            raise PaymentError("this service is not on a subscription, so its plan cannot be changed online")
        try:
            sub = requests.get(f"{API}/subscriptions/{subscription_id}", auth=(self.secret_key, ""), timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise PaymentError(f"could not reach stripe: {exc}") from exc
        if sub.status_code >= 400:
            raise PaymentError(f"stripe would not show the subscription: {sub.text[:200]}")
        data = sub.json()
        if data.get("status") not in ("active", "trialing"):
            raise PaymentError("the subscription is not active")
        items = [i for i in (data.get("items") or {}).get("data", [])
                 if (i.get("price") or {}).get("unit_amount") == old_cents
                 and ((i.get("price") or {}).get("recurring") or {}).get("interval") == "month"]
        if len(items) != 1:
            raise PaymentError("could not tell which line of the subscription to change")
        form: dict[str, Any] = {"price_data[currency]": self.currency, "price_data[unit_amount]": new_cents,
                                "price_data[recurring][interval]": "month", "proration_behavior": "create_prorations"}
        product = self._product(new_name)
        if not product:
            raise PaymentError("stripe would not make the product for the new plan")
        form["price_data[product]"] = product
        try:
            reply = requests.post(f"{API}/subscription_items/{items[0]['id']}", data=form,
                                  auth=(self.secret_key, ""), timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise PaymentError(f"could not reach stripe: {exc}") from exc
        if reply.status_code >= 400:
            raise PaymentError(f"stripe refused the price change: {reply.text[:200]}")
        return {"item": items[0]["id"], "old_cents": old_cents}

    def invoices(self, subscription_id: str) -> list[dict[str, Any]]:
        """The invoices raised on one subscription, newest first, each with
        the link to its page and PDF on Stripe."""
        if self.dry_run or not str(subscription_id).startswith("sub_"):
            return []
        try:
            reply = requests.get(f"{API}/invoices", params={"subscription": subscription_id, "limit": 24},
                                 auth=(self.secret_key, ""), timeout=TIMEOUT)
        except requests.RequestException:
            return []
        if reply.status_code >= 400:
            log.warning("stripe would not list invoices for %s: %s", subscription_id, reply.text[:160])
            return []
        out = []
        for inv in reply.json().get("data", []):
            out.append({"number": inv.get("number") or inv.get("id"), "date": inv.get("created"),
                        "amount": (inv.get("amount_paid") or inv.get("amount_due") or 0) / 100.0,
                        "status": inv.get("status"), "url": inv.get("hosted_invoice_url"), "pdf": inv.get("invoice_pdf")})
        return out

    def create_checkout(self, order_id: str, email: str, items: list[LineItem],
                        success_url: str, cancel_url: str,
                        recurring: bool = False) -> dict[str, Any]:
        """A Stripe-hosted page. The card is never typed into your site, so
        your PCI obligation stays at the lowest tier.

        order_id travels in client_reference_id and comes back on the
        webhook, which is how a payment is matched to an order without
        trusting anything the browser says.
        """
        if not items:
            raise PaymentError("an order with no line items cannot be charged")
        total = sum(i.amount_cents * i.quantity for i in items)
        if total <= 0:
            raise PaymentError("order total must be above zero")

        # One recurring line makes the whole session a subscription. Stripe
        # then charges one-off lines (a domain, a certificate) on the first
        # invoice only and the monthly lines every month after.
        recurring = recurring or any(i.interval for i in items)
        form: dict[str, Any] = {
            "mode": "subscription" if recurring else "payment",
            "client_reference_id": order_id,
            "customer_email": email,
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata[order_id]": order_id,
        }
        if recurring:
            # Every later event about this subscription (a failed renewal, a
            # cancellation) carries the order number back with it.
            form["subscription_data[metadata][order_id]"] = order_id
        for n, item in enumerate(items):
            form[f"line_items[{n}][quantity]"] = item.quantity
            form[f"line_items[{n}][price_data][currency]"] = self.currency
            form[f"line_items[{n}][price_data][unit_amount]"] = item.amount_cents
            product = None if self.dry_run else self._product(item.description)
            if product:
                form[f"line_items[{n}][price_data][product]"] = product
            else:
                form[f"line_items[{n}][price_data][product_data][name]"] = item.description
            if item.interval:
                form[f"line_items[{n}][price_data][recurring][interval]"] = item.interval

        if self.dry_run:
            log.info("dry run: checkout for %s, %d cents", order_id, total)
            return {"id": f"cs_dry_{order_id}", "url": success_url + ("&" if "?" in success_url else "?") + "dry_run=1",
                    "amount_total": total}

        # Idempotency: a retried call returns the first session rather than
        # opening a second one and charging the customer twice.
        # The payment page carries the trading name, not the legal name on the
        # Stripe account. Older API versions do not know the field, so a
        # refusal that names it is retried without it rather than lost.
        brand = os.environ.get("HOSTRAL_BRAND_NAME", "Hostral").strip()
        attempts = [dict(form, **{"branding_settings[display_name]": brand}), form] if brand else [form]
        reply = None
        for n, attempt in enumerate(attempts):
            reply = requests.post(
                f"{API}/checkout/sessions",
                data=attempt,
                auth=(self.secret_key, ""),
                headers={"Idempotency-Key": f"checkout-{order_id}-{n}"},
                timeout=TIMEOUT,
            )
            if reply.status_code < 400 or "branding_settings" not in reply.text:
                break
            log.warning("Stripe refused branding_settings; retrying without it")
        if reply.status_code >= 400:
            raise PaymentError(_stripe_message(reply))
        body = reply.json()
        return {"id": body["id"], "url": body["url"],
                "amount_total": body.get("amount_total", total)}

    def session(self, session_id: str) -> dict[str, Any]:
        """Ask Stripe directly whether a session was paid. Used when a
        webhook is late or was missed."""
        if self.dry_run:
            return {"id": session_id, "payment_status": "paid"}
        reply = requests.get(f"{API}/checkout/sessions/{session_id}",
                             auth=(self.secret_key, ""), timeout=TIMEOUT)
        if reply.status_code >= 400:
            raise PaymentError(_stripe_message(reply))
        return reply.json()

    def refund(self, payment_intent: str, reason: str = "requested_by_customer") -> dict[str, Any]:
        """Used when the money was taken but provisioning failed outright."""
        if self.dry_run:
            return {"id": "re_dry", "status": "succeeded"}
        reply = requests.post(
            f"{API}/refunds",
            data={"payment_intent": payment_intent, "reason": reason},
            auth=(self.secret_key, ""),
            headers={"Idempotency-Key": f"refund-{payment_intent}"},
            timeout=TIMEOUT,
        )
        if reply.status_code >= 400:
            raise PaymentError(_stripe_message(reply))
        return reply.json()

    # -- webhook -----------------------------------------------------------

    def verify_webhook(self, payload: bytes, signature_header: str,
                       now: float | None = None) -> dict[str, Any]:
        """Return the event, or raise. Anything that fails here is treated as
        if it never arrived: no provisioning, no state change.

        Stripe signs `timestamp.payload` with the endpoint secret. The
        timestamp check stops a captured webhook being replayed later.
        """
        if not self.webhook_secret:
            raise PaymentError("STRIPE_WEBHOOK_SECRET is not set, so webhooks cannot be trusted")
        if not signature_header:
            raise PaymentError("no Stripe-Signature header")

        parts = dict(
            piece.split("=", 1) for piece in signature_header.split(",")
            if "=" in piece
        )
        timestamp = parts.get("t")
        if not timestamp:
            raise PaymentError("signature header had no timestamp")

        sent = [v for k, v in (p.split("=", 1) for p in signature_header.split(",") if "=" in p)
                if k == "v1"]
        if not sent:
            raise PaymentError("signature header had no v1 signature")

        try:
            age = (now if now is not None else time.time()) - int(timestamp)
        except ValueError:
            raise PaymentError("signature timestamp was not a number") from None
        if abs(age) > TOLERANCE:
            raise PaymentError(f"webhook is {int(age)}s old, outside the {TOLERANCE}s window")

        expected = hmac.new(
            self.webhook_secret.encode(),
            f"{timestamp}.".encode() + payload,
            hashlib.sha256,
        ).hexdigest()
        if not any(hmac.compare_digest(expected, s) for s in sent):
            raise PaymentError("signature did not match")

        try:
            return json.loads(payload)
        except json.JSONDecodeError as exc:
            raise PaymentError(f"webhook body was not JSON: {exc}") from exc


def _stripe_message(reply: requests.Response) -> str:
    try:
        return str(reply.json().get("error", {}).get("message") or reply.text[:300])
    except ValueError:
        return reply.text[:300]


def paid_order_id(event: dict[str, Any]) -> str | None:
    """The order id out of a checkout.session.completed event, but only when
    the session was actually paid. Stripe sends the event for unpaid
    sessions too, and provisioning one of those gives the service away."""
    if event.get("type") != "checkout.session.completed":
        return None
    session = event.get("data", {}).get("object", {})
    if session.get("payment_status") != "paid":
        return None
    return session.get("client_reference_id") or session.get("metadata", {}).get("order_id")


SUBSCRIPTION_EVENTS = {"invoice.payment_failed", "invoice.paid", "customer.subscription.deleted"}


def subscription_event(event: dict[str, Any]) -> dict[str, Any] | None:
    """Pull the order number and subscription id out of a renewal, a failed
    renewal or a cancellation. Stripe has moved these fields between API
    versions, so each known place is tried."""
    kind = event.get("type")
    if kind not in SUBSCRIPTION_EVENTS:
        return None
    obj = event.get("data", {}).get("object", {}) or {}
    if kind == "customer.subscription.deleted":
        return {"kind": kind, "subscription": obj.get("id"),
                "order_id": (obj.get("metadata") or {}).get("order_id"), "object": obj}
    parent = (obj.get("parent") or {}).get("subscription_details") or {}
    legacy = obj.get("subscription_details") or {}
    sub = obj.get("subscription") or parent.get("subscription")
    order_id = (legacy.get("metadata") or {}).get("order_id") or (parent.get("metadata") or {}).get("order_id")
    if not order_id:
        for line in ((obj.get("lines") or {}).get("data") or []):
            order_id = (line.get("metadata") or {}).get("order_id")
            if order_id:
                break
    return {"kind": kind, "subscription": sub, "order_id": order_id, "object": obj}
