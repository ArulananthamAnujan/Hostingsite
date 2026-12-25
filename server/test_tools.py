"""Every page of a website's own dashboard, tried from end to end on a
make-believe hosting account: databases, PHP, WordPress, backups, FTP,
domains, redirects, forwarding, visitors, files and the overview.

Run: python3 test_tools.py   (no network, no real hosting)
"""
import gzip
import json
import os
import re
import tempfile

os.environ.update(SYNERGY_DRY_RUN="1", STRIPE_DRY_RUN="1", HOSTRAL_MAIL_DRY_RUN="1", DRIVE_DRY_RUN="1", HOSTRAL_NO_WATCHERS="1",
                  HOSTRAL_MAIL_FROM="noreply@hostral.com.au", HOSTRAL_SITE_URL="https://hostral.com.au", PROVISION_SECRET="test-secret",
                  PROVISION_DB=os.path.join(tempfile.mkdtemp(), "tools.db"), STRIPE_WEBHOOK_SECRET="whsec_test")
import accounts                                   # noqa: E402
import app as web                                 # noqa: E402
import hosttools as T                             # noqa: E402
import mailer                                     # noqa: E402
import manage                                     # noqa: E402
import orders as pipeline                         # noqa: E402
import pretend                                    # noqa: E402
import sites                                      # noqa: E402
from payments import Stripe                       # noqa: E402
from synergy import Synergy                       # noqa: E402

good = bad = 0


def check(label, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else f"   [{str(detail)[:300]}]"))


def refuses(label, fn, needle=""):
    try:
        fn()
        check(label, False, "nothing was refused")
    except manage.ManageError as e:
        check(label, needle.lower() in str(e).lower(), str(e))


ME, EVE, syn, stripe = "anna@bakery.com.au", "eve@example.com", Synergy.from_env(), Stripe.from_env()
CONTACT = {"first_name": "Anna", "last_name": "Baker", "email": ME, "phone": "+61.390001234", "address": "1 Example St", "suburb": "Noble Park",
           "state": "VIC", "postcode": "3174", "country": "AU", "organisation": "Anna Bakery", "registrant_name": "Anna Bakery",
           "eligibility_type": "Company", "abn": "51824753556", "registrant_id_type": "ABN"}


def buy(lines, who=ME):
    o = pipeline.create_order(email=who, business="Anna Bakery", contact=dict(CONTACT, email=who), lines=lines, stripe=stripe, success_url="s", cancel_url="c")
    pipeline.mark_paid(o["order_id"], payment_ref="sub_" + o["order_id"][-6:])
    pipeline.fulfil(o["order_id"], syn)
    return o["order_id"]


H = buy([{"type": "hosting", "plan_id": "starter", "domain": "annasbakery.com.au"}])
D = buy([{"type": "domain", "domain": "annascakes.com.au", "years": 1}])
O = buy([{"type": "hosting", "plan_id": "starter", "domain": "other.com.au"}], EVE)
at = (ME, H, 0)
state = lambda: pretend.STATE[f"{H}/0"]                                   # noqa: E731
files = lambda: state()["files"]                                         # noqa: E731
GOOD = "Flour-Water-Salt-9"

print("\n-- whose hosting it is --")
for (what, how), call in T.CALLS.items():
    refuses(f"nobody else can use {what} ({how})", lambda call=call: call(EVE, H, 0, {}, syn), "not one of your")
refuses("a domain has no website tools", lambda: T.db_list(ME, D, 0, {}, syn), "not available")

print("\n-- overview --")
v = T.overview(*at, {}, syn)
check("one answer holds the whole first page", {"domain", "address", "ssl", "kind", "php", "disk", "traffic", "mailboxes", "databases", "backups", "home", "plan", "since", "ip"} <= set(v), v)
check("a site made by hand is called files", v["kind"] == "files", v["kind"])
check("the storage limit is the plan's", v["disk"][1] == 5_368_709_120)
check("the certificate is asked for by itself when it is off", v["ssl"]["state"] == "working", v["ssl"])
state()["ssl"] = True
check("the first look does not wait for PHP", v["php"] == "")
again = T.overview(*at, {}, syn)
check("a second look answers at once from the last one", again["age"] is not None and again["ssl"]["state"] == "working")
with T._store() as con:
    con.execute("UPDATE tool_overviews SET at = at - 60")
v = T.overview(*at, {"fresh": "1"}, syn)
check("asking for a fresh look gets one, PHP included", v["ssl"]["state"] == "on" and v["php"] == "8.3", v)
check("nothing private is written down with it", not re.search(r"password|session|token", json.dumps(v), re.I))

