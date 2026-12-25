"""
Offline checks for the order pipeline.

Nothing here touches Synergy, Stripe or Backblaze. A fake SOAP server and a
fake Stripe stand in, so the rules that matter can be proved without an
account, an API key or a cent of real money:

  * an order is priced from the catalogue, never from the browser
  * nothing is provisioned before Stripe confirms payment
  * a forged or replayed webhook provisions nothing
  * a replayed real webhook does not build the order twice
  * a failed line does not take the successful ones down with it
  * .au eligibility is checked before the card is charged

Run:  python3 test_orders.py
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import time

os.environ["PROVISION_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["SYNERGY_DRY_RUN"] = "1"
os.environ["STRIPE_DRY_RUN"] = "1"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test_secret"
os.environ["DRIVE_DRY_RUN"] = "1"
os.environ["HOSTRAL_MAIL_DRY_RUN"] = "1"
os.environ["HOSTRAL_MAIL_FROM"] = "hello@hostral.com.au"
os.environ["DRIVE_URL"] = "https://drive.hostral.com.au"

import catalogue
import orders as pipeline
from orders import OrderError
from payments import PaymentError, Stripe, paid_order_id
from drive import Drive, DriveError, new_password, user_id_for
from synergy import AuEligibility, Contact, Synergy, SynergyError, valid_abn, valid_acn

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(f"{'PASS' if condition else 'FAIL'}  {name}" + (f"   {detail}" if detail and not condition else ""))


def raises(name, exc_type, fn, fragment=""):
    try:
        fn()
    except exc_type as e:
        check(name, fragment.lower() in str(e).lower(), f"got: {e}")
        return
    except Exception as e:  # noqa: BLE001
        check(name, False, f"wrong error type: {type(e).__name__}: {e}")
        return
    check(name, False, "no error raised")


CONTACT = {
    "first_name": "Anujan", "last_name": "Arulanantham",
    "email": "hello@hostral.com.au", "phone": "+61.390001234",
    "address": "1 Example St", "suburb": "Noble Park", "state": "VIC",
    "postcode": "3174", "country": "AU",
    "organisation": "Hostral Pty Ltd",
    "registrant_name": "Hostral Pty Ltd",
    "eligibility_type": "Company",
    "abn": "51824753556",            # the ATO's own published test ABN
    "registrant_id_type": "ABN",
}

stripe = Stripe.from_env()
synergy = Synergy.from_env()


# ---------------------------------------------------------------- pricing

print("\n-- pricing --")

priced, total, cost = pipeline.price_order([
    {"type": "hosting", "plan_id": "business", "domain": "nwdental.com.au", "price": 1},
])
check("plan priced from the catalogue, not the browser", total == catalogue.cents(89.00),
      f"got {total}")
check("plan cost matches Synergy's own builder", priced[0]["cost"] == 36.00, f"got {priced[0]['cost']}")

priced, total, _ = pipeline.price_order([{"type": "domain", "domain": "nwdental.com.au", "years": 2}])
check("two-year .au domain priced at 2x", total == catalogue.cents(49.90), f"got {total}")

priced, total, cost = pipeline.price_order([{"type": "storage", "gb": 500}])
check("500 GB of storage priced off the ladder", total == catalogue.cents(20.00), f"got {total}")
check("storage cost is the Backblaze figure", cost == catalogue.cents(5.50), f"got {cost}")

priced, total, _ = pipeline.price_order([{"type": "item", "item_id": "vps-self", "quantity": 3}])
check("three servers priced at 3x", total == catalogue.cents(357.00), f"got {total}")
priced, total, _ = pipeline.price_order([{"type": "item", "item_id": "mail-m", "address": "Info@NWDental.com.au"}])
check("a mailbox is one per line, at its price", total == catalogue.cents(9.00) and priced[0]["address"] == "info@nwdental.com.au", str(priced))
raises("a mailbox needs its address", OrderError,
       lambda: pipeline.price_order([{"type": "item", "item_id": "mail-s"}]), "email address you want")

raises("unknown plan refused", OrderError,
       lambda: pipeline.price_order([{"type": "hosting", "plan_id": "free", "domain": "x.com.au"}]),
       "unknown plan")
raises("unsold extension refused", OrderError,
       lambda: pipeline.price_order([{"type": "domain", "domain": "example.xyz"}]), "not an extension")
raises("empty order refused", OrderError, lambda: pipeline.price_order([]), "at least one")
raises("junk domain refused", OrderError,
       lambda: pipeline.price_order([{"type": "domain", "domain": "not a domain"}]), "not a domain")
raises("silly storage size refused", OrderError,
       lambda: pipeline.price_order([{"type": "storage", "gb": 2}]), "10 GB")

check(".com.au beats .com on suffix match", catalogue.tld_of("a.com.au").tld == ".com.au",
      catalogue.tld_of("a.com.au").tld)
check("https:// and www. stripped from a domain",
      pipeline._clean_domain("https://www.NWDental.com.au/book") == "nwdental.com.au")


# ---------------------------------------------------------------- eligibility

print("\n-- .au eligibility --")

check("valid ABN accepted", valid_abn("51 824 753 556"))
check("mistyped ABN rejected", not valid_abn("51824753557"))
check("short ABN rejected", not valid_abn("123"))
check("valid ACN accepted", valid_acn("004085616"))
check("mistyped ACN rejected", not valid_acn("004085617"))

raises("bad eligibility type refused", SynergyError,
       lambda: AuEligibility(registrant_name="X", eligibility_type="Wizard").check(),
       "not one of")
raises("bad ABN refused before the registry sees it", SynergyError,
       lambda: AuEligibility(registrant_name="X", eligibility_type="Company",
                             registrant_id="123", registrant_id_type="ABN").check(),
       "checksum")
raises("missing registrant name refused", SynergyError,
       lambda: AuEligibility(registrant_name="", eligibility_type="Company").check(),
       "legal name")
check("good eligibility passes",
      AuEligibility(registrant_name="Hostral Pty Ltd", eligibility_type="Company",
                    registrant_id="51824753556", registrant_id_type="ABN"
                    ).as_fields()["eligibilityType"] == "Company")

raises("malformed phone refused", SynergyError,
       lambda: Contact(first_name="A", last_name="B", email="a@b.com", phone="0390001234",
                       address="1 St", suburb="X", state="VIC", postcode="3174").check(),
       "+61.390001234")

raises(".au order with no eligibility refused before payment", OrderError,
       lambda: pipeline.create_order(
           email="a@b.com", business="B", contact={**CONTACT, "eligibility_type": ""},
           lines=[{"type": "domain", "domain": "example.com.au"}],
           stripe=stripe, success_url="s", cancel_url="c"),
       "not one of")


# ---------------------------------------------------------------- order flow

print("\n-- order flow --")

order = pipeline.create_order(
    email="owner@nwdental.com.au", business="NW Dental", contact=CONTACT,
    lines=[
        {"type": "hosting", "plan_id": "business", "domain": "nwdental.com.au"},
        {"type": "domain", "domain": "nwdental.com.au", "years": 2},   # two years up front: charged once
        {"type": "storage", "gb": 500},
    ],
    stripe=stripe, success_url="https://s/ok", cancel_url="https://s/no",
)
ORDER_ID = order["order_id"]
check("order totals hosting + domain + storage", order["total"] == 89.00 + 49.90 + 20.00,
      f"got {order['total']}")
check("order waits for payment", pipeline.get_order(ORDER_ID)["state"] == "awaiting_payment",
      pipeline.get_order(ORDER_ID)["state"])
check("a payment page was issued", bool(order["checkout_url"]))

raises("unpaid order cannot be built", OrderError,
       lambda: pipeline.fulfil(ORDER_ID, synergy), "has not been paid")


# ---------------------------------------------------------------- webhooks

print("\n-- webhooks --")

def signed_body(payload: dict, secret="whsec_test_secret", age=0):
    raw = json.dumps(payload).encode()
    ts = int(time.time()) - age
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, f"t={ts},v1={sig}"


paid_event = {
    "type": "checkout.session.completed",
    "data": {"object": {"payment_status": "paid", "client_reference_id": ORDER_ID,
                        "payment_intent": "pi_test_1"}},
}

raw, header = signed_body(paid_event)
check("a correctly signed webhook verifies", stripe.verify_webhook(raw, header)["type"]
      == "checkout.session.completed")

raw_bad, header_bad = signed_body(paid_event, secret="whsec_wrong")
raises("a forged signature is rejected", PaymentError,
       lambda: stripe.verify_webhook(raw_bad, header_bad), "did not match")

raw_old, header_old = signed_body(paid_event, age=3600)
raises("a replayed old webhook is rejected", PaymentError,
       lambda: stripe.verify_webhook(raw_old, header_old), "outside")

raises("a webhook with no signature header is rejected", PaymentError,
       lambda: stripe.verify_webhook(raw, ""), "no stripe-signature")

tampered = json.dumps(paid_event).encode() + b" "
raises("a tampered body is rejected", PaymentError,
       lambda: stripe.verify_webhook(tampered, header), "did not match")

unpaid = {"type": "checkout.session.completed",
          "data": {"object": {"payment_status": "unpaid", "client_reference_id": ORDER_ID}}}
check("an unpaid session yields no order to build", paid_order_id(unpaid) is None)
check("an unrelated event is ignored",
      paid_order_id({"type": "customer.created", "data": {"object": {}}}) is None)
check("a paid session yields the order id", paid_order_id(paid_event) == ORDER_ID)


# ---------------------------------------------------------------- fulfilment

print("\n-- fulfilment --")

pipeline.mark_paid(ORDER_ID, payment_ref="pi_test_1")
check("order marked paid", pipeline.get_order(ORDER_ID)["state"] == "paid")


def fake_b2(order_id, gb):
    return {"bucket": f"hostral-{order_id}", "quota_gb": gb}


done = pipeline.fulfil(ORDER_ID, synergy, b2_provision=fake_b2)
check("order is active once every line is built", done["state"] == "active", done["state"])
check("three lines were built", len([r for r in done["results"] if r["state"] == "done"]) == 3,
      str(done["results"]))
hosting = [r for r in done["results"] if r["type"] == "hosting"][0]
check("hosting line returned a cPanel username", bool(hosting["detail"].get("username")))
check("the cPanel password is not kept", "password" not in hosting["detail"])
import mailer
welcome = [m for m in mailer.SENT if "hosting" in m["subject"]]
check("a hosting welcome email goes to the customer", len(welcome) == 1
      and welcome[0]["to"] == "owner@nwdental.com.au", str([m["subject"] for m in mailer.SENT]))
check("the welcome email carries the sign-in details",
      "Username:" in welcome[0]["body"] and "Password:" in welcome[0]["body"])
check("no supplier is named in any email",
      not any(w in (m["subject"] + m["body"]).lower() for m in mailer.SENT
              for w in ("synergy", "backblaze", "nextcloud")))
check("the domain email is sent too", any("is registered" in m["subject"] for m in mailer.SENT))
check("the order notes the welcome was sent", hosting["detail"].get("welcome_sent") is True)

before = json.dumps(pipeline.get_order(ORDER_ID)["results"])
pipeline.fulfil(ORDER_ID, synergy, b2_provision=fake_b2)
check("a replayed webhook does not build the order twice",
      json.dumps(pipeline.get_order(ORDER_ID)["results"]) == before)

again = pipeline.mark_paid(ORDER_ID, payment_ref="pi_test_1")
check("marking an already-built order paid does not reopen it",
      again["state"] == "active", again["state"])

check("unknown order in a webhook is survivable", pipeline.mark_paid("ord_nope") is None)


# ---------------------------------------------------------------- failure

print("\n-- partial failure --")

order2 = pipeline.create_order(
    email="owner@dandytyre.com.au", business="Dandy Tyre", contact=CONTACT,
    lines=[
        {"type": "hosting", "plan_id": "starter", "domain": "dandytyre.com.au"},
        {"type": "item", "item_id": "vps-self", "quantity": 1},
    ],
    stripe=stripe, success_url="s", cancel_url="c",
)
pipeline.mark_paid(order2["order_id"])
done2 = pipeline.fulfil(order2["order_id"], synergy, b2_provision=fake_b2)
states = {r["type"]: r["state"] for r in done2["results"]}
check("a line needing hand work is marked failed, not silently dropped",
      states.get("item") == "failed", str(states))
check("the hosting line still went through", states.get("hosting") == "done", str(states))
check("the order is flagged partial", done2["state"] == "partial", done2["state"])
check("the reason is recorded", "Synergy panel" in (done2["error"] or ""), str(done2["error"]))

taken = synergy.check_domain("www.example.com")
check("an unavailable domain reports unavailable", taken["available"] is False)
free = synergy.check_domain("dandytyre.com.au")
check("an available domain reports its wholesale cost", free["available"] and free["cost"] == 12.75,
      str(free))


# ---------------------------------------------------------------- keys

print("\n-- credentials --")

def with_env(**env):
    """Run Stripe.from_env() with these variables set, then put them back."""
    def run():
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update({k: v for k, v in env.items() if v is not None})
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
        try:
            return Stripe.from_env()
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    return run


def with_env_drive(**env):
    """Same idea as with_env, for the drive's own variables."""
    def run():
        saved = {k: os.environ.get(k) for k in env}
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        try:
            return Drive.from_env()
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    return run


