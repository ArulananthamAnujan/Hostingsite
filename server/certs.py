"""Paid SSL certificates, ordered from the supplier the moment they are paid for.

What happens:
  1. A private key and signing request are made for the customer's domain.
  2. The certificate is ordered. The issuer will not release it until the
     customer proves they control the domain, so they are emailed exactly
     what to add (a DNS record, or a small file on the website).
  3. check() looks at every certificate still waiting. When one is issued the
     customer is told, and can download it from their account.

The private key is kept in its own table and is only ever handed to the
signed-in customer who bought the certificate. Extended validation
certificates need paperwork and stay with a person.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

import mailer

log = logging.getLogger("certs")

PRODUCTS = {"ssl-dv": "1036", "ssl-md": "1175"}      # supplier product ids, read from its price list
MAX_NAMES = {"ssl-dv": 1, "ssl-md": 5}
NAME = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}")


class CertError(RuntimeError):
    pass


def _db():
    import orders
    return orders.db()


def _ready() -> None:
    with _db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS cert_orders (
            cert_id TEXT PRIMARY KEY, order_id TEXT, email TEXT, business TEXT,
            common_name TEXT, private_key TEXT, state TEXT, created REAL)""")


def names_for(item_id: str, raw: Any) -> list[str]:
    """The domain names a certificate line covers, checked. The first is the main one."""
    names = [n for n in re.split(r"[\s,;]+", str(raw or "").strip().lower()) if n]
    names = [re.sub(r"^https?://", "", n).strip("/") for n in names]
    if not names:
        raise CertError("Enter the domain name the certificate is for, such as yourbusiness.com.au")
    for n in names:
        if not NAME.fullmatch(n):
            raise CertError(f"{n} is not a domain name. Enter it like yourbusiness.com.au")
    if len(names) > MAX_NAMES[item_id]:
        raise CertError(f"This certificate covers {MAX_NAMES[item_id]} domain name{'s' if MAX_NAMES[item_id] > 1 else ''}; you entered {len(names)}")
    return list(dict.fromkeys(names))


def order(line: dict[str, Any], contact: dict[str, Any], order_row: dict[str, Any], synergy: Any) -> dict[str, Any]:
    _ready()
    names = line["names"]
    csr = synergy.call(
        "SSL_generateCSR", numOfYears=1, country="AU", state=contact.get("state") or "VIC",
        city=contact.get("city") or "Melbourne", organisation=order_row["business"], organisationUnit="IT",
        commonName=names[0], emailAddress=order_row["email"],
        subjectAltNames=",".join(names[1:]) or None, privateKeyLength=2048)
    key, request = csr.get("privKey"), csr.get("csr")
    if not key or not request:
        raise CertError("the signing request was not made")
    bought = synergy.call(
        "SSL_purchaseSSLCertificate", privateKey=key, csr=request, productID=PRODUCTS[line["item_id"]],
        firstName=contact.get("first_name") or order_row["business"], lastName=contact.get("last_name") or "-",
        emailAddress=order_row["email"], address=contact.get("address") or "-", city=contact.get("city") or "-",
        state=contact.get("state") or "VIC", postCode=contact.get("postcode") or "3000", country="AU",
        phone=contact.get("phone") or "+61.400000000", fax=contact.get("phone") or "+61.400000000")
    cert_id = str(bought.get("certID") or "")
    if not cert_id:
        raise CertError("the certificate order was not accepted")
    with _db() as conn:
        conn.execute("INSERT OR REPLACE INTO cert_orders VALUES (?,?,?,?,?,?,?,?)",
                     (cert_id, order_row["id"], order_row["email"], order_row["business"], names[0], key, "waiting", time.time()))
    detail = {"cert_id": cert_id, "common_name": names[0], "names": names, "cert_state": "waiting"}
    proofs = []
    for n in names:
        try:
            b = synergy.call("SSL_getDomainBeacon", certID=cert_id, domainName=n)
            proofs.append({"domain": n, "filename": b.get("filename"), "beacon": b.get("beacon"), "dns": b.get("dns")})
        except Exception as exc:                       # the order stands; a person can resend the proof
            log.error("no validation details for %s on %s: %s", n, cert_id, exc)
    try:
        mailer.cert_validation(order_row["email"], order_row["business"], names[0], proofs)
        detail["welcome_sent"] = True
    except mailer.MailError as exc:
        log.error("certificate email for order %s not sent: %s", order_row["id"], exc)
        detail["welcome_sent"] = False
    return detail


def check(synergy: Any, email: str | None = None) -> list[str]:
    """Look at certificates still waiting (all of them, or one customer's).
    Returns the names of any that have just been issued."""
    _ready()
    with _db() as conn:
        rows = conn.execute("SELECT cert_id, email, business, common_name FROM cert_orders WHERE state = 'waiting'"
                            + (" AND email = ?" if email else ""), (email,) if email else ()).fetchall()
    issued = []
    for row in rows:
        try:
            got = synergy.call("SSL_getSSLCertificate", certID=row["cert_id"])
        except Exception:
            continue                                   # not issued yet answers with an error
        if not str(got.get("cer") or "").strip():
            continue
        with _db() as conn:
            changed = conn.execute("UPDATE cert_orders SET state = 'issued' WHERE cert_id = ? AND state = 'waiting'",
                                   (row["cert_id"],)).rowcount
        if changed:                                    # only the caller that flipped it sends the email
            issued.append(row["common_name"])
            try:
                mailer.cert_issued(row["email"], row["business"], row["common_name"])
            except mailer.MailError as exc:
                log.error("issued email for %s not sent: %s", row["cert_id"], exc)
    return issued


def state_of(cert_id: str) -> str:
    _ready()
    with _db() as conn:
        row = conn.execute("SELECT state FROM cert_orders WHERE cert_id = ?", (cert_id,)).fetchone()
    return row["state"] if row else "waiting"


def bundle(email: str, cert_id: str, synergy: Any) -> dict[str, str]:
    """The issued certificate, its chain and its key, for the customer who bought it."""
    _ready()
    with _db() as conn:
        row = conn.execute("SELECT * FROM cert_orders WHERE cert_id = ? AND email = ?", (str(cert_id), email)).fetchone()
    if not row:
        raise CertError("That is not one of your certificates.")
    try:
        got = synergy.call("SSL_getSSLCertificate", certID=row["cert_id"])
    except Exception as exc:
        raise CertError("This certificate has not been issued yet. Complete the domain check we emailed you.") from exc
    if not str(got.get("cer") or "").strip():
        raise CertError("This certificate has not been issued yet. Complete the domain check we emailed you.")
    return {"name": row["common_name"], "certificate": got.get("cer") or "", "chain": got.get("caBundle") or "",
            "private_key": row["private_key"], "expires": str(got.get("expireDate") or "")}