print("\n-- databases --")
got = T.db_add(*at, {"name": "Shop", "password": GOOD}, syn)
check("a database and its login are made in one step", got == {"name": "demo_shop", "user": "demo_shop", "host": "localhost"} and state()["dbs"]["demo_shop"] == {"demo_shop"}, got)
row = T.db_list(*at, {}, syn)
check("it is listed with its login and server", row["databases"][0]["users"] == ["demo_shop"] and row["prefix"] == "demo_" and row["server"] == "MariaDB 11.4.14", row)
refuses("the same name twice is refused in plain words", lambda: T.db_add(*at, {"name": "demo_shop", "password": GOOD}, syn), "already exists")
check("a refusal leaves the first one alone", "demo_shop" in state()["dbs"])
refuses("a weak password is refused", lambda: T.db_add(*at, {"name": "x1", "password": "short"}, syn), "10 to 64")
refuses("an odd name is refused", lambda: T.db_add(*at, {"name": "a b;drop", "password": GOOD}, syn), "letters, numbers")
check("a new password is accepted", T.db_password(*at, {"user": "demo_shop", "password": GOOD}, syn)["user"] == "demo_shop")
refuses("another account's login cannot be touched", lambda: T.db_password(*at, {"user": "wp_admin", "password": GOOD}, syn), "not one of your")
refuses("removing needs the full name typed", lambda: T.db_remove(*at, {"name": "demo_shop", "confirm": "yes"}, syn), "full name")
gone = T.db_remove(*at, {"name": "demo_shop", "confirm": "demo_shop"}, syn)
check("a copy is kept before a database is removed", "demo_shop" not in state()["dbs"] and f"hostral-backups/{gone['copy']}/demo_shop.sql.gz" in files(), sorted(files()))

print("\n-- PHP --")
p = T.php_view(*at, {}, syn)
check("the version in use is shown, newest first", p["current"] == "8.3" and p["versions"][0]["version"] == "8.5", p["versions"][:2])
check("versions that no longer get fixes say so", next(x for x in p["versions"] if x["version"] == "7.4")["old"])
check("only the settings people change are shown", [o["name"] for o in p["options"]][:2] == ["upload_max_filesize", "memory_limit"] and len(p["options"]) == 5)
p = T.php_save(*at, {"version": "8.4"}, syn)
check("the version changes", p["current"] == "8.4")
p = T.php_save(*at, {"option": "upload_max_filesize", "value": "64M"}, syn)
raw = next(x for x in state()["php"]["available_versions"] if x["version"] == "8.4")["options"]
check("a larger upload also raises the limit behind it", raw["upload_max_filesize"]["value"] == "64M" and raw["post_max_size"]["value"] == "64M", raw)
p = T.php_save(*at, {"extra": "imagick", "on": True}, syn)
on = lambda: {e["name"] for e in next(x for x in state()["php"]["available_versions"] if x["version"] == "8.4")["extensions"] if e["state"] == "enabled"}      # noqa: E731
check("an add-on switches on, and every other one stays as it was", next(e for e in p["extras"] if e["name"] == "imagick")["on"] and {"gd", "nd_mysqli", "mbstring", "zip"} <= on(), on())
p = T.php_save(*at, {"extra": "imagick", "on": False}, syn)
check("and off again, alone", "imagick" not in on() and {"gd", "nd_mysqli", "mbstring", "zip"} <= on(), on())
for e in next(x for x in state()["php"]["available_versions"] if x["version"] == "8.4")["extensions"]:
    e["state"] = "disabled" if e["state"] == "enabled" else e["state"]
check("a set with nothing on is noticed", T.php_view(*at, {"fresh": "1"}, syn)["bare"])
p = T.php_save(*at, {"standard": True}, syn)
check("one press puts the standard add-ons back", not p["bare"] and {"nd_mysqli", "gd", "zip"} <= on() and "mysqli" not in on(), on())
check("settings that take any number offer useful ones", next(o for o in p["options"] if o["name"] == "max_execution_time")["choices"] == ["30", "60", "120", "300", "600"], p["options"])
refuses("a version we do not have is refused", lambda: T.php_save(*at, {"version": "9.9"}, syn), "versions listed")
refuses("a made-up setting is refused", lambda: T.php_save(*at, {"option": "auto_prepend_file", "value": "/etc/passwd"}, syn), "values listed")
refuses("a made-up value is refused", lambda: T.php_save(*at, {"option": "memory_limit", "value": "99T"}, syn), "values listed")

