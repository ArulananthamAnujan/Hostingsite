"""
Synergy Wholesale API client for Hostral Hosting.

Synergy's API is SOAP (rpc/encoded, NuSOAP) at
https://api.synergywholesale.com:443/server.php. Every call carries
resellerID and apiKey, and your server's public IP must be whitelisted in
Account Functions -> API Information first, or everything returns a login
error no matter how correct the request is.

Method names and field names come from the Synergy Wholesale API
documentation v3.15. Synergy state that field names are case sensitive and
must match the document exactly, so they are spelled here as published and
should not be "tidied up".

Nothing in this module belongs in a browser. The apiKey registers domains
and buys hosting against your account balance.
"""

from __future__ import annotations

import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

import requests

log = logging.getLogger("synergy")

ENDPOINT = os.environ.get("SYNERGY_ENDPOINT", "https://api.synergywholesale.com:443/server.php")
NAMESPACE = "urn:WholesaleSystem"
TIMEOUT = 60  # registry calls are not fast

SOAP_ENV = "http://schemas.xmlsoap.org/soap/envelope/"
SOAP_ENC = "http://schemas.xmlsoap.org/soap/encoding/"
XSD = "http://www.w3.org/2001/XMLSchema"
XSI = "http://www.w3.org/2001/XMLSchema-instance"

# Synergy returns a status string per command. OK and AVAILABLE are the two
# successes we act on; everything else is reported verbatim rather than
# guessed at, because their error vocabulary is long and changes.
OK_STATUSES = {"OK", "AVAILABLE"}

# Retrying a register call can register a second year or a second domain, so
# only calls that cannot double-charge are retried.
SAFE_TO_RETRY = {
    "balanceQuery", "checkDomain", "bulkCheckDomain", "domainInfo",
    "getDomainPricing", "getDomainEligibilityFields", "hostingGetService",
    "hostingListPackages", "listDomains",
}


class SynergyError(RuntimeError):
    """A call Synergy refused. `status` is their status string."""

    def __init__(self, command: str, status: str, message: str):
        self.command = command
        self.status = status
        self.message = message
        super().__init__(f"{command}: {status}: {message}")


# ------------------------------------------------------------------ SOAP

