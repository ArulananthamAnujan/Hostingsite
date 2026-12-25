"""What a customer can do to their own services from the dashboard:

  hosting / mailbox   one-click sign-in to the control panel, set a new password
  domain              see its details, edit DNS records, switch WHOIS privacy

Every call first proves the service is on one of this customer's own paid
orders. Supplier errors are turned into plain words; nothing internal leaks.
"""
from __future__ import annotations

import re
import secrets
from typing import Any

import orders as pipeline
from synergy import SynergyError

# A part-finished order still has finished services in it, and those are the
# customer's to manage while a person completes the rest.
LIVE = ("active", "partial", "provisioning")
RECORD_TYPES = ("A", "AAAA", "CNAME", "MX", "TXT", "SRV", "CAA")


class ManageError(RuntimeError):
    pass


def _find(email: str, order_id: Any, line_no: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The order, line and build result for one of this customer's services."""
    try:
        index = int(line_no)
    except (TypeError, ValueError):
        raise ManageError("That service was not found.") from None
    order = pipeline.get_order(str(order_id or ""))
    if not order or str(order.get("email", "")).lower() != email or not (0 <= index < len(order["lines"])):
        raise ManageError("That is not one of your services.")
    if order["state"] not in LIVE:
        raise ManageError("This service is not active. Bring the account up to date to manage it.")
    result = next((r for r in order.get("results", []) if r.get("line") == str(index) and r.get("state") == "done"), None)
    if result is None:
        result = next((r for r in order.get("results", []) if r.get("name") == order["lines"][index].get("name") and r.get("state") == "done"), None)
    if not result:
        raise ManageError("This service is still being set up.")
    return order, order["lines"][index], result


def _plain(exc: Exception, doing: str) -> ManageError:
    text = str(getattr(exc, "message", "") or exc)
    if re.search(r"not (supported|available|allowed)|unsupported", text, re.I):
        return ManageError(f"That is not available for this service.")
    return ManageError(f"We could not {doing} just now. Try again, or send us a message from Support.")


def _hosted(line: dict[str, Any], result: dict[str, Any], synergy: Any) -> str:
    detail = result.get("detail") or {}
    if line.get("type") == "hosting" and line.get("domain"):
        svc = {"domain": line["domain"], "username": None, "hoid": detail.get("hoid")}
    elif line.get("type") == "item" and line.get("address"):
        local, _, dom = line["address"].partition("@")
        svc = {"domain": dom, "username": local, "hoid": detail.get("hoid")}
    else:
        raise ManageError("That is not available for this service.")
    return pipeline._identifier(svc, synergy)


def panel_link(email: str, order_id: Any, line_no: Any, synergy: Any) -> str:
    """A one-time link that signs the customer straight in to the control panel."""
    _, line, result = _find(email, order_id, line_no)
    if line.get("type") != "hosting":
        raise ManageError("That is not available for this service.")
    ident = _hosted(line, result, synergy)
    try:
        url = str(synergy.call("hostingGetLogin", identifier=ident, hoid=ident).get("url") or "")
    except SynergyError as exc:
        raise _plain(exc, "open your control panel") from exc
    if not url.startswith("https://"):
        raise ManageError("We could not open your control panel just now. Try again in a moment.")
    return url


def new_password(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, str]:
    """Set a fresh password on a hosting account or mailbox. It is shown to the
    customer once and kept nowhere."""
    _, line, result = _find(email, order_id, line_no)
    ident = _hosted(line, result, synergy)
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    password = "".join(secrets.choice(alphabet) for _ in range(16)) + secrets.choice("!#*+-") + secrets.choice("23456789")
    try:
        synergy.call("hostingChangePassword", identifier=ident, hoid=ident, newPassword=password)
    except SynergyError as exc:
        raise _plain(exc, "change that password") from exc
    return {"password": password, "for": line.get("address") or line.get("domain") or ""}


# ---------------------------------------------------------------- domains

def _domain(email: str, order_id: Any, line_no: Any) -> str:
    order, line, _ = _find(email, order_id, line_no)
    if line.get("type") not in ("domain", "transfer") or not line.get("domain"):
        raise ManageError("That is not available for this service.")
    if line["type"] == "transfer":
        import names
        if names.move_state(order["id"], line_no) != "here":
            raise ManageError("This name is still on its way to us. You can manage it here as soon as it arrives.")
    return str(line["domain"]).lower()


_SUPPLIER = re.compile(r"synergy\s*wholesale", re.I)


def _records(reply: dict[str, Any]) -> list[dict[str, Any]]:
    rows = reply.get("records") or []
    if isinstance(rows, dict):
        rows = rows.get("item") or [rows]
    if isinstance(rows, dict):
        rows = [rows]
    out = []
    for r in rows:
        if not isinstance(r, dict) or str(r.get("type", "")).upper() in ("SOA", "NS"):
            continue
        nm = str(r.get("hostName") or r.get("recordName") or r.get("name") or "")
        kind = str(r.get("type") or r.get("recordType") or "").upper()
        body = str(r.get("content") or r.get("recordContent") or "")
        # Records our supplier keeps for its own use are not the customer's to
        # see or remove, and they would show the supplier's name.
        if _SUPPLIER.search(nm) or (kind == "CNAME" and _SUPPLIER.search(body)):
            continue
        out.append({"id": str(r.get("id") or ""), "name": r.get("hostName") or r.get("recordName") or r.get("name") or "",
                    "type": str(r.get("type") or r.get("recordType") or "").upper(),
                    "content": r.get("content") or r.get("recordContent") or "",
                    "ttl": r.get("ttl") or r.get("recordTTL") or "", "prio": r.get("prio") or r.get("recordPrio") or ""})
    return out


def domain_view(email: str, order_id: Any, line_no: Any, synergy: Any) -> dict[str, Any]:
    name = _domain(email, order_id, line_no)
    moved_in = _find(email, order_id, line_no)[1].get("type") == "transfer"
    info: dict[str, Any] = {}
    try:
        info = synergy.call("domainInfo", domainName=name)
    except SynergyError:
        pass
    config = str(info.get("dnsConfig") or "")
    records, dns_ok, unread = [], False, False
    try:
        records, dns_ok = _records(synergy.call("listDNSZone", domainName=name)), True
    except SynergyError as exc:
        if config in ("2", "4"):                # kept here: either nothing is in it yet, or we could not read it
            dns_ok = bool(re.search(r"no (dns )?records|not found|does not exist|no zone|empty", exc.message, re.I))
            unread = not dns_ok
    ours = config in ("2", "4") if config else dns_ok
    return {"domain": name, "expires": str(info.get("domain_expiry") or "")[:10], "status": str(info.get("domain_status") or ""),
            "nameservers": info.get("nameServers") or [], "privacy": str(info.get("idProtect") or "").lower() in ("enabled", "true", "1", "yes"),
            "dns": dns_ok and ours, "unread": unread, "own_servers": config == "1", "moved_in": moved_in, "records": records if ours else [], "types": list(RECORD_TYPES)}


def _record_fields(name: str, b: dict[str, Any]) -> dict[str, Any]:
    rtype = str(b.get("type") or "").upper()
    host = str(b.get("name") or "").strip().lower().rstrip(".")
    content = str(b.get("content") or "").strip()
    if rtype not in RECORD_TYPES:
        raise ManageError("Choose a record type: " + ", ".join(RECORD_TYPES) + ".")
    if host in ("", "@"):
        host = name
    elif not host.endswith(name):
        host = f"{host}.{name}"
    if not re.fullmatch(r"[a-z0-9_*]([a-z0-9_.*-]{0,251}[a-z0-9])?", host):
        raise ManageError("That record name is not valid.")
    if not content or len(content) > 1000 or any(c in content for c in "\r\n\x00"):
        raise ManageError("Enter what the record points to.")
    if rtype == "A" and not re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", content):
        raise ManageError("An A record points to an IP address, such as 203.0.113.10.")
    try:
        ttl = min(max(int(b.get("ttl") or 3600), 300), 86400)
        prio = min(max(int(b.get("prio") or (10 if rtype in ("MX", "SRV") else 0)), 0), 65535)
    except (TypeError, ValueError):
        raise ManageError("TTL and priority must be numbers.") from None
    return {"domainName": name, "recordName": host, "recordType": rtype, "recordContent": content, "recordTTL": ttl, "recordPrio": prio}


def dns_save(email: str, order_id: Any, line_no: Any, b: dict[str, Any], synergy: Any) -> None:
    name = _domain(email, order_id, line_no)
    fields = _record_fields(name, b)
    try:
        if b.get("id"):
            synergy.call("updateDNSRecord", recordID=str(b["id"]), **fields)
        else:
            synergy.call("addDNSRecord", **fields)
    except SynergyError as exc:
        raise _plain(exc, "save that record") from exc


def dns_delete(email: str, order_id: Any, line_no: Any, record_id: Any, synergy: Any) -> None:
    name = _domain(email, order_id, line_no)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(record_id or "")):
        raise ManageError("That record was not found.")
    try:
        synergy.call("deleteDNSRecord", domainName=name, recordID=str(record_id))
    except SynergyError as exc:
        raise _plain(exc, "remove that record") from exc


