"""What the supplier says about one name registered with us. Reads only.
Prints field names and harmless values: never the transfer code, never
anybody's details.

    python server/checks/names_live.py <domain>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hosttools                                  # noqa: E402
import manage                                     # noqa: E402
from synergy import Synergy, SynergyError         # noqa: E402

name, syn = sys.argv[1].lower(), Synergy.from_env()
OPEN = ("dnsConfig", "dnsConfigName", "domain_status", "transfer_status", "status", "nameServers", "idProtect", "autoRenew", "domain_expiry", "bulkInProgress")
info = syn.call("domainInfo", domainName=name)
print("fields:", ", ".join(sorted(info)))
for k in OPEN:
    if k in info:
        print(f"  {k}: {str(info[k])[:160]}")
print("  transfer code given:", bool(str(info.get("domainPassword") or "").strip()))
for call in ("listContacts", "listProtectedContacts"):
    try:
        who = syn.call(call, domainName=name)
        print(call, "->", {k: (sorted(v) if isinstance(v, dict) else type(v).__name__) for k, v in who.items()})
        r = who.get("registrant") or {}
        print("   phone looks like:", "".join("9" if c.isdigit() else c for c in str(r.get("phone") or "")), "| country:", r.get("country"), "| state:", r.get("state"))
    except SynergyError as exc:
        print(call, "refused:", exc.code, exc.message[:120])
try:
    zone = manage._records(syn.call("listDNSZone", domainName=name))
    print("records kept here:", len(zone), sorted({r["type"] for r in zone}))
except SynergyError as exc:
    print("records refused:", exc.code, exc.message[:160])
try:
    syn.call("listDNSZone", domainName="no-such-name-" + name)
except SynergyError as exc:
    print("records of a name that is not ours:", exc.code, "|", exc.message[:160])
try:
    syn.call("domainInfo", domainName="no-such-name-" + name)
except SynergyError as exc:
    print("a name that is not ours:", exc.code, "|", exc.message[:160])
print("public NS:", hosttools._dns(name, "NS"))