def _esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _value(name: str, value: Any) -> str:
    """One field of the request struct, encoded the way NuSOAP expects."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return f'<{name} xsi:type="xsd:boolean">{"true" if value else "false"}</{name}>'
    if isinstance(value, int):
        return f'<{name} xsi:type="xsd:int">{value}</{name}>'
    if isinstance(value, float):
        return f'<{name} xsi:type="xsd:float">{value}</{name}>'
    if isinstance(value, (list, tuple)):
        items = "".join(
            f'<item xsi:type="xsd:string">{_esc(v)}</item>' for v in value
        )
        return (
            f'<{name} xsi:type="SOAP-ENC:Array" '
            f'SOAP-ENC:arrayType="xsd:string[{len(value)}]">{items}</{name}>'
        )
    if isinstance(value, dict):
        inner = "".join(_value(k, v) for k, v in value.items())
        return f'<{name} xsi:type="tns:Map">{inner}</{name}>'
    return f'<{name} xsi:type="xsd:string">{_esc(value)}</{name}>'


def _envelope(command: str, fields: dict[str, Any]) -> bytes:
    body = "".join(_value(k, v) for k, v in fields.items())
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<SOAP-ENV:Envelope xmlns:SOAP-ENV="{SOAP_ENV}" xmlns:xsd="{XSD}" '
        f'xmlns:xsi="{XSI}" xmlns:SOAP-ENC="{SOAP_ENC}" xmlns:tns="{NAMESPACE}" '
        f'SOAP-ENV:encodingStyle="{SOAP_ENC}">'
        f"<SOAP-ENV:Body><tns:{command}>"
        f'<request xsi:type="tns:{command}Request">{body}</request>'
        f"</tns:{command}></SOAP-ENV:Body></SOAP-ENV:Envelope>"
    )
    return xml.encode("utf-8")


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_node(node: ET.Element) -> Any:
    children = list(node)
    if not children:
        return (node.text or "").strip()
    # An encoded array comes back as repeated <item> children.
    if all(_localname(c.tag) == "item" for c in children):
        return [_parse_node(c) for c in children]
    out: dict[str, Any] = {}
    for child in children:
        key = _localname(child.tag)
        parsed = _parse_node(child)
        if key in out:  # repeated keys collapse to a list
            if not isinstance(out[key], list):
                out[key] = [out[key]]
            out[key].append(parsed)
        else:
            out[key] = parsed
    return out


def _parse(raw: bytes, command: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SynergyError(command, "BAD_XML", f"could not parse the reply: {exc}") from exc

    body = root.find(f"{{{SOAP_ENV}}}Body")
    if body is None:
        raise SynergyError(command, "NO_BODY", "the reply had no SOAP body")

    fault = body.find(f"{{{SOAP_ENV}}}Fault")
    if fault is not None:
        detail = fault.findtext("faultstring") or "SOAP fault"
        raise SynergyError(command, "SOAP_FAULT", detail)

    for response in body:
        parsed = _parse_node(response)
        if isinstance(parsed, dict):
            # rpc/encoded wraps the struct in a single <return> part.
            if len(parsed) == 1 and "return" in parsed and isinstance(parsed["return"], dict):
                return parsed["return"]
            return parsed
    return {}


# ------------------------------------------------------------------ client

@dataclass
class Synergy:
    reseller_id: str
    api_key: str
    endpoint: str = ENDPOINT
    dry_run: bool = False
    session: requests.Session = field(default_factory=requests.Session)

    @classmethod
    def from_env(cls) -> "Synergy":
        reseller = os.environ.get("SYNERGY_RESELLER_ID", "")
        key = os.environ.get("SYNERGY_API_KEY", "")
        dry = os.environ.get("SYNERGY_DRY_RUN", "").lower() in ("1", "true", "yes")
        if not dry and not (reseller and key):
            raise SynergyError("config", "NO_CREDENTIALS",
                               "set SYNERGY_RESELLER_ID and SYNERGY_API_KEY, "
                               "or SYNERGY_DRY_RUN=1 to run without them")
        return cls(reseller_id=reseller, api_key=key, dry_run=dry)

    # -- the one place a request actually leaves the building --------------

    def call(self, _command: str, **fields: Any) -> dict[str, Any]:
        """Send one SOAP command. The command name is positional and spelled
        with a leading underscore so that a Synergy field actually named
        `command` (checkDomain has one) can be passed as a keyword without
        colliding with it."""
        command = _command
        payload = {"resellerID": self.reseller_id, "apiKey": self.api_key}
        payload.update({k: v for k, v in fields.items() if v is not None})

        if self.dry_run:
            log.info("dry run: %s %s", command, _redact(payload))
            return _pretend(command, payload)

        attempts = 3 if command in SAFE_TO_RETRY else 1
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                reply = self.session.post(
                    self.endpoint,
                    data=_envelope(command, payload),
                    headers={
                        "Content-Type": 'text/xml; charset="utf-8"',
                        "SOAPAction": f"{NAMESPACE}#{command}",
                    },
                    timeout=TIMEOUT,
                )
            except requests.RequestException as exc:
                last = exc
                if attempt + 1 < attempts:
                    time.sleep(2 ** attempt)
                    continue
                raise SynergyError(command, "NETWORK", str(exc)) from exc

            if reply.status_code >= 500 and attempt + 1 < attempts:
                time.sleep(2 ** attempt)
                continue
            if reply.status_code != 200:
                raise SynergyError(command, f"HTTP_{reply.status_code}",
                                   reply.text[:400])

            result = _parse(reply.content, command)
            status = str(result.get("status", "")).upper()
            # Calls about one service answer with that service's own state
            # ("ACTIVE", "SUSPENDED") in place of "OK", and say they worked
            # only in the message. Anything starting ERR is a refusal.
            message = str(result.get("errorMessage") or "")
            if status in OK_STATUSES or (
                    status and not status.startswith("ERR")
                    and re.search(r"(?<!un)(?<!not )success", message.lower())):
                return result
            raise SynergyError(command, status or "NO_STATUS",
                               str(result.get("errorMessage") or "no error message returned"))

        raise SynergyError(command, "UNREACHABLE", str(last))

    # -- account -----------------------------------------------------------

    def balance(self) -> float:
        """Your prepaid balance. Registration fails silently-ish if it runs out."""
        return float(self.call("balanceQuery").get("balance") or 0)

    # -- hosting -----------------------------------------------------------

    def hosting_packages(self) -> Any:
        return self.call("hostingListPackages").get("packages")

    def hosting_purchase(self, plan_name: str, domain: str, email: str,
                         username: str | None = None, password: str | None = None,
                         first_name: str | None = None, last_name: str | None = None
                         ) -> dict[str, Any]:
        """Create a cPanel account. planName must match a plan configured in
        your Synergy account exactly, so read hosting_packages() first."""
        result = self.call(
            "hostingPurchaseService",
            planName=plan_name, domain=domain, email=email,
            username=username, password=password,
            first_name=first_name, last_name=last_name,
        )
        return {
            "username": result.get("username") or username,
            "domain": result.get("domain") or domain,
            "email": result.get("email"),
            "password": result.get("password") or password,
            "hoid": result.get("hoid"),
            "server": result.get("server"),
        }

    def mailbox_purchase(self, plan_name: str, address: str, password: str, contact_email: str,
                         first_name: str | None = None, last_name: str | None = None) -> dict[str, Any]:
        """Create one mailbox. Synergy sells a mailbox through the same call
        as a hosting account: the plan is an Email Hosting plan, the domain
        is the part after the @ and the username is the part before it."""
        local, _, domain = address.partition("@")
        # For a mailbox the supplier takes the address from `email`, not from
        # `username`: sending the buyer's own address there created a mailbox
        # named after the buyer (seen live, 25 Dec 2026). So the mailbox's own
        # address goes in `email`; the buyer is told by our welcome email.
        return self.hosting_purchase(plan_name=plan_name, domain=domain, email=address,
                                     username=local, password=password,
                                     first_name=first_name, last_name=last_name)

    def find_service(self, domain: str, username: str | None = None) -> dict[str, Any] | None:
        """Look a service up by its domain (and mailbox name). Returns its
        hoid, which is the identifier every later call accepts."""
        listing = self.call("listHosting").get("hoidList") or []
        if isinstance(listing, dict):
            listing = [listing]
        for row in listing:
            if not isinstance(row, dict):
                continue
            if str(row.get("domain", "")).lower() != domain.lower():
                continue
            if username and str(row.get("username", "")).lower() != username.lower():
                continue
            return {"hoid": row.get("hoid"), "username": row.get("username"), "status": row.get("serviceStatus"),
                    "plan": row.get("plan"), "server": row.get("server")}
        return None

    def hosting_suspend(self, identifier: str, reason: str) -> None:
        self.call("hostingSuspendService", identifier=identifier, reason=reason)

    def hosting_unsuspend(self, identifier: str) -> None:
        self.call("hostingUnsuspendService", identifier=identifier)

    def hosting_change_package(self, identifier: str, new_plan_name: str) -> None:
        self.call("hostingChangePackage", identifier=identifier, newPlanName=new_plan_name)

    def hosting_terminate(self, identifier: str) -> None:
        """Irreversible. Synergy deletes the account and its files."""
        self.call("hostingTerminateService", identifier=identifier)

    def hosting_info(self, identifier: str) -> dict[str, Any]:
        return self.call("hostingGetService", identifier=identifier)

    # -- domains -----------------------------------------------------------

    def check_domain(self, domain: str, pricing: str = "create", years: int = 1) -> dict[str, Any]:
        """AVAILABLE or a raise. costPrice is the wholesale charge.

        `pricing` is Synergy's own `command` field: create, transfer,
        renew or restore. It is named differently here so it cannot
        collide with the SOAP command being called."""
        try:
            result = self.call("checkDomain", domainName=domain, command=pricing, years=years)
        except SynergyError as exc:
            # A taken name comes back as a non-OK status (UNAVAILABLE), which
            # call() raises on. That is an answer, not a failure. Anything that
            # means "could not ask" still raises.
            if exc.status == "NETWORK" or exc.status.startswith(("HTTP_", "ERR_LOGIN", "ERR_AUTH")) \
                    or exc.status in ("NO_STATUS",):
                raise
            return {"domain": domain, "available": False, "cost": 0.0, "premium": False,
                    "status": exc.status}
        return {
            "domain": domain,
            "available": str(result.get("status", "")).upper() == "AVAILABLE",
            "cost": float(result.get("costPrice") or 0),
            "premium": str(result.get("premium", "")).lower() in ("1", "true"),
        }

    def eligibility_fields(self, extension: str, kind: str | None = None) -> Any:
        """What the registry will demand for this extension, from the horse's
        mouth. Worth calling once per extension rather than hardcoding."""
        return self.call("getDomainEligibilityFields", extension=extension, type=kind).get("fields")

    def register_domain(self, domain: str, years: int, contact: "Contact",
                        nameservers: list[str], au: "AuEligibility | None" = None,
                        auto_renew: bool = True, id_protect: bool = False) -> dict[str, Any]:
        """Register a domain. .au extensions go through domainRegisterAU and
        require the eligibility block; everything else uses domainRegister."""
        fields: dict[str, Any] = {
            "domainName": domain,
            "years": years,
            "nameServers": nameservers,
            "autoRenew": auto_renew,
        }
        fields.update(contact.as_fields())

        if is_au(domain):
            if au is None:
                raise SynergyError("domainRegisterAU", "NO_ELIGIBILITY",
                                   f"{domain} is an .au domain and needs eligibility details")
            fields.update(au.as_fields())
            result = self.call("domainRegisterAU", **fields)
        else:
            fields["idProtect"] = id_protect
            result = self.call("domainRegister", **fields)

        return {"domain": domain, "years": years, "cost": float(result.get("costPrice") or 0)}

    def can_transfer(self, domain: str, auth_code: str) -> dict[str, Any]:
        """Ask the registry whether this name can move to us with this code.
        Raises SynergyError with the registry's reason when it cannot."""
        return self.call("isDomainTransferrable", domainName=domain, authInfo=auth_code)

    def transfer_domain(self, domain: str, auth_code: str, contact: dict[str, Any], renew: bool = True) -> dict[str, Any]:
        """Start moving a domain the customer already owns to us. The registry
        then asks the current registrar to release it, which can take days."""
        fields = {"domainName": domain, "authInfo": auth_code, "doRenewal": 1 if renew else 0, "renewYears": 1,
                  "autoRenew": 1, "firstname": contact.get("first_name"), "lastname": contact.get("last_name"),
                  "organisation": contact.get("organisation"), "address": contact.get("address"),
                  "suburb": contact.get("city"), "state": contact.get("state"), "postcode": contact.get("postcode"),
                  "country": "AU", "phone": contact.get("phone"), "email": contact.get("email")}
        result = self.call("transferDomain", **{k: v for k, v in fields.items() if v not in (None, "")})
        return {"domain": domain, "cost": float(result.get("costPrice") or 0), "transfer": "started"}

    def renew_domain(self, domain: str, years: int = 1) -> float:
        return float(self.call("renewDomain", domainName=domain, years=years).get("costPrice") or 0)

    def update_nameservers(self, domain: str, nameservers: list[str]) -> None:
        """Point a name at name servers of the customer's own choosing."""
        self.call("updateNameServers", domainName=domain, dnsConfigType=1, nameServers=nameservers)

    def use_our_dns(self, domain: str) -> None:
        """Keep a name's records here. Registering a name does not do this by
        itself, and records cannot be added until it is done."""
        self.call("updateNameServers", domainName=domain, dnsConfigType=4, nameServers=list(DNS_HOSTS))

    def domain_info(self, domain: str) -> dict[str, Any]:
        return self.call("domainInfo", domainName=domain)