print("\n-- backups --")
files()["public_html/menu.html"] = "<p>Rye 9.50</p>"
T.db_add(*at, {"name": "orders", "password": GOOD}, syn)
b = T.backup_make(*at, {}, syn)
made = lambda rows: next(x for x in rows if x["why"] == "Made by you")      # noqa: E731
one = made(b["backups"])
check("a backup holds the website files and every database", [f["what"] for f in one["files"]] == ["Website files", "Database demo_orders"], one)
check("it says when it is ready", b["job"]["state"] == "done" and "ready" in b["job"]["said"], b["job"])
check("it is kept outside the public folder", all(not k.startswith("public_html/") for k in files() if "website.tar.gz" in k))
files()["public_html/menu.html"] = "<p>broken</p>"
r = T.backup_restore(*at, {"id": one["id"], "file": "website.tar.gz"}, syn)
check("restoring brings the page back", files()["public_html/menu.html"] == "<p>Rye 9.50</p>", files()["public_html/menu.html"])
safe = [x for x in r["backups"] if x["why"] == "Before a restore"]
check("how it was just before is kept too", len(safe) == 1 and "broken" in gzip.decompress(files()[f"hostral-backups/{safe[0]['id']}/website.tar.gz"]).decode(), r["backups"])
state()["dbs"].pop("demo_orders")
T.backup_restore(*at, {"id": one["id"], "file": "demo_orders.sql.gz"}, syn)
check("a database comes back as well", state().get("restored") == "demo_orders")
refuses("a backup that is not there is refused", lambda: T.backup_restore(*at, {"id": "20200101-000000", "file": "website.tar.gz"}, syn), "not found")
refuses("nothing outside the backups can be restored", lambda: T.backup_restore(*at, {"id": "../public_html", "file": "x.tar.gz"}, syn), "not found")
n = len(T.backup_list(*at, {}, syn)["backups"])
T.backup_remove(*at, {"id": one["id"]}, syn)
check("a backup taken off the list goes to the bin, not away", len(T.backup_list(*at, {}, syn)["backups"]) == n - 1 and any(one["id"] in k for k in state()["bin"]))
with T._store() as con:
    con.execute("INSERT OR REPLACE INTO tool_jobs (site, what, state, said, at) VALUES (?,?,?,?,?)", (f"{H}/0", "backup", "working", "", int(T.time.time())))
refuses("two long jobs cannot run at once", lambda: T.backup_make(*at, {}, syn), "already running")
with T._store() as con:
    con.execute("UPDATE tool_jobs SET at = at - 200")
check("a job cut off by a restart says so", T.job_view(*at, {}, syn)["job"]["state"] == "failed" and "start it again" in T.job_view(*at, {}, syn)["job"]["said"])
check("and another can then start", T.backup_make(*at, {}, syn)["job"]["state"] == "done")

print("\n-- downloads --")
newest = made(T.backup_list(*at, {}, syn)["backups"])
code = T.ticket(*at, {"id": newest["id"], "file": "website.tar.gz"}, syn)["ticket"]
browser = web.app.test_client()
got = browser.get("/account/download/" + code)
check("a backup downloads from a one-time address", got.status_code == 200 and "attachment" in got.headers["Content-Disposition"] and b"menu.html" in gzip.decompress(got.data), got.status_code)
check("the address works once", browser.get("/account/download/" + code).status_code == 410)
code = T.ticket(*at, {"path": "public_html/menu.html"}, syn)["ticket"]
check("a single file downloads too", browser.get("/account/download/" + code).data == b"<p>Rye 9.50</p>")
refuses("nothing outside the website folder can be asked for", lambda: T.ticket(*at, {"path": "../.ssh/id_rsa"}, syn), "inside your website folder")
with T._store() as con:
    check("the address itself is not stored", code not in json.dumps([tuple(r) for r in con.execute("SELECT * FROM tool_tickets")]))

print("\n-- FTP --")
f = T.ftp_add(*at, {"user": "designer", "password": GOOD, "folder": "public_html/shop"}, syn)
check("a login for one folder is made", f["made"] == "designer@annasbakery.com.au" and f["logins"][1]["folder"] == "public_html/shop" and f["logins"][0]["main"], f)
refuses("a login cannot reach outside the website", lambda: T.ftp_add(*at, {"user": "bad", "password": GOOD, "folder": "../"}, syn), "inside your website folder")
check("its password changes", T.ftp_password(*at, {"user": "designer", "password": GOOD}, syn)["ok"])
check("removing it leaves the files", len(T.ftp_remove(*at, {"user": "designer@annasbakery.com.au"}, syn)["logins"]) == 1 and "public_html/menu.html" in files())