raises("a publishable key is refused as the secret key", PaymentError,
       with_env(STRIPE_SECRET_KEY="pk_live_oops", STRIPE_DRY_RUN=None), "publishable")
raises("no key at all is refused", PaymentError,
       with_env(STRIPE_SECRET_KEY=None, STRIPE_DRY_RUN=None), "stripe_secret_key")
check("a live key is reported as live",
      with_env(STRIPE_SECRET_KEY="sk_live_x", STRIPE_DRY_RUN=None)().live)
check("a test key is not reported as live",
      not with_env(STRIPE_SECRET_KEY="sk_test_x", STRIPE_DRY_RUN=None)().live)
raises("an unsigned webhook is refused when no webhook secret is set", PaymentError,
       lambda: Stripe(secret_key="sk_test_x", webhook_secret="").verify_webhook(b"{}", "t=1,v1=x"),
       "not set")


# ---------------------------------------------------------------- drive

print("\n-- drive --")

drive = Drive.from_env()

check("a login is derived from the email address",
      user_id_for("Anna.Smith@NWDental.com.au") == "anna.smith@nwdental.com.au",
      user_id_for("Anna.Smith@NWDental.com.au"))
check("the same address always gives the same login",
      user_id_for("a@b.com.au") == user_id_for("A@B.com.au"))