# ------------------------------------------------------------------ inputs

AU_SUFFIXES = (".au",)

# From the v3.15 documentation. Checked here so a bad value is caught before
# it costs a registry round trip (and before auDA records a failed attempt).
ELIGIBILITY_TYPES = {
    "Charity", "Citizen/Resident", "Club", "Commercial", "Company",
    "Incorporated Association", "Industry Body", "Non-profit Organisation",
    "Other", "Partnership", "Pending", "Political Party", "Registered Business",
    "Religious/Church Group", "Sole Trader", "Trade Union", "Trademark",
}
REGISTRANT_ID_TYPES = {"ABN", "ACN", "OTHER"}
ELIGIBILITY_ID_TYPES = {
    "ACT BN", "NSW BN", "NT BN", "QLD BN", "SA BN", "TAS BN", "VIC BN",
    "WA BN", "TM", "OTHER",
}


def is_au(domain: str) -> bool:
    return domain.lower().endswith(AU_SUFFIXES)


def valid_abn(abn: str) -> bool:
    """The ABN checksum, so a typo is caught here rather than by the registry.
    Subtract 1 from the first digit, weight all eleven, and the sum is
    divisible by 89."""
    digits = re.sub(r"\D", "", abn or "")
    if len(digits) != 11:
        return False
    weights = [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19]
    nums = [int(d) for d in digits]
    nums[0] -= 1
    return sum(n * w for n, w in zip(nums, weights)) % 89 == 0


