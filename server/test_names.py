"""Domain names after the sale: joined up by themselves, followed on their way
here, their records brought over, and let go again. Run: python3 test_names.py
(no network, nothing real is registered)"""
import os
import tempfile
import time

os.environ.update(SYNERGY_DRY_RUN="1", STRIPE_DRY_RUN="1", HOSTRAL_MAIL_DRY_RUN="1", DRIVE_DRY_RUN="1", HOSTRAL_NO_WATCHERS="1",
                  HOSTRAL_MAIL_FROM="noreply@hostral.com.au", HOSTRAL_SITE_URL="https://hostral.com.au", PROVISION_SECRET="test-secret",
                  PROVISION_DB=os.path.join(tempfile.mkdtemp(), "names.db"), STRIPE_WEBHOOK_SECRET="whsec_test")
import accounts                                   # noqa: E402
import hosttools as T                             # noqa: E402
import mailer                                     # noqa: E402
import manage                                     # noqa: E402
import names                                      # noqa: E402
import orders as pipeline                         # noqa: E402
import pretend                                    # noqa: E402
import synergy as S                               # noqa: E402
from payments import Stripe                       # noqa: E402

good = bad = 0


def check(label, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else f"   [{str(detail)[:400]}]"))


def refuses(label, fn, needle=""):
    try:
        fn()
        check(label, False, "nothing was refused")
    except manage.ManageError as e:
        check(label, needle.lower() in str(e).lower(), str(e))


ME, EVE, syn, stripe = "anna@bakery.com.au", "eve@example.com", S.Synergy.from_env(), Stripe.from_env()
CONTACT = {"first_name": "Anna", "last_name": "Baker", "email": ME, "phone": "+61.390001234", "address": "1 Example St", "suburb": "Noble Park",
           "state": "VIC", "postcode": "3174", "country": "AU", "organisation": "Anna Bakery", "registrant_name": "Anna Bakery",
           "eligibility_type": "Company", "abn": "51824753556", "registrant_id_type": "ABN"}


def buy(lines, who=ME, join=True):
    o = pipeline.create_order(email=who, business="Anna Bakery", contact=dict(CONTACT, email=who), lines=lines, stripe=stripe, success_url="s", cancel_url="c")
    pipeline.mark_paid(o["order_id"], payment_ref="sub_" + o["order_id"][-6:])
    pipeline.fulfil(o["order_id"], syn)
    names.after_order(o["order_id"])
    if join:
        names.run_joins(syn)
    return o["order_id"]


def recs(order, line=0, who=ME):
    v = manage.domain_view(who, order, line, syn)
    return {(r["type"], r["name"]): r["content"] for r in v["records"]}


print("\n-- a name, then a website for it --")
A = buy([{"type": "domain", "domain": "annasbakery.com.au", "years": 1}])
buy([{"type": "hosting", "plan_id": "starter", "domain": "annasbakery.com.au"}])
r = recs(A)
check("a new name keeps its records here", manage.domain_view(ME, A, 0, syn)["dns"] and S._PRETEND_NS["annasbakery.com.au"]["config"] == "4")
check("the name leads to the website by itself", r.get(("A", "annasbakery.com.au")) == pretend.IP and r.get(("A", "www.annasbakery.com.au")) == pretend.IP, r)
check("and mail for it arrives at the website's addresses", r.get(("MX", "annasbakery.com.au")) == "mail.annasbakery.com.au" and "v=spf1" in r.get(("TXT", "annasbakery.com.au"), ""), r)
before = manage.domain_view(ME, A, 0, syn)["records"]
names.join_later(ME, "annasbakery.com.au"); names.run_joins(syn)
check("doing it again changes nothing", manage.domain_view(ME, A, 0, syn)["records"] == before)
check("nothing is left waiting", not names._store().execute("SELECT 1 FROM name_joins").fetchall())