print("\n-- domains --")
d = T.domains_view(*at, {}, syn)
check("the first address is shown as working", d["domains"][0]["here"] and d["domains"][0]["kind"] == "main" and d["sites"] == {"used": 1, "limit": 1}, d)
d = T.domain_add(*at, {"name": "https://www.AnnasCakes.com.au/", "kind": "alias"}, syn)
cakes = next(x for x in d["domains"] if x["name"] == "annascakes.com.au")
check("a domain is tidied and added", not cakes["here"] and cakes["ours"], cakes)
d = T.domain_point(*at, {"name": "annascakes.com.au"}, syn)
recs = manage.domain_view(ME, D, 0, syn)["records"]
check("a domain registered with us is pointed here in one press", sorted((r["name"], r["type"], r["content"]) for r in recs) ==
      [("annascakes.com.au", "A", pretend.IP), ("www.annascakes.com.au", "A", pretend.IP)], recs)
T.domain_point(*at, {"name": "annascakes.com.au"}, syn)
check("pressing it twice does not pile up records", len(manage.domain_view(ME, D, 0, syn)["records"]) == 2)
with T._store() as con:
    con.execute("UPDATE tool_overviews SET at = at - 60")
v = T.overview(*at, {"fresh": "1"}, syn)
check("the overview then uses the customer's own domain", v["address"] == "annascakes.com.au", v["address"])
refuses("a second website needs room on the plan", lambda: T.domain_add(*at, {"name": "second.com.au", "kind": "site"}, syn), "room for 1 website")
refuses("a wrong domain is refused", lambda: T.domain_add(*at, {"name": "not a domain"}, syn), "Enter the domain name")
refuses("our own domain cannot be claimed", lambda: T.domain_add(*at, {"name": "hostral.com.au"}, syn), "Enter the domain name")
refuses("the same domain twice is refused", lambda: T.domain_add(*at, {"name": "annascakes.com.au"}, syn), "already on another")
d = T.domain_add(*at, {"name": "shop", "kind": "sub"}, syn)
check("a part of the domain gets its own folder", any(x["name"] == "shop.annasbakery.com.au" and x["folder"] == "shop" for x in d["domains"]) and "public_html/shop" in files(), d["domains"])
refuses("a domain that is not here cannot be pointed", lambda: T.domain_point(*at, {"name": "elsewhere.com.au"}, syn), "first")
d = T.domain_add(*at, {"name": "order", "kind": "sub", "root": "annascakes.com.au"}, syn)
part = next(x for x in d["domains"] if x["name"] == "order.annascakes.com.au")
check("a part of the customer's own domain works by itself when the name is ours", part["here"] and part["ours"] is False and part["parent"] == "annascakes.com.au" and any(r["name"] == "order.annascakes.com.au" for r in manage.domain_view(ME, D, 0, syn)["records"]), part)
refuses("names every domain already uses are refused", lambda: T.domain_add(*at, {"name": "mail", "kind": "sub"}, syn), "already in use")
refuses("not on a domain that is somewhere else", lambda: T.domain_add(*at, {"name": "x", "kind": "sub", "root": "elsewhere.com.au"}, syn), "first")
check("it can be pointed again", T.domain_point(*at, {"name": "order.annascakes.com.au"}, syn)["domains"])
d = T.domain_remove(*at, {"name": "order.annascakes.com.au"}, syn)
manage.dns_delete(ME, D, 0, next(r["id"] for r in manage.domain_view(ME, D, 0, syn)["records"] if r["name"].startswith("order.")), syn)
d = T.domain_remove(*at, {"name": "annascakes.com.au"}, syn)
check("a domain comes off the website but stays registered", all(x["name"] != "annascakes.com.au" for x in d["domains"]) and manage.domain_view(ME, D, 0, syn)["domain"] == "annascakes.com.au")
check("secure addresses only, on", T.https_only(*at, {"on": True}, syn)["on"] and state()["force"])
state()["ssl"] = False
refuses("not before the certificate is on", lambda: T.https_only(*at, {"on": True}, syn), "certificate")
state()["ssl"] = True