def valid_acn(acn: str) -> bool:
    digits = re.sub(r"\D", "", acn or "")
    if len(digits) != 9:
        return False
    weights = [8, 7, 6, 5, 4, 3, 2, 1]
    total = sum(int(d) * w for d, w in zip(digits[:8], weights))
    check = (10 - (total % 10)) % 10
    return check == int(digits[8])


@dataclass
class Contact:
    """The registrant. Synergy applies this set to the billing, admin and
    technical contacts when those are left out."""
    first_name: str
    last_name: str
    email: str
    phone: str          # +61.390001234
    address: str
    suburb: str
    state: str
    postcode: str
    country: str = "AU"
    organisation: str | None = None

    def as_fields(self) -> dict[str, Any]:
        self.check()
        return {
            "registrant_firstname": self.first_name,
            "registrant_lastname": self.last_name,
            "registrant_organisation": self.organisation,
            "registrant_address": [self.address],   # the API wants an array
            "registrant_suburb": self.suburb,
            "registrant_state": self.state,
            "registrant_country": self.country,
            "registrant_postcode": self.postcode,
            "registrant_phone": self.phone,
            "registrant_email": self.email,
        }

    def check(self) -> None:
        missing = [n for n in ("first_name", "last_name", "email", "phone",
                               "address", "suburb", "state", "postcode")
                   if not getattr(self, n)]
        if missing:
            raise SynergyError("contact", "INCOMPLETE",
                               "missing registrant details: " + ", ".join(missing))
        if "@" not in self.email:
            raise SynergyError("contact", "BAD_EMAIL", f"{self.email} is not an email address")
        if len(self.country) != 2:
            raise SynergyError("contact", "BAD_COUNTRY",
                               "country must be a two-letter code, such as AU")
        if not re.match(r"^\+\d{1,3}\.\d{5,15}$", self.phone):
            raise SynergyError("contact", "BAD_PHONE",
                               "phone must look like +61.390001234")