check("odd characters are normalised out",
      "+" not in user_id_for("a+tag@b.com.au"))
raises("a non-address is refused", DriveError, lambda: user_id_for("nope"), "not an email")
raises("an empty address is refused", DriveError, lambda: user_id_for(""), "not an email")

made = drive.create_customer("solo@nwdental.com.au", 500, "NW Dental")
check("a drive is created and the customer is invited by email",
      made["login"] and made["invited"] is True and made["quota_gb"] == 500, str(made))
check("no password exists anywhere in the result", "password" not in made)
check("a generated password satisfies a mixed-case policy",
      all(any(f(c) for c in new_password()) for f in (str.islower, str.isupper, str.isdigit)))

again = drive.create_customer("taken@nwdental.com.au", 100)
check("an existing drive is resized rather than failing the order",
      again["existing"] is True and again["quota_gb"] == 100, str(again))
check("an existing drive is not re-invited", again["invited"] is False)

use = drive.usage("owner@nwdental.com.au")
check("usage reports used, quota and percent",
      use["used_gb"] == 2.0 and use["quota_gb"] == 500.0 and use["percent"] == 0.4, str(use))

raises("a plain-http drive URL is refused", DriveError,
       with_env_drive(DRIVE_URL="http://drive.example.com", DRIVE_DRY_RUN=None,
                      DRIVE_ADMIN_USER="a", DRIVE_ADMIN_PASS="b"), "https")