print("\n-- bought at different times --")
B = buy([{"type": "hosting", "plan_id": "starter", "domain": "annascakes.com.au"}])
C = buy([{"type": "domain", "domain": "annascakes.com.au", "years": 1}])
check("a name bought after its website is connected too", recs(C).get(("A", "annascakes.com.au")) == pretend.IP, recs(C))
E = buy([{"type": "domain", "domain": "annasoven.com.au", "years": 1}])
check("a name on its own is left empty", recs(E) == {}, recs(E))
F = buy([{"type": "item", "item_id": "mail-m", "address": "hello@annasoven.com.au"}])
check("a mailbox bought for it later sets up its mail", recs(E).get(("MX", "annasoven.com.au")) == "mx4.ax.email" and "spf.ax.email" in recs(E).get(("TXT", "annasoven.com.au"), ""), recs(E))

print("\n-- what the owner has set is never touched --")
G = buy([{"type": "domain", "domain": "annastea.com.au", "years": 1}])
manage.dns_save(ME, G, 0, {"type": "CNAME", "name": "@", "content": "shops.example.com"}, syn)
manage.dns_save(ME, G, 0, {"type": "MX", "name": "@", "content": "aspmx.l.google.com", "prio": 1}, syn)
buy([{"type": "hosting", "plan_id": "starter", "domain": "annastea.com.au"}])
check("records that are already there stay as they are", recs(G) == {("CNAME", "annastea.com.au"): "shops.example.com", ("MX", "annastea.com.au"): "aspmx.l.google.com"}, recs(G))

print("\n-- when the supplier is slow --")
real = syn.use_our_dns
S.Synergy.use_our_dns = lambda self, d: (_ for _ in ()).throw(S.SynergyError("updateNameServers", "ERR", "try later"))
buy([{"type": "hosting", "plan_id": "starter", "domain": "annasjam.com.au"}])
K = buy([{"type": "domain", "domain": "annasjam.com.au", "years": 1}])
check("the order itself still finishes", pipeline.get_order(K)["state"] == "active")
row = names._store().execute("SELECT tries, due FROM name_joins WHERE domain='annasjam.com.au'").fetchone()
check("it waits for another try", row and row["tries"] == 1 and 0 < row["due"] - time.time() <= 60, dict(row) if row else None)
S.Synergy.use_our_dns = lambda self, d: self.call("updateNameServers", domainName=d, dnsConfigType=4, nameServers=list(S.DNS_HOSTS))
check("nothing happens before it is due", names.run_joins(syn) == 0 and not manage.domain_view(ME, K, 0, syn)["dns"])
with names._store() as con:
    con.execute("UPDATE name_joins SET due=0")
check("and then it is joined up", names.run_joins(syn) == 1 and recs(K).get(("A", "annasjam.com.au")) == pretend.IP, recs(K))

print("\n-- a part-finished order --")
P = buy([{"type": "hosting", "plan_id": "starter", "domain": "annaspies.com.au"}, {"type": "item", "item_id": "vps-full"}])
Q = buy([{"type": "domain", "domain": "annaspies.com.au", "years": 1}])
check("one line waits for a person", pipeline.get_order(P)["state"] == "partial", pipeline.get_order(P)["state"])
sv = {(s["type"]): s for s in accounts.services(ME) if s["order_id"] == P}
check("the finished ones can be managed already", sv["hosting"]["manage"] == "hosting" and sv["item"]["manage"] is None, sv)
check("and are joined up", recs(Q).get(("A", "annaspies.com.au")) == pretend.IP, recs(Q))
pipeline._set_state(P, "suspended")
refuses("an unpaid one stays closed", lambda: T.overview(ME, P, 0, {}, syn), "not active")
pipeline._set_state(P, "partial")

print("\n-- a name on its way here --")
S._PRETEND_DNS["annasflour.com.au"] = [{"id": "1", "hostName": "annasflour.com.au", "type": "A", "content": "198.51.100.7", "prio": 0},
                                       {"id": "2", "hostName": "www.annasflour.com.au", "type": "CNAME", "content": "annasflour.com.au", "prio": 0},
                                       {"id": "3", "hostName": "annasflour.com.au", "type": "MX", "content": "mx.oldhost.example", "prio": 5},
                                       {"id": "4", "hostName": "_dmarc.annasflour.com.au", "type": "TXT", "content": "v=DMARC1; p=none", "prio": 0}]