@dataclass
class AuEligibility:
    """What auDA requires for a .au domain. Getting this wrong is the single
    commonest reason an .au registration fails, so it is checked here."""
    registrant_name: str          # the entity's legal name, not the person's
    eligibility_type: str         # one of ELIGIBILITY_TYPES
    registrant_id: str | None = None
    registrant_id_type: str | None = None    # ABN, ACN, OTHER
    eligibility_name: str | None = None
    eligibility_id: str | None = None
    eligibility_id_type: str | None = None

    def as_fields(self) -> dict[str, Any]:
        self.check()
        return {
            "registrantName": self.registrant_name,
            "registrantID": self.registrant_id,
            "registrantIDType": self.registrant_id_type,
            "eligibilityType": self.eligibility_type,
            "eligibilityName": self.eligibility_name,
            "eligibilityID": self.eligibility_id,
            "eligibilityIDType": self.eligibility_id_type,
        }

    def check(self) -> None:
        if not self.registrant_name:
            raise SynergyError("eligibility", "NO_REGISTRANT_NAME",
                               "Enter the legal name of the business that will own this .au name, as it appears on its ABN.")
        if self.eligibility_type not in ELIGIBILITY_TYPES:
            raise SynergyError("eligibility", "BAD_ELIGIBILITY_TYPE",
                               f"{self.eligibility_type!r} is not one of: "
                               + ", ".join(sorted(ELIGIBILITY_TYPES)))
        if self.registrant_id_type and self.registrant_id_type not in REGISTRANT_ID_TYPES:
            raise SynergyError("eligibility", "BAD_ID_TYPE",
                               "registrantIDType must be ABN, ACN or OTHER")
        if self.eligibility_id_type and self.eligibility_id_type not in ELIGIBILITY_ID_TYPES:
            raise SynergyError("eligibility", "BAD_ELIGIBILITY_ID_TYPE",
                               "eligibilityIDType must be one of: "
                               + ", ".join(sorted(ELIGIBILITY_ID_TYPES)))
        # Since the 2022 .au rules the registrant must hold an Australian
        # presence; an ABN or ACN is how that is almost always proved.
        if self.registrant_id_type == "ABN" and not valid_abn(self.registrant_id or ""):
            raise SynergyError("eligibility", "BAD_ABN",
                               "that ABN fails its checksum, so the registry will reject it")
        if self.registrant_id_type == "ACN" and not valid_acn(self.registrant_id or ""):
            raise SynergyError("eligibility", "BAD_ACN",
                               "that ACN fails its checksum, so the registry will reject it")
        if self.registrant_id_type and not self.registrant_id:
            raise SynergyError("eligibility", "NO_REGISTRANT_ID",
                               "registrantIDType was given without a registrantID")