raises("missing drive credentials are refused", DriveError,
       with_env_drive(DRIVE_URL=None, DRIVE_DRY_RUN=None,
                      DRIVE_ADMIN_USER=None, DRIVE_ADMIN_PASS=None), "drive_url")

# a storage line now builds a drive, not a bucket
order3 = pipeline.create_order(
    email="hello@springvalecc.org.au", business="Springvale CC", contact=CONTACT,
    lines=[{"type": "storage", "gb": 1000}],
    stripe=stripe, success_url="s", cancel_url="c",
)
pipeline.mark_paid(order3["order_id"])
done3 = pipeline.fulfil(order3["order_id"], synergy)
res3 = done3["results"][0]
check("a storage order provisions a drive", res3["state"] == "done", str(res3))
check("the drive line builds a team with the buyer as its admin",
      res3["detail"].get("admin") == "hello@springvalecc.org.au" and res3["detail"].get("group", "").startswith("team-")
      and res3["detail"].get("quota_gb") == 1000, str(res3.get("detail")))
check("the order records an invitation, never a password",
      "password" not in res3["detail"] and res3["detail"].get("invited") is True,
      str(res3["detail"]))
check("1 TB of drive is priced at $29", done3["total"] == 29.00, str(done3["total"]))


# ---------------------------------------------------------------- servers

print("\n-- servers --")
os.environ["BINARYLANE_DRY_RUN"] = "1"
VPS = {"email": "it@hallamsmash.com.au", "business": "Hallam Smash Repairs", "contact": CONTACT, "stripe": stripe, "success_url": "https://x", "cancel_url": "https://x"}
raises("a server order needs a name", pipeline.OrderError,
       lambda: pipeline.create_order(**dict(VPS, lines=[{"type": "item", "item_id": "vps-self", "os": "ubuntu"}])), "name")
raises("a server order needs a system", pipeline.OrderError,
       lambda: pipeline.create_order(**dict(VPS, lines=[{"type": "item", "item_id": "vps-self", "hostname": "web1", "os": "windows"}])), "Ubuntu")
vps = pipeline.create_order(**dict(VPS, lines=[{"type": "item", "item_id": "vps-self", "hostname": "Web1.HallamSmash.com.au", "os": "ubuntu"}]))
pipeline.mark_paid(vps["order_id"], payment_ref="sub_vps")
mailer.SENT.clear()
built = pipeline.fulfil(vps["order_id"], synergy)
d = built["results"][0]
check("a paid server order builds the server", d["state"] == "done" and d["detail"].get("server_id") and d["detail"].get("ip"), str(d))
check("the customer is emailed how to connect", any("Your server web1.hallamsmash.com.au is ready" in m["subject"] and "Username: root" in m["body"] for m in mailer.SENT))
check("the root password is not kept on the order", "password" not in json.dumps(pipeline.get_order(vps["order_id"])).lower())
check("non-payment powers the server off", pipeline.suspend_for_nonpayment(vps["order_id"], synergy) == ["Server web1.hallamsmash.com.au"])
check("paying powers it back on", pipeline.restore_after_payment(vps["order_id"], synergy) == ["Server web1.hallamsmash.com.au"])
managed = pipeline.create_order(**dict(VPS, lines=[{"type": "item", "item_id": "vps-full"}]))
pipeline.mark_paid(managed["order_id"], payment_ref="sub_vpsm")
check("the fully managed server still goes to a person", pipeline.fulfil(managed["order_id"], synergy)["results"][0]["state"] == "failed")
del os.environ["BINARYLANE_DRY_RUN"]


