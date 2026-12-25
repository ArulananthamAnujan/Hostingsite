"""
Welcome emails, sent as Hostral from Hostral's own mailbox.

Synergy's email templates cover domains, SSL and mailboxes, but there is no
template for a new hosting account, so nothing tells a hosting customer how
to sign in unless this server does. It also means the first email a
customer gets carries our name and address rather than a supplier's.

The hosting password passes through here once, on its way to the customer,
and is not written to the database or the log.
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

log = logging.getLogger("mailer")


class MailError(RuntimeError):
    pass


def _settings() -> dict:
    return {
        "host": os.environ.get("HOSTRAL_SMTP_HOST", ""),
        "port": int(os.environ.get("HOSTRAL_SMTP_PORT", "465") or 465),
        "user": os.environ.get("HOSTRAL_SMTP_USER", ""),
        "password": os.environ.get("HOSTRAL_SMTP_PASS", ""),
        "sender": os.environ.get("HOSTRAL_MAIL_FROM", ""),
        "dry": os.environ.get("HOSTRAL_MAIL_DRY_RUN", "").lower() in ("1", "true", "yes"),
    }


SENT: list[dict] = []   # dry-run outbox, so tests can read what would have gone


def send(to: str, subject: str, body: str, reply_to: str | None = None) -> None:
    cfg = _settings()
    if cfg["dry"]:
        SENT.append({"to": to, "subject": subject, "body": body, "reply_to": reply_to})
        log.info("dry run: mail to %s: %s", to, subject)
        return
    if not (cfg["host"] and cfg["sender"]):
        raise MailError("outgoing mail is not configured (HOSTRAL_SMTP_HOST, HOSTRAL_MAIL_FROM)")

    msg = EmailMessage()
    msg["From"] = f"Hostral <{cfg['sender']}>"
    msg["To"] = to
    # Our emails invite a reply, so a reply must reach a mailbox someone reads,
    # not the sending address.
    msg["Reply-To"] = reply_to or os.environ.get("HOSTRAL_REPLY_TO", "support@hostral.com.au")
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        ctx = ssl.create_default_context()
        if cfg["port"] == 465:
            server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ctx, timeout=30)
        else:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=30)
            server.starttls(context=ctx)
        with server:
            if cfg["user"]:
                server.login(cfg["user"], cfg["password"])
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"could not send to {to}: {exc}") from exc


def _site() -> str:
    return os.environ.get("HOSTRAL_SITE_URL", "https://hostral.com.au").rstrip("/")


def hosting_welcome(to: str, business: str, plan: str, domain: str,
                    username: str, password: str | None) -> None:
    """The first thing a new website customer reads. It leads to their
    dashboard, where everything is; the technical login comes last."""
    sender = _settings()["sender"] or "us"
    temporary = domain.endswith(".sites.hostral.com.au")
    lines = [
        f"Hello {business},",
        "",
        f"Your {plan} plan is ready" + (". Your website starts on a free address:" if temporary else f" for {domain}."),
        *([f"  https://{domain}"] if temporary else []),
        "",
        "Open your dashboard to put something on it:",
        f"  {_site()}/#/account",
        f"  Sign in with {to}. No account yet? Create one there with the same address.",
        "",
        "From the dashboard you can design a page, install WordPress, upload files,",
        "create email addresses" + (" and connect your own domain." if temporary else " and see your visitors."),
    ]
    if not temporary:
        lines += ["", f"If {domain} is not registered with us, point it here first: the Domains page",
                  "of your website shows the two records to set, with a button to copy them."]
    if password:
        lines += ["", "Only if you use an FTP program, this is its login. You never need it in the dashboard:",
                  f"  Server:    {domain}", f"  Username:  {username}", f"  Password:  {password}"]
    portal = os.environ.get("HOSTRAL_PORTAL_URL", "").strip()
    if portal:
        lines += ["", "Your billing (update your card, see invoices, cancel):", f"  {portal}"]
    lines += ["", "If you asked us to move an existing site across, we will be in touch",
              "to arrange it. Anything else, just reply: a person reads this inbox.",
              "", "Hostral", sender]
    send(to, f"Your Hostral hosting for {domain} is ready", "\n".join(lines))


def mailbox_welcome(to: str, business: str, address: str, password: str, server: str) -> None:
    domain = address.split("@")[1]
    send(to, f"Your new mailbox {address} is ready",
         "\n".join([
             f"Hello {business},", "", f"Your mailbox {address} is ready.", "",
             "Read your mail in a browser:",
             "  https://webmail.hostral.com.au", f"  Email address: {address}", f"  Password:      {password}", "",
             "You can set a new password at any time from your Hostral account, under Email:", f"  {_site()}/#/account/email", "",
             "Set it up in Outlook, Apple Mail or your phone with:",
             f"  Incoming (IMAP): {server}, port 993, SSL",
             f"  Outgoing (SMTP): {server}, port 465, SSL",
             f"  Username: {address}", "",
             f"For mail to arrive, {domain} must point its mail records at us:",
             f"  MX  mx1.{server} (priority 10)", f"  MX  mx2.{server} (priority 10)",
             f"  MX  mx3.{server} (priority 20)", f"  MX  mx4.{server} (priority 30)",
             f"  TXT v=spf1 include:spf.{server} ~all",
             "If your domain is registered with us, one press does it: open the mailbox under Email in",
             "your Hostral account and choose Set it up for me.",
             "", "Anything else, just reply: a person reads this inbox.", "", "Hostral",
             _settings()["sender"] or ""]))


def server_welcome(to: str, business: str, hostname: str, ip: str | None, os_name: str, password: str) -> None:
    send(to, f"Your server {hostname} is ready",
         "\n".join([
             f"Hello {business},", "", f"Your server {hostname} is built and starting up. Give it two or three minutes.", "",
             "Connect to it with SSH:",
             f"  Address:  {ip or 'we will email the address shortly'}", "  Username: root", f"  Password: {password}", "",
             f"It runs {os_name.capitalize()} in our Sydney data centre.", "",
             "Please change this password the first time you sign in, and set up SSH keys:",
             "this email is the only place the password exists.", "",
             "It is your server to run. If it stops responding, reply to this email and we will look at it.",
             "", "Hostral", _settings()["sender"] or ""]))


def cert_validation(to: str, business: str, name: str, proofs: list[dict]) -> None:
    lines = [f"Hello {business},", "", f"Your SSL certificate for {name} is ordered.", "",
             "Before it can be issued, the certificate authority needs proof that you control the domain.",
             "Do ONE of these for each name:", ""]
    for p in proofs:
        lines += [f"  {p.get('domain')}"]
        if p.get("dns"):
            lines += ["    Add this DNS record:", f"      {p['dns']}"]
        if p.get("filename") and p.get("beacon"):
            lines += ["    Or put a file on the website:",
                      f"      http://{p.get('domain')}/.well-known/pki-validation/{p['filename']}",
                      "      containing exactly:", f"      {p['beacon']}"]
        lines += [""]
    if not proofs:
        lines += ["  We will email the details of the check separately.", ""]
    lines += ["If your domain or hosting is with us, reply to this email and we will do this step for you.", "",
              "As soon as the check passes, the certificate is issued and we email you.",
              "You then download it from My account at hostral.com.au.", "", "Hostral", _settings()["sender"] or ""]
    send(to, f"One step to finish your SSL certificate for {name}", "\n".join(lines))


def cert_issued(to: str, business: str, name: str) -> None:
    send(to, f"Your SSL certificate for {name} is issued",
         "\n".join([f"Hello {business},", "", f"The SSL certificate for {name} has been issued.", "",
                    "Sign in to your Hostral account and choose Download certificate:", f"  {_site()}/#/account",
                    "The download holds the certificate, the chain and the private key.",
                    "Keep the private key to yourself.", "",
                    "If your website is hosted with us, reply to this email and we will install it for you.",
                    "", "Hostral", _settings()["sender"] or ""]))


def transfer_started(to: str, business: str, domain: str) -> None:
    send(to, f"Your transfer of {domain} has started",
         "\n".join([f"Hello {business},", "", f"We have asked the registry to move {domain} to Hostral.", "",
                    "What happens next:",
                    "  1. Your current provider may email you to approve the transfer. Approve it to speed things up.",
                    "  2. The move usually completes within five days. Your website and email keep working throughout.",
                    "  3. We email you when it is done, and the domain appears in your account under Domains.", "",
                    "One year is added to the domain's registration as part of the transfer.", "",
                    "If the transfer is refused, reply to this email and we will sort it out with you.",
                    "", "Hostral", _settings()["sender"] or ""]))


def transfer_done(to: str, business: str, domain: str) -> None:
    send(to, f"{domain} has arrived at Hostral",
         "\n".join([f"Hello {business},", "", f"{domain} is now with us, with a year added to it.", "",
                    "Your website and email carry on as before, because the name still uses the name",
                    "servers it came with. Some companies switch those off for names that have left them,",
                    "so bring its records here soon. One press copies them and switches over:", "",
                    f"  {_site()}/#/account/domains", "  Open the name, then choose Bring its records here.", "",
                    "Not sure? Reply to this email and we will do it with you.", "", "Hostral", _settings()["sender"] or ""]))


def transfer_refused(to: str, business: str, domain: str) -> None:
    send(to, f"The move of {domain} did not go through",
         "\n".join([f"Hello {business},", "", f"The move of {domain} to Hostral was refused, cancelled or ran out of time.",
                    "The name is still with your current provider and still works.", "",
                    "The usual reasons are a lock on the name, an old transfer code, or an email from your",
                    "provider that asked you to approve the move.", "",
                    "To try again, unlock the name there, get a fresh transfer code and reply to this email.",
                    "There is nothing more to pay. If you would rather leave it where it is, tell us and we will",
                    "refund the transfer.", "", "Hostral", _settings()["sender"] or ""]))


def domain_welcome(to: str, business: str, domain: str, years: int) -> None:
    sender = _settings()["sender"] or "us"
    send(to, f"{domain} is registered",
         "\n".join([f"Hello {business},", "",
                    f"{domain} is now registered in your name for {years} year"
                    f"{'' if years == 1 else 's'}, with auto-renew on.",
                    "", "You do not need to do anything. To choose where it leads, or to connect it to your",
                    "website, open it under Domains in your Hostral account:", f"  {_site()}/#/account/domains", "", "Hostral", sender]))


def owner_address() -> str:
    """Where notices for the business owner go: new orders and enquiries."""
    return os.environ.get("HOSTRAL_NOTIFY_TO", "").strip() or _settings()["sender"]


def owner_notice(subject: str, body: str, reply_to: str | None = None) -> None:
    to = owner_address()
    if not to:
        raise MailError("no address to notify (HOSTRAL_NOTIFY_TO or HOSTRAL_MAIL_FROM)")
    send(to, subject, body, reply_to=reply_to)