print("\n-- redirects and forwarding --")
r = T.redirect_add(*at, {"from": "old-menu", "to": "https://annasbakery.com.au/menu.html"}, syn)
check("a redirect is added", r["redirects"] == [{"from": "/old-menu", "to": "https://annasbakery.com.au/menu.html", "lasting": True, "domain": "annasbakery.com.au", "root": "/home/demo/public_html"}], r)
refuses("it must lead to a full address", lambda: T.redirect_add(*at, {"from": "/a", "to": "menu"}, syn), "https://")
check("and removed", T.redirect_remove(*at, {"from": "/old-menu"}, syn)["redirects"] == [])

print("\n-- email --")
m = T.mail_add(*at, {"address": "Hello", "password": GOOD}, syn)
check("an address is made on the website's own domain", m["made"] == "hello@annasbakery.com.au" and m["mailboxes"][0]["address"] == "hello@annasbakery.com.au", m)
refuses("a weak password is refused", lambda: T.mail_add(*at, {"address": "x", "password": "123"}, syn), "10 to 64")
refuses("not at a domain that is somewhere else", lambda: T.mail_add(*at, {"address": "me@elsewhere.com.au", "password": GOOD}, syn), "first")
T.domain_add(*at, {"name": "annascakes.com.au", "kind": "alias"}, syn)
m = T.mail_add(*at, {"address": "orders@annascakes.com.au", "password": GOOD}, syn)
cakes = next(x for x in m["domains"] if x["name"] == "annascakes.com.au")
check("a connected domain has its own addresses", {"hello@annasbakery.com.au", "orders@annascakes.com.au"} == {x["address"] for x in m["mailboxes"]})
check("the records its mail needs are listed as missing", [r["id"] for r in cakes["records"]] == ["mx", "a", "spf", "dkim"] and not any(r["ok"] for r in cakes["records"]) and cakes["ours"], cakes)
manage.dns_save(ME, D, 0, {"type": "MX", "name": "@", "content": "aspmx.l.google.com", "prio": "1"}, syn)
manage.dns_save(ME, D, 0, {"type": "TXT", "name": "@", "content": "v=spf1 include:_spf.google.com ~all"}, syn)
refuses("mail that goes elsewhere is not moved by surprise", lambda: T.mail_fix(*at, {"name": "annascakes.com.au"}, syn), "another service now (aspmx")
m = T.mail_fix(*at, {"name": "annascakes.com.au", "move": True}, syn)
cakes = next(x for x in m["domains"] if x["name"] == "annascakes.com.au")
recs = manage.domain_view(ME, D, 0, syn)["records"]
check("one press puts every mail record in place", all(r["ok"] for r in cakes["records"]), cakes["records"])
check("the old mail server is replaced, and whoever else may send still may", [r["content"] for r in recs if r["type"] == "MX"] == ["mail.annascakes.com.au"] and
      [r["content"] for r in recs if "spf1" in r["content"]] == [f"v=spf1 ip4:{pretend.IP} include:_spf.google.com ~all"], recs)
check("the website's own records were not touched", {r["name"] for r in recs if r["type"] == "A"} == {"annascakes.com.au", "www.annascakes.com.au", "mail.annascakes.com.au"}, recs)
refuses("a domain that is not registered with us is not touched", lambda: T.mail_fix(*at, {"name": "annasbakery.com.au"}, syn), "Copy the records")
w = T.forward_add(*at, {"from": "Hello", "to": "anna@gmail.com"}, syn)
check("mail can be forwarded", w["forwards"] == [{"from": "hello@annasbakery.com.au", "to": "anna@gmail.com"}], w["forwards"])
refuses("not to itself", lambda: T.forward_add(*at, {"from": "hello", "to": "hello@annasbakery.com.au"}, syn), "itself")
check("and stopped", T.forward_remove(*at, {"from": "hello@annasbakery.com.au", "to": "anna@gmail.com"}, syn)["forwards"] == [])
check("a new password is accepted", T.mail_password(*at, {"address": "hello@annasbakery.com.au", "password": GOOD}, syn)["ok"])
print("\n-- reading website mail in Hostral Mail --")
listed = lambda: json.load(open(os.path.join(os.path.dirname(os.environ["PROVISION_DB"]), "webmail", "domains.json")))      # noqa: E731
check("Hostral Mail is told which server holds each domain", listed()["domains"] == {"annasbakery.com.au": "mail.example.net", "annascakes.com.au": "mail.example.net"} and listed()["platform"] == [], listed())
M = buy([{"type": "item", "item_id": "mail-m", "address": "Accounts@annascakes.com.au"}])
check("and which door of its relay leads there", listed()["ports"] == {"mail.example.net": 1201} and open(os.path.join(os.path.dirname(os.environ["PROVISION_DB"]), "webmail", "servers.txt")).read() == "1201 mail.example.net\n", listed())
check("a mailbox bought on its own at the same domain is still looked for in the right place", listed()["platform"] == ["accounts@annascakes.com.au"], listed())
import mailpw                                     # noqa: E402
check("each address knows where it lives", T.mail_home("Hello@annasbakery.com.au")[0] == "mail.example.net" and T.mail_home("accounts@annascakes.com.au") is None and T.mail_home("x@elsewhere.com") is None)
said, real_sign = [], mailpw.signs_in
mailpw.signs_in = lambda a, p, host="": said.append(host) or p == "Old-Password-11"
mailpw.change("hello@annasbakery.com.au", "Old-Password-11", "Fresh-Bread-2027", None, check=mailpw.signs_in, home=T.mail_home)
check("its password changes there, after the old one is proved", said and set(said) == {"mail.example.net"} or said == [""], said)
try:
    mailpw.change("hello@annasbakery.com.au", "wrong-password", "Fresh-Bread-2027", None, check=mailpw.signs_in, home=T.mail_home)
    check("a wrong old password is refused", False)