def privacy(email: str, order_id: Any, line_no: Any, on: bool, synergy: Any) -> None:
    name = _domain(email, order_id, line_no)
    if name.endswith(".au"):
        raise ManageError("The .au registry does not allow WHOIS privacy. Its public record already hides your personal contact details.")
    try:
        synergy.call("enableIDProtection" if on else "disableIDProtection", domainName=name)
    except SynergyError as exc:
        raise _plain(exc, "change WHOIS privacy") from exc


# ---------------------------------------------------------------- plan changes

def plans_for(email: str, order_id: Any, line_no: Any) -> dict[str, Any]:
    from catalogue import PLANS
    _, line, _ = _find(email, order_id, line_no)
    if line.get("type") != "hosting":
        raise ManageError("That is not available for this service.")
    return {"current": line.get("plan_id"),
            "plans": [{"id": p.id, "name": p.name, "price": p.price, "disk_gb": p.disk_gb, "sites": p.sites, "mailboxes": p.mailboxes}
                      for p in PLANS.values()]}


def change_plan(email: str, order_id: Any, line_no: Any, plan_id: Any, synergy: Any, stripe: Any) -> dict[str, Any]:
    """Move a hosting account to another plan: the hosting first, then the
    price. If the price change fails, the hosting is put back, so a customer
    is never on one plan and paying for another."""
    import json
    import mailer
    from catalogue import PLANS, cents
    from payments import PaymentError
    order, line, result = _find(email, order_id, line_no)
    if line.get("type") != "hosting":
        raise ManageError("That is not available for this service.")
    new, old = PLANS.get(str(plan_id or "")), PLANS.get(str(line.get("plan_id") or ""))
    if not new or not old:
        raise ManageError("Choose one of the plans listed.")
    if new.id == old.id:
        raise ManageError("You are already on that plan.")
    ident = _hosted(line, result, synergy)
    try:
        synergy.call("hostingChangePackage", identifier=ident, hoid=ident, newPlanName=new.synergy_plan)
    except SynergyError as exc:
        raise _plain(exc, "change your plan") from exc
    try:
        stripe.change_price(order.get("payment_ref") or "", cents(line["price"]), f"{new.name} hosting" if "hosting" in str(line.get("name", "")).lower() else new.name, cents(new.price))
    except PaymentError as exc:
        try:
            synergy.call("hostingChangePackage", identifier=ident, hoid=ident, newPlanName=old.synergy_plan)
        except SynergyError:
            mailer.owner_notice(f"ACTION NEEDED: plan change half done for {order['business']}",
                                f"Order {order['id']}: hosting for {line.get('domain')} was moved to {new.name} but the price "
                                f"change failed ({exc}) and it could not be moved back. Put it back to {old.name} by hand.")
        raise ManageError("We could not change your plan just now. Nothing has changed and nothing was charged.") from exc
    lines = order["lines"]
    index = int(line_no)
    was = lines[index].get("name")
    lines[index] = dict(lines[index], plan_id=new.id, name=str(lines[index].get("name", "")).replace(old.name, new.name) or new.name,
                        price=new.price, cost=round(new.cost, 2))
    results = order.get("results", [])
    for r in results:
        if r.get("name") == was:
            r["name"] = lines[index]["name"]
    with pipeline.db() as conn:
        conn.execute("UPDATE orders SET lines_json = ?, result_json = ?, total_cents = total_cents + ? WHERE id = ?",
                     (json.dumps(lines), json.dumps(results), cents(new.price) - cents(old.price), order["id"]))
    try:
        mailer.send(email, f"Your hosting plan is now {new.name}",
                    "\n".join([f"Hello {order['business']},", "", f"Your hosting for {line.get('domain')} has moved from {old.name} to {new.name}.", "",
                               f"New price: ${new.price:.2f} a month. The difference for the rest of this month appears on your next invoice.",
                               "", "Your website stayed online throughout.", "", "Hostral"]))
        mailer.owner_notice(f"Plan changed: {order['business']} {old.name} -> {new.name}", f"Order {order['id']}, {line.get('domain')}. Done automatically.")
    except Exception:
        pass
    return {"plan": new.id, "name": new.name, "price": new.price}