# ------------------------------------------------------------------ dry run

def _redact(fields: dict[str, Any]) -> dict[str, Any]:
    safe = dict(fields)
    for key in ("apiKey", "password"):
        if safe.get(key):
            safe[key] = "***"
    return safe


DNS_HOSTS = ("ns1.nameserver.net.au", "ns2.nameserver.net.au", "ns3.nameserver.net.au")
_PRETEND_DNS: dict[str, list] = {}
_PRETEND_NS: dict[str, dict] = {}     # name -> {"config", "servers"}; a new name keeps no records here until told to
_PRETEND_MOVES: dict[str, str] = {}   # name -> "moving", "ok" or "transfer_rejected"; tests change it
_PRETEND_WHO: dict[str, dict] = {}
_PRETEND_ISSUED: list[bool] = []      # tests append True to make the pretend certificate issue


def _pretend(command: str, fields: dict[str, Any]) -> dict[str, Any]:
    """Answers shaped like Synergy's, for running the pipeline end to end
    before the account exists. Never used when credentials are set."""
    domain = fields.get("domainName") or fields.get("domain") or "example.com.au"
    if command == "balanceQuery":
        return {"status": "OK", "balance": "500.00"}
    if command == "isDomainTransferrable":
        if str(fields.get("authInfo")) == "WRONGCODE":
            raise SynergyError(command, "ERR_DOMAIN_NOT_TRANSFERRABLE", "Invalid authorisation code")
        return {"status": "OK", "internalTransfer": "false", "expiry": "2027-06-01"}
    if command == "transferDomain":
        _PRETEND_MOVES[domain] = "moving"
        _PRETEND_NS[domain] = {"config": "1", "servers": ["ns1.oldhost.example", "ns2.oldhost.example"]}
        return {"status": "OK", "costPrice": "12.75"}
    if command == "updateNameServers":
        _PRETEND_NS[domain] = {"config": str(fields.get("dnsConfigType")), "servers": list(fields.get("nameServers") or [])}
        return {"status": "OK"}
    if command in ("listContacts", "listProtectedContacts"):
        return {"status": "OK", "registrant": dict(_PRETEND_WHO.get(domain) or {"firstname": "Anna", "lastname": "Baker", "organisation": "Example Bakery", "email": "anna@example.com",
                                                                                 "phone": "+61.390001234", "address1": "1 Example St", "suburb": "Noble Park", "state": "VIC", "postcode": "3174", "country": "AU"})}
    if command == "updateContact":
        _PRETEND_WHO[domain] = {k[11:]: (v[0] if isinstance(v, list) else v) for k, v in fields.items() if k.startswith("registrant_")}
        return {"status": "OK"}
    if command == "hostingGetLogin":
        return {"status": "OK", "url": "https://cp.example.net/login?session=dry"}
    if command == "hostingChangePassword":
        return {"status": "OK", "password": fields.get("newPassword")}
    if command == "domainInfo":
        ns, move = _PRETEND_NS.get(domain) or {"config": "5", "servers": list(DNS_HOSTS)}, _PRETEND_MOVES.get(domain, "ok")
        if move == "moving":
            return {"status": "OK", "transfer_status": "pending"}
        return {"status": "OK", "domain_status": move if "." in domain and not domain.endswith(".com") else "clientTransferProhibited", "domain_expiry": "2027-12-23 00:00:00",
                "nameServers": list(ns["servers"]), "dnsConfig": ns["config"], "idProtect": "Disabled", "domainPassword": "Move-" + re.sub(r"[^a-z]", "", domain)[:6] + "-42"}
    if command == "listDNSZone":
        return {"status": "OK", "records": list(_PRETEND_DNS.get(domain, []))}
    if command in ("addDNSRecord", "updateDNSRecord") and domain != "hostral.com.au" and (_PRETEND_NS.get(domain) or {}).get("config") not in ("2", "4"):
        raise SynergyError(command, "ERR_ADDDNSRECORD_FAILED", "DNS hosting is not enabled for this domain")
    if command in ("addDNSRecord", "updateDNSRecord"):
        zone = _PRETEND_DNS.setdefault(domain, [])
        rid = str(fields.get("recordID") or max([int(r["id"]) for r in zone] or [0]) + 1)
        zone[:] = [r for r in zone if r["id"] != rid] + [{"id": rid, "hostName": fields.get("recordName"), "type": fields.get("recordType"), "content": fields.get("recordContent"), "ttl": fields.get("recordTTL"), "prio": fields.get("recordPrio")}]
        return {"status": "OK", "id": rid}
    if command == "deleteDNSRecord":
        _PRETEND_DNS[domain] = [r for r in _PRETEND_DNS.get(domain, []) if r["id"] != str(fields.get("recordID"))]
        return {"status": "OK"}
    if command == "SSL_generateCSR":
        return {"status": "OK", "privKey": "-----BEGIN PRIVATE KEY-----\ndry\n-----END PRIVATE KEY-----", "csr": "-----BEGIN CERTIFICATE REQUEST-----\ndry\n-----END CERTIFICATE REQUEST-----"}
    if command == "SSL_purchaseSSLCertificate":
        return {"status": "OK", "certID": "9001", "certStatus": "PENDING", "commonName": "dry"}
    if command == "SSL_getDomainBeacon":
        return {"status": "OK", "filename": "ABC123.txt", "beacon": "beacon-text comodoca.com", "dns": "_abc.%s CNAME xyz.comodoca.com" % domain}
    if command == "SSL_getSSLCertificate":
        if not _PRETEND_ISSUED:
            raise SynergyError(command, "ERR_CERT_NOT_ISSUED", "Certificate has not been issued")
        return {"status": "OK", "cer": "-----BEGIN CERTIFICATE-----\ndry\n-----END CERTIFICATE-----", "caBundle": "chain", "expireDate": "2027-12-23"}
    if command == "checkDomain":
        taken = str(domain).lower().startswith(("google.", "www."))
        return {"status": "UNAVAILABLE" if taken else "AVAILABLE",
                "costPrice": "12.75" if is_au(str(domain)) else "22.00",
                "premium": "false"}
    if command == "hostingPurchaseService":
        stem = re.sub(r"[^a-z0-9]", "", str(domain).lower())[:8] or "account"
        return {"status": "OK", "username": fields.get("username") or stem, "domain": domain,
                "email": fields.get("email"), "hoid": "dryhoid" + stem,
                "password": fields.get("password") or "dry-run-not-a-password"}
    if command in ("domainRegister", "domainRegisterAU", "renewDomain"):
        return {"status": "OK", "costPrice": "12.75" if is_au(str(domain)) else "22.00"}
    if command == "hostingListPackages":
        return {"status": "OK", "packages": ["Starter", "Essential", "Business", "Pro"]}
    return {"status": "OK"}