except mailpw.MailPwError as e:
    check("a wrong old password is refused", "not right" in str(e), e)
mailpw.signs_in = real_sign
box = (ME, M, 0)
v = T.box_view(*box, {}, syn)
check("a bought mailbox shows the records it needs", [r["id"] for r in v["records"]] == ["mx1", "mx2", "mx3", "mx4", "spf"] and v["ours"] and v["away"] == "mail.annascakes.com.au", v)
refuses("mail is not moved to it by surprise", lambda: T.box_fix(*box, {}, syn), "another service now")
v = T.box_fix(*box, {"move": True}, syn)
recs = manage.domain_view(ME, D, 0, syn)["records"]
check("one press puts them in place", all(r["ok"] for r in v["records"]) and len([r for r in recs if r["type"] == "MX"]) == 4 and v["away"] == "", v)
check("everyone who could send before still can", [r["content"] for r in recs if "spf1" in r["content"]] == [f"v=spf1 include:spf.ax.email ip4:{pretend.IP} include:_spf.google.com ~all"], [r["content"] for r in recs if "spf1" in r["content"]])
T.box_fix(*box, {}, syn)
check("pressing it again adds nothing", len([r for r in manage.domain_view(ME, D, 0, syn)["records"] if r["type"] == "MX"]) == 4)
refuses("a website is not a mailbox", lambda: T.box_view(*at, {}, syn), "not available")
T.mail_fix(*at, {"name": "annascakes.com.au", "move": True}, syn)
refuses("removing an address needs it typed in full", lambda: T.mail_remove(*at, {"address": "hello@annasbakery.com.au", "confirm": "yes"}, syn), "full address")
check("and then it goes", len(T.mail_remove(*at, {"address": "hello@annasbakery.com.au", "confirm": "hello@annasbakery.com.au"}, syn)["mailboxes"]) == 1)

print("\n-- visitors --")
n = T.visitors(*at, {}, syn)
check("thirty days are counted", len(n["days"]) == 30 and all(x["visitors"] > 0 for x in n["days"]), n["days"][:2])
check("robots and page parts are left out", sum(x["pages"] for x in n["days"]) == sum(c for _, c in n["top"]) and not any(".css" in t for t, _ in n["top"]), n["top"])
check("where people came from is shown", {s for s, _ in n["sources"]} == {"google.com", "facebook.com"}, n["sources"])
check("pages that were not found are shown", n["missing"][0][0] == "/old-price-list", n["missing"])
check("no visitor's address leaves the count", not re.search(r"\d+\.\d+\.\d+\.\d+", json.dumps(n)))
e = T.errors(*at, {}, syn)["errors"]
check("errors are shown in plain words, once each, without addresses or inside paths", [x["text"] for x in e] ==
      ["/robots.txt was asked for, but there is no such file", "PHP Warning: Undefined variable $menu in header.php on line 14"] and e[0]["times"] == 2 and e[0]["when"] == "2026-12-25 18:10", e)