# ---------------------------------------------------------------- certificates

print("\n-- certificates --")
import certs, synergy as synergy_mod
SSLO = dict(VPS, email="owner@nwdental.com.au", business="NW Dental")
raises("a certificate order needs its domain", pipeline.OrderError,
       lambda: pipeline.create_order(**dict(SSLO, lines=[{"type": "item", "item_id": "ssl-dv"}])), "domain name")
raises("a single certificate covers one name", pipeline.OrderError,
       lambda: pipeline.create_order(**dict(SSLO, lines=[{"type": "item", "item_id": "ssl-dv", "domain": "a.com.au b.com.au"}])), "covers 1")
co = pipeline.create_order(**dict(SSLO, lines=[{"type": "item", "item_id": "ssl-dv", "domain": "https://NWDental.com.au/"}]))
pipeline.mark_paid(co["order_id"], payment_ref="sub_ssl")
mailer.SENT.clear()
cr = pipeline.fulfil(co["order_id"], synergy)["results"][0]
check("a paid certificate is ordered straight away", cr["state"] == "done" and cr["detail"].get("cert_id") == "9001", str(cr))
check("the customer is told how to prove the domain",
      any("One step to finish" in m["subject"] and "pki-validation/ABC123.txt" in m["body"] and "CNAME" in m["body"] for m in mailer.SENT))
check("the private key is not on the order", "PRIVATE KEY" not in json.dumps(pipeline.get_order(co["order_id"])))
check("nothing is issued before the domain check passes", certs.check(synergy) == [])
raises("it cannot be downloaded before it is issued", certs.CertError, lambda: certs.bundle("owner@nwdental.com.au", "9001", synergy), "not been issued")
synergy_mod._PRETEND_ISSUED.append(True)
mailer.SENT.clear()
check("once issued it is noticed", certs.check(synergy) == ["nwdental.com.au"])
check("and the customer is emailed once", len([m for m in mailer.SENT if "is issued" in m["subject"]]) == 1 and certs.check(synergy) == [])
b = certs.bundle("owner@nwdental.com.au", "9001", synergy)
check("the buyer downloads certificate, chain and key", "BEGIN CERTIFICATE" in b["certificate"] and "PRIVATE KEY" in b["private_key"] and b["chain"])
raises("nobody else can download it", certs.CertError, lambda: certs.bundle("eve@example.com", "9001", synergy), "not one of your")
import accounts as _acc
sv = [x for x in _acc.services("owner@nwdental.com.au") if x.get("cert")]
check("the account shows the certificate as ready", sv and sv[0]["cert"] == {"id": "9001", "issued": True}, str(sv))
ev = pipeline.create_order(**dict(SSLO, lines=[{"type": "item", "item_id": "ssl-ev"}]))
pipeline.mark_paid(ev["order_id"], payment_ref="sub_ev")
check("extended validation still goes to a person", pipeline.fulfil(ev["order_id"], synergy)["results"][0]["state"] == "failed")


# ---------------------------------------------------------------- transfers

print("\n-- transfers --")
TR = dict(VPS, email="owner@nwdental.com.au", business="NW Dental")
raises("a transfer needs its code", pipeline.OrderError, lambda: pipeline.create_order(**dict(TR, lines=[{"type": "transfer", "domain": "nwsmiles.com.au"}])), "transfer code")
raises("only extensions we sell can be transferred", pipeline.OrderError, lambda: pipeline.create_order(**dict(TR, lines=[{"type": "transfer", "domain": "nwsmiles.xyz", "auth": "ABC123xyz"}])), "extension")
tr = pipeline.create_order(**dict(TR, lines=[{"type": "transfer", "domain": "NWSmiles.com.au", "auth": "Epp-Code-99"}]))
stored = pipeline.get_order(tr["order_id"])
check("a transfer costs one year of the domain", stored["lines"][0]["price"] == 24.95 and stored["lines"][0]["renews"] == "year", str(stored["lines"][0]))
check("the transfer code is not written into the order", "Epp-Code-99" not in json.dumps(stored))
pipeline.mark_paid(tr["order_id"], payment_ref="sub_tr")
mailer.SENT.clear()
trr = pipeline.fulfil(tr["order_id"], synergy)["results"][0]
check("a paid transfer is started with the registry", trr["state"] == "done" and trr["detail"].get("transfer") == "started", str(trr))
check("the customer is told what happens next", any("transfer of nwsmiles.com.au has started" in m["subject"] for m in mailer.SENT))
check("the code is removed once used", pipeline._take_transfer_code(tr["order_id"], "nwsmiles.com.au") is None)
raises("the registry's refusal is passed on", SynergyError, lambda: synergy.can_transfer("nwsmiles.com.au", "WRONGCODE"), "")