o = pipeline.create_order(email=ME, business="Anna Bakery", contact=CONTACT, lines=[{"type": "transfer", "domain": "annasflour.com.au", "auth": "Right-Code-1"}], stripe=stripe, success_url="s", cancel_url="c")
M = o["order_id"]
pipeline.mark_paid(M, payment_ref="sub_move1"); pipeline.fulfil(M, syn); names.after_order(M); names.run_joins(syn)
one = lambda: next(s for s in accounts.services(ME) if s["order_id"] == M)          # noqa: E731
check("it shows as on its way", one()["status"] == "On its way to us" and one()["manage"] is None, one())
refuses("it cannot be changed yet", lambda: manage.domain_view(ME, M, 0, syn), "on its way")
mailer.SENT.clear()
check("asking early changes nothing", names.follow_moves(syn)["moving"] == 1 and not mailer.SENT)
check("it is not asked about again straight away", names.follow_moves(syn) == {"here": 0, "refused": 0, "moving": 0})
S._PRETEND_MOVES["annasflour.com.au"] = "ok"
check("then it arrives", names.follow_moves(syn, every=0)["here"] == 1 and one()["status"] == "Active" and one()["manage"] == "domain", one())
check("its owner is told once", [m["subject"] for m in mailer.SENT] == ["annasflour.com.au has arrived at Hostral"], [m["subject"] for m in mailer.SENT])
names.follow_moves(syn, every=0)
check("and never twice", len(mailer.SENT) == 1)
v = manage.domain_view(ME, M, 0, syn)
check("it still uses the name servers it came with", not v["dns"] and v["moved_in"] and v["own_servers"] and v["records"] == [] and v["nameservers"][0] == "ns1.oldhost.example", v)
names.run_joins(syn)
check("joining up leaves it so", not manage.domain_view(ME, M, 0, syn)["dns"])

print("\n-- bringing its records here --")
f = names.find_records(ME, M, 0, {}, syn)
check("the records it has are found from outside", {(r["type"], r["name"]) for r in f["found"]} == {("A", "annasflour.com.au"), ("CNAME", "www.annasflour.com.au"), ("MX", "annasflour.com.au"), ("TXT", "_dmarc.annasflour.com.au")}, f)
check("with the order mail servers are tried in", next(r for r in f["found"] if r["type"] == "MX")["prio"] == 5, f)
kept = S._PRETEND_DNS.pop("annasflour.com.au")
look, T_look = T._look_up, None
T._look_up = lambda s, n, k: [f"{r['prio']} {r['content']}" if k == "MX" else r["content"] for r in kept if r["hostName"] == n and r["type"] == k]
v = names.use_ours(ME, M, 0, {}, syn)
T._look_up = look
check("one press brings them over", v["dns"] and v["copied"] == 4 and v["missed"] == [] and recs(M)[("MX", "annasflour.com.au")] == "mx.oldhost.example" and recs(M)[("TXT", "_dmarc.annasflour.com.au")] == "v=DMARC1; p=none", (v, recs(M)))
check("nothing is doubled if it is pressed again", names.use_ours(ME, M, 0, {}, syn)["dns"] and len(manage.domain_view(ME, M, 0, syn)["records"]) == 4)