print("\n-- files --")
check("a file is renamed", T.file_do(*at, {"do": "rename", "path": "public_html/menu.html", "to": "bread.html"}, syn)["to"] == "public_html/bread.html" and "public_html/bread.html" in files())
T.file_do(*at, {"do": "copy", "path": "public_html/bread.html"}, syn)
check("a copy sits beside it", "public_html/bread-copy.html" in files())
refuses("nothing is written over by a rename", lambda: T.file_do(*at, {"do": "rename", "path": "public_html/bread.html", "to": "bread-copy.html"}, syn), "already something")
T.file_do(*at, {"do": "move", "path": "public_html/bread-copy.html", "to": "public_html/shop"}, syn)
check("a file moves to another folder", "public_html/shop/bread-copy.html" in files())
z = T.file_do(*at, {"do": "zip", "path": "public_html/shop"}, syn)["to"]
check("a folder is packed", z.startswith("public_html/shop-") and z.endswith(".zip"), z)
refuses("only packed files can be unpacked", lambda: T.file_do(*at, {"do": "unzip", "path": "public_html/bread.html"}, syn), "zip")
refuses("the website folder itself cannot be renamed", lambda: T.file_do(*at, {"do": "rename", "path": "public_html", "to": "x"}, syn), "cannot be changed")
refuses("nothing outside can be moved in", lambda: T.file_do(*at, {"do": "move", "path": "public_html/bread.html", "to": "../../etc"}, syn), "inside your website folder")

print("\n-- the bin --")
import hostpanel                                  # noqa: E402
hostpanel.file_bin(*at, "public_html/bread.html", syn)
b = T.bin_list(*at, {}, syn)["files"]
check("a removed file is in the bin, with where it came from", any(x["name"] == "bread.html" and x["was"] == "public_html/bread.html" for x in b), b)
T.bin_restore(*at, {"name": "bread.html"}, syn)
check("and goes back where it was", "public_html/bread.html" in files() and not any(x["name"] == "bread.html" for x in T.bin_list(*at, {}, syn)["files"]))
refuses("only what is in the bin can be put back", lambda: T.bin_restore(*at, {"name": "../../etc/passwd"}, syn), "not in the bin")
refuses("emptying it needs the word typed", lambda: T.bin_empty(*at, {}, syn), "empty")
check("then it is empty", T.bin_empty(*at, {"confirm": "Empty"}, syn)["files"] == [])

print("\n-- weekly backups --")
check("on from the start", T.backup_list(*at, {}, syn)["weekly"]["on"])
mine = {x["id"] for x in T.backup_list(*at, {}, syn)["backups"]}
clock = [0]
real = T._stamp
T._stamp = lambda: f"202612{10 + clock[0]:02d}-020000"
for week in range(4):
    clock[0] = week
    T._note(H, 0, "weekly", {"on": True, "tried": 0})
    how = T.weekly_round(syn) if week else (first := T.weekly_round(syn))
rows = T.backup_list(*at, {}, syn)["backups"]
T._stamp = real
check("every website gets one", first.get("made") == 2, first)
check("the two latest are kept", [x["id"] for x in rows if x["why"] == "Weekly"] == ["20261213-020000-weekly", "20261212-020000-weekly"], [x["id"] for x in rows])
check("nothing the owner made is ever cleared away", mine <= {x["id"] for x in rows})
check("it is not made twice in a week", T.weekly_round(syn).get("not due") == 2)
T.weekly_set(*at, {"on": False}, syn)
T._note(H, 0, "weekly", dict(T._weekly(H, 0), tried=0))
check("switched off means off", T.weekly_one(ME, H, 0, syn) == "not due" and not T.overview(*at, {}, syn)["weekly"])
T.weekly_set(*at, {"on": True}, syn)

print("\n-- WordPress --")
before = files()["public_html/index.html"]
for x in next(v for v in state()["php"]["available_versions"] if v["version"] == state()["php"]["selected_version"])["extensions"]:
    x["state"] = "disabled" if x["state"] == "enabled" else x["state"]          # WordPress has to cope with this by itself
refuses("the login name admin is refused", lambda: T.wp_install(*at, {"title": "Anna", "user": "admin", "password": GOOD}, syn), "admin")
refuses("a short password is refused", lambda: T.wp_install(*at, {"title": "Anna", "user": "anna", "password": "shortpass1"}, syn), "12 characters")
w = T.wp_install(*at, {"title": "Anna <Bakery>", "user": "anna", "password": GOOD}, syn)
check("WordPress is installed", len(w["sites"]) == 1 and w["job"]["state"] == "done" and w["kind"] == "wordpress", w)
kept = [k for k in files() if "index-before-wordpress-" in k]
check("the old home page is kept", len(kept) == 1 and files()[kept[0]] == before and kept[0].split("/")[-1] in w["job"]["said"], kept)
with T._store() as con:
    check("the WordPress password is written nowhere", GOOD not in json.dumps([tuple(r) for r in con.execute("SELECT * FROM tool_jobs")]))