# ---------------------------------------------------------------- self-service

print("\n-- self-service --")
import manage
ME = "owner@nwdental.com.au"
mine = _acc.services(ME)
host = next(x for x in mine if x["manage"] == "hosting"); dom = next(x for x in mine if x["manage"] == "domain")
check("hosting opens the control panel with a one-time link", manage.panel_link(ME, host["order_id"], host["line"], synergy).startswith("https://"))
np = manage.new_password(ME, host["order_id"], host["line"], synergy)
check("a new hosting password is made and shown once", len(np["password"]) >= 16 and np["for"])
raises("nobody else can touch the service", manage.ManageError, lambda: manage.panel_link("eve@example.com", host["order_id"], host["line"], synergy), "not one of your")
raises("a domain has no control panel", manage.ManageError, lambda: manage.panel_link(ME, dom["order_id"], dom["line"], synergy), "not available")
v = manage.domain_view(ME, dom["order_id"], dom["line"], synergy)
check("a domain shows its expiry and name servers", v["expires"] == "2027-12-23" and len(v["nameservers"]) == 3 and v["dns"] and v["records"] == [], str(v))
manage.dns_save(ME, dom["order_id"], dom["line"], {"type": "a", "name": "www", "content": "203.0.113.10"}, synergy)
manage.dns_save(ME, dom["order_id"], dom["line"], {"type": "MX", "name": "@", "content": "mx1.example.net", "prio": "10"}, synergy)
recs = manage.domain_view(ME, dom["order_id"], dom["line"], synergy)["records"]
check("DNS records are added under the customer's own domain", [r["name"] for r in recs] == ["www." + v["domain"], v["domain"]] and recs[1]["type"] == "MX", str(recs))
manage.dns_save(ME, dom["order_id"], dom["line"], {"id": recs[0]["id"], "type": "A", "name": "www", "content": "203.0.113.99"}, synergy)
check("a record can be changed", manage.domain_view(ME, dom["order_id"], dom["line"], synergy)["records"][-1]["content"] == "203.0.113.99")
manage.dns_delete(ME, dom["order_id"], dom["line"], recs[1]["id"], synergy)
check("a record can be removed", len(manage.domain_view(ME, dom["order_id"], dom["line"], synergy)["records"]) == 1)
raises("a bad address is refused", manage.ManageError, lambda: manage.dns_save(ME, dom["order_id"], dom["line"], {"type": "A", "name": "x", "content": "not-an-ip"}, synergy), "IP address")
raises("an unknown record type is refused", manage.ManageError, lambda: manage.dns_save(ME, dom["order_id"], dom["line"], {"type": "PTR", "name": "x", "content": "y"}, synergy), "record type")
raises("a record cannot be put on someone else's name", manage.ManageError, lambda: manage.dns_save(ME, dom["order_id"], dom["line"], {"type": "A", "name": "evil.com/", "content": "1.2.3.4"}, synergy), "not valid")
raises(".au names explain why privacy is not offered", manage.ManageError, lambda: manage.privacy(ME, dom["order_id"], dom["line"], True, synergy), "does not allow")


# ---------------------------------------------------------------- plan changes

print("\n-- plan changes --")
from payments import PaymentError as _PE
host = next(x for x in _acc.services(ME) if x["manage"] == "hosting")
pl = manage.plans_for(ME, host["order_id"], host["line"])
check("the customer sees every plan and which one they are on", len(pl["plans"]) == 4 and pl["current"] in ("starter", "essential", "business", "pro"), str(pl["current"]))
target = "business" if pl["current"] != "business" else "pro"
raises("the same plan is refused", manage.ManageError, lambda: manage.change_plan(ME, host["order_id"], host["line"], pl["current"], synergy, stripe), "already")
raises("an unknown plan is refused", manage.ManageError, lambda: manage.change_plan(ME, host["order_id"], host["line"], "gigantic", synergy, stripe), "listed")
raises("nobody else can change the plan", manage.ManageError, lambda: manage.change_plan("eve@example.com", host["order_id"], host["line"], target, synergy, stripe), "not one of your")
class _Refuses:
    def change_price(self, *a, **k): raise _PE("card declined")