print("\n-- a move that is refused --")
o = pipeline.create_order(email=ME, business="Anna Bakery", contact=CONTACT, lines=[{"type": "transfer", "domain": "annasyeast.com.au", "auth": "Right-Code-2"}], stripe=stripe, success_url="s", cancel_url="c")
N = o["order_id"]; pipeline.mark_paid(N, payment_ref="sub_move2"); pipeline.fulfil(N, syn)
S._PRETEND_MOVES["annasyeast.com.au"] = "transfer_rejected"; mailer.SENT.clear()
check("it is noticed", names.follow_moves(syn, every=0)["refused"] == 1 and next(s for s in accounts.services(ME) if s["order_id"] == N)["status"] == "Move refused")
check("the customer and the owner both hear of it", len(mailer.SENT) == 2 and {m["to"] for m in mailer.SENT} == {ME, mailer.owner_address()}, [(m["to"], m["subject"]) for m in mailer.SENT])
check("no supplier is named in either", not any("synergy" in (m["body"] + m["subject"]).lower() for m in mailer.SENT))

print("\n-- name servers of one's own --")
v = names.set_servers(ME, E, 0, {"servers": ["NS1.Example.com.", "ns2.example.com", "ns2.example.com", ""]}, syn)
check("a name can use other name servers", v["nameservers"] == ["ns1.example.com", "ns2.example.com"] and v["own_servers"] and not v["dns"] and v["records"] == [], v)
refuses("one is not enough", lambda: names.set_servers(ME, E, 0, {"servers": ["ns1.example.com"]}, syn), "at least two")
refuses("an address is not a name server", lambda: names.set_servers(ME, E, 0, {"servers": ["203.0.113.1", "203.0.113.2"]}, syn), "name server")
refuses("a record cannot be added while they are elsewhere", lambda: manage.dns_save(ME, E, 0, {"type": "A", "name": "@", "content": "203.0.113.4"}, syn))
v = names.use_ours(ME, E, 0, {"copy": False}, syn)
check("and come back", v["dns"] and not v["own_servers"] and v["copied"] == 0, v)

print("\n-- leaving --")
accounts.register(ME, "a long test pass 1", "Anna"); accounts.verify(mailer.SENT[-1]["body"].split("verify=")[1].split()[0]); mailer.SENT.clear()
refuses("the code is not shown without the password", lambda: names.leave_code(ME, A, 0, {"password": "wrong"}, syn), "not right")
check("nobody is written to about a wrong try", not mailer.SENT)
v = names.leave_code(ME, A, 0, {"password": "a long test pass 1"}, syn)
check("with it, the code is shown and the owner is told", v["code"].startswith("Move-") and mailer.SENT[-1]["to"] == ME and v["code"] not in mailer.SENT[-1]["body"], (v, mailer.SENT))
for _ in range(accounts.MAX_FAILS):
    try:
        names.leave_code(ME, A, 0, {"password": "wrong"}, syn)
    except manage.ManageError:
        pass
refuses("guessing locks it", lambda: names.leave_code(ME, A, 0, {"password": "a long test pass 1"}, syn), "fifteen minutes")

print("\n-- contact details --")
c = names.contacts(ME, A, 0, {}, syn)["contact"]
check("they can be read", c["organisation"] == "Example Bakery" and c["address"] == "1 Example St", c)
v = names.contacts_save(ME, A, 0, dict(c, phone="03 9000 5678", email="new@annasbakery.com.au", organisation="Somebody Else"), syn)["contact"]
again = names.contacts(ME, A, 0, {}, syn)["contact"]
check("and changed, all but who owns the name", again["phone"] == "+61.390005678" and again["email"] == "new@annasbakery.com.au" and again["organisation"] == "Example Bakery", again)
refuses("a phone number must be whole", lambda: names.contacts_save(ME, A, 0, dict(c, phone="9000"), syn), "phone")
refuses("a state must be real", lambda: names.contacts_save(ME, A, 0, dict(c, state="Victoria"), syn), "state")

print("\n-- whose name it is --")
for (what, how), call in names.CALLS.items():
    refuses(f"nobody else can use {what} ({how})", lambda call=call: call(EVE, A, 0, {"password": "x"}, syn), "not one of your")
refuses("a website is not a name", lambda: names.find_records(ME, B, 0, {}, syn), "not available")

print(f"\n{good} passed, {bad} failed")
raise SystemExit(1 if bad else 0)