refuses("it is not installed twice in one place", lambda: T.wp_install(*at, {"user": "anna", "password": GOOD}, syn), "already installed")
check("one press signs in to it", T.wp_open(*at, {"id": w["sites"][0]["id"]}, syn)["url"].startswith("https://"))
refuses("another account's WordPress cannot be opened", lambda: T.wp_open(*at, {"id": "26_1"}, syn), "not found")
files()["public_html/wp-config.php"] = "<?php\ndefine( 'WP_HOME', 'http://old.example' );\n$table_prefix = 'wp_';\n"
state()["ssl"] = True
u = T.wp_address(*at, {"name": "annascakes.com.au"}, syn)
conf = files()["public_html/wp-config.php"]
check("WordPress follows the customer's own domain", u["url"] == "https://annascakes.com.au/" and conf.count("WP_HOME") == 1 and "define('WP_SITEURL', 'https://annascakes.com.au');" in conf and "$table_prefix" in conf, conf)
T.wp_address(*at, {"name": "annasbakery.com.au"}, syn)
check("changing it again replaces it", files()["public_html/wp-config.php"].count("WP_HOME") == 1 and "annascakes" not in files()["public_html/wp-config.php"])
check("the settings file is copied first", any("wp-config-before-" in k for k in files()))
refuses("not to a domain that is somewhere else", lambda: T.wp_address(*at, {"name": "elsewhere.com.au"}, syn), "first")
refuses("removing needs the word typed", lambda: T.wp_remove(*at, {"id": w["sites"][0]["id"]}, syn), "remove")
w = T.wp_remove(*at, {"id": w["sites"][0]["id"], "confirm": "Remove"}, syn)
check("removing makes a full backup first", w["sites"] == [] and any(x["why"] == "Before something was removed" and x["files"][0]["what"] == "Website files" for x in T.backup_list(*at, {}, syn)["backups"]), w)

print("\n-- malware check --")
r = T.scan(*at, {}, syn)
check("the last check is remembered", T.overview(*at, {}, syn)["scan"]["checked"] == r["checked"] and T.overview(*at, {}, syn)["scan"]["found"] == 0, r)

print("\n-- the first emails --")
mailer.SENT.clear()
buy([{"type": "hosting", "plan_id": "starter", "temp": True}])
w = next(m for m in mailer.SENT if "hosting for" in m["subject"])["body"]
check("the welcome email leads to the dashboard, not to a control panel", "https://hostral.com.au/#/account" in w and "control panel" not in w.lower() and "/cpanel" not in w and "free address" in w and "FTP" in w, w)

print("\n-- publishing, and the web address of each tool --")
sites.save(ME, H, 0, {"title": "Anna", "project": "{}", "html": "<h1>Fresh bread</h1>", "css": ""})
sites.publish(ME, H, 0, syn)
with T._store() as con:
    con.execute("UPDATE tool_overviews SET at = at - 60")
check("a page made in the builder is recognised", T.overview(*at, {"fresh": "1"}, syn)["kind"] == "builder")
accounts.register(ME, "a long enough pass 1", "Anna")
token = accounts.verify(re.search(r"\?verify=([\w-]+)", mailer.SENT[-1]["body"]).group(1))
head = {"Authorization": "Bearer " + token}
for what, how in T.CALLS:
    if how == "GET" and what != "box":
        reply = browser.get(f"/account/service/{H}/0/{what}", headers=head)
        check(f"the page can ask for {what}", reply.status_code == 200, reply.data[:200])
check("not without signing in", browser.get(f"/account/service/{H}/0/databases").status_code == 401)
check("and not somebody else's", browser.get(f"/account/service/{O}/0/databases", headers=head).status_code == 400)
everything = " ".join(browser.get(f"/account/service/{H}/0/{w}", headers=head).get_data(as_text=True) for w, h in T.CALLS if h == "GET" and w != "box")
check("no supplier or panel name is ever sent to the page", not re.search(r"synergy|cpanel|softaculous|cloudlinux", everything, re.I))

print(f"\n{good} passed, {bad} failed")
raise SystemExit(1 if bad else 0)