before = pipeline.get_order(host["order_id"])
raises("if the price change fails, nothing changes", manage.ManageError, lambda: manage.change_plan(ME, host["order_id"], host["line"], target, synergy, _Refuses()), "Nothing has changed")
check("the order is untouched after a failed change", pipeline.get_order(host["order_id"])["lines"] == before["lines"])
mailer.SENT.clear()
done = manage.change_plan(ME, host["order_id"], host["line"], target, synergy, stripe)
after = pipeline.get_order(host["order_id"])
check("the plan changes", done["plan"] == target and after["lines"][host["line"]]["plan_id"] == target and after["lines"][host["line"]]["price"] == done["price"], str(after["lines"][host["line"]]))
check("the order total follows the new price", round(after["total"] - before["total"], 2) == round(done["price"] - before["lines"][host["line"]]["price"], 2))
check("the customer is told", any("hosting plan is now" in m["subject"] for m in mailer.SENT))
still = next(x for x in _acc.services(ME) if x["order_id"] == host["order_id"] and x["line"] == host["line"])
check("the account still shows the service, on its new plan", still["manage"] == "hosting" and still["status"] == "Active" and abs(still["price"] - done["price"]) < 0.01, str(still))


# ---------------------------------------------------------------- drive teams

print("\n-- drive teams --")
import accounts
from drive import Drive
BUYER = "hello@springvalecc.org.au"
team = accounts.team(BUYER, order3["order_id"])
check("the buyer sees their team, with themselves as admin",
      [m for m in team["members"] if m["admin"]] == [{"login": BUYER, "admin": True}], str(team))
added = accounts.team_add(BUYER, order3["order_id"], "Sam@SpringvaleCC.org.au")
check("the buyer adds a person, who gets their own invitation",
      added == {"login": "sam@springvalecc.org.au", "invited": True}, str(added))
check("the new person is in the team", len(accounts.team(BUYER, order3["order_id"])["members"]) == 2)
raises("a stranger cannot manage someone else's team", accounts.AccountError,
       lambda: accounts.team_add("owner@nwdental.com.au", order3["order_id"], "x@y.com.au"), "not one of your")
raises("the admin cannot remove themselves", accounts.AccountError,
       lambda: accounts.team_remove(BUYER, order3["order_id"], BUYER), "cannot remove yourself")
raises("only team members can be removed", accounts.AccountError,
       lambda: accounts.team_remove(BUYER, order3["order_id"], "owner@nwdental.com.au"), "not in your team")
accounts.team_remove(BUYER, order3["order_id"], "sam@springvalecc.org.au")
check("a removed person is out of the team", len(accounts.team(BUYER, order3["order_id"])["members"]) == 1)
accounts.team_add(BUYER, order3["order_id"], "sam@springvalecc.org.au")
pipeline.mark_paid(order3["order_id"], payment_ref="sub_drive")
off = pipeline.suspend_for_nonpayment(order3["order_id"], synergy)
check("non-payment suspends the whole team", off == ["Drive team Springvale CC"], str(off))
raises("a suspended team cannot be changed", accounts.AccountError,
       lambda: accounts.team_add(BUYER, order3["order_id"], "new@springvalecc.org.au"), "suspended")
check("paying restores the whole team",
      pipeline.restore_after_payment(order3["order_id"], synergy) == ["Drive team Springvale CC"])


# ---------------------------------------------------------------- website builder

print("\n-- website builder --")
import sites
host = next(x for x in _acc.services(ME) if x["manage"] == "hosting")
HO, HL = host["order_id"], host["line"]
first = sites.load(ME, HO, HL)
check("a new builder starts empty, for the right domain", first["project"] == "" and first["domain"] == host["domain"] and not first["published"], str(first)[:120])
raises("nothing to publish before a save", sites.SiteError, lambda: sites.publish(ME, HO, HL, synergy), "Save your page")
raises("an empty page is not saved", sites.SiteError, lambda: sites.save(ME, HO, HL, {"project": "{}", "html": " ", "css": ""}), "nothing on the page")
raises("an oversized page is refused in plain words", sites.SiteError, lambda: sites.save(ME, HO, HL, {"project": "{}", "html": "x" * (sites.MAX_HTML + 1), "css": ""}), "too large")
raises("a broken design record is refused", sites.SiteError, lambda: sites.save(ME, HO, HL, {"project": "{not json", "html": "<h1>Hi</h1>", "css": ""}), "could not be read")
raises("nobody else can save to it", manage.ManageError, lambda: sites.save("eve@example.com", HO, HL, {"project": "{}", "html": "<h1>Hi</h1>", "css": ""}), "not one of your")
dom = next(x for x in _acc.services(ME) if x["manage"] == "domain")
raises("the builder is for hosting only", sites.SiteError, lambda: sites.load(ME, dom["order_id"], dom["line"]), "comes with hosting")
sites.save(ME, HO, HL, {"title": "Anna <Dental>", "project": '{"pages":[]}', "html": "<body><h1>Welcome</h1></body>", "css": "h1{color:#123}</style><script>x</script>"})
again = sites.load(ME, HO, HL)
check("the draft comes back as saved", again["project"] == '{"pages":[]}' and again["title"] == "Anna <Dental>" and again["unpublished_changes"], str(again)[:160])
import hostpanel, pretend
hosting, _ = hostpanel._open(ME, HO, HL, synergy)
hosting.write("index.html", "<html>the old home page</html>")
web = lambda: {k[12:]: v for k, v in pretend.STATE[HO + "/" + str(HL)]["files"].items() if k.startswith("public_html/")}
out = sites.publish(ME, HO, HL, synergy)
files = web()
check("publishing writes the home page", "<h1>Welcome</h1>" in files["index.html"] and sites.MARK in files["index.html"] and "<body><body>" not in files["index.html"])
check("the title is escaped and the styles cannot break out", "Anna &lt;Dental&gt;" in files["index.html"] and "</style><script>" not in files["index.html"])
check("the old home page is kept beside it, not removed", out["kept"].startswith("index-before-builder-") and files[out["kept"]] == "<html>the old home page</html>", str(sorted(files)))
out2 = sites.publish(ME, HO, HL, synergy)
check("publishing again does not pile up copies of our own page", out2["kept"] == "" and len(web()) == 2, str(sorted(web())))
check("after publishing there are no unpublished changes", not sites.load(ME, HO, HL)["unpublished_changes"] and bool(sites.load(ME, HO, HL)["published"]))
raises("nobody else can publish it", manage.ManageError, lambda: sites.publish("eve@example.com", HO, HL, synergy), "not one of your")
raises("the builder refuses a sign-in link that is not https", sites.SiteError, lambda: sites.Panel("http://cp.example.net/x"), "could not reach")


print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    for name in FAIL:
        print("  failed:", name)
    raise SystemExit(1)
print("All checks passed.")


# ---------------------------------------------------------------- renewals

print("\n-- renewals --")
raises("monthly and yearly lines cannot share an order", OrderError,
       lambda: pipeline.create_order(
           email="a@b.co", business="B", contact=CONTACT,
           lines=[{"type": "hosting", "plan_id": "starter", "domain": "dandytyre.com.au"},
                  {"type": "domain", "domain": "dandytyre.com.au", "years": 1}],
           stripe=stripe, success_url="https://s/ok", cancel_url="https://s/no"), "separately")
_p = [{"cycle": "monthly"}, {"cycle": "annual", "years": 1}, {"cycle": "annual", "years": 3}]
for _l in _p[:1] + _p[2:]:
    pass
_a = [dict(_p[0])]; pipeline._set_renewals(_a)
_b = [dict(_p[1])]; pipeline._set_renewals(_b)
_c = [dict(_p[2])]; pipeline._set_renewals(_c)
check("hosting renews monthly", _a[0]["renews"] == "month")
check("a one-year domain renews yearly", _b[0]["renews"] == "year")
check("a multi-year domain is charged once", _c[0]["renews"] is None)


# ---------------------------------------------------------------- mailboxes

print("\n-- mailboxes --")
mailer.SENT.clear()
order_m = pipeline.create_order(
    email="owner@dandytyre.com.au", business="Dandy Tyre", contact=CONTACT,
    lines=[{"type": "item", "item_id": "mail-s", "address": "info@dandytyre.com.au"}],
    stripe=stripe, success_url="s", cancel_url="c")
pipeline.mark_paid(order_m["order_id"], payment_ref="sub_mail")
done_m = pipeline.fulfil(order_m["order_id"], synergy, b2_provision=fake_b2)
check("a paid mailbox is built automatically", done_m["state"] == "active", done_m["state"])
detail_m = done_m["results"][0].get("detail", {})
check("its supplier id is kept for later", bool(detail_m.get("hoid")), str(detail_m))
check("no password is stored with the order", "password" not in json.dumps(done_m["results"]).lower())
welcome_m = [m for m in mailer.SENT if "mailbox" in m["subject"]]
check("the owner of the mailbox is told how to sign in",
      len(welcome_m) == 1 and "info@dandytyre.com.au" in welcome_m[0]["body"] and "993" in welcome_m[0]["body"])
check("suspending for non-payment covers the mailbox",
      pipeline.suspend_for_nonpayment(order_m["order_id"], synergy) == ["info@dandytyre.com.au"])
check("paying switches it back on",
      pipeline.restore_after_payment(order_m["order_id"], synergy) == ["info@dandytyre.com.au"])
