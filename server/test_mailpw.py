"""Mailbox password change: python3 server/test_mailpw.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import mailpw

class Syn:
    def __init__(self, fail=False): self.calls = []; self.fail = fail
    def call(self, command, **f):
        self.calls.append((command, f))
        if command == "listHosting":
            return {"hoidList": [{"hoid": "aaa", "email": "", "domain": "x.test", "username": "xuser"},
                                 {"hoid": "bbb", "email": "Sam@Shop.test", "domain": "shop.test"}]}
        if self.fail: raise RuntimeError("supplier down")
        return {"status": "OK"}

PW = {"sam@shop.test": "old-password-1"}
def check(a, p): return PW.get(a) == p
n = 0
def ok(cond, what):
    global n; n += 1
    if not cond: print("FAIL", what); sys.exit(1)
def refuses(args, part, syn=None):
    syn = syn or Syn()
    try: mailpw.change(*args, syn, check=check, wait=0)
    except mailpw.MailPwError as e:
        ok(part in str(e), part + " / got: " + str(e)); ok(not any(a in str(e) for a in args[1:]), "no password in message")
        return syn
    ok(False, "should refuse: " + part)

refuses(("sam", "old-password-1", "brand-new-pass-9"), "full email")
refuses(("sam@shop.test", "old-password-1", "short"), "at least 10")
refuses(("sam@shop.test", "old-password-1", " brand-new-pass-9"), "no spaces")
refuses(("sam@shop.test", "old-password-1", "old-password-1"), "same as the current")
refuses(("sam@shop.test", "old-password-1", "sam-is-great-2027"), "email name")
s = refuses(("sam@shop.test", "wrong-password", "brand-new-pass-9"), "current password is not right")
ok(s.calls == [], "nothing sent to the supplier on a wrong password")
refuses(("pat@shop.test", "old-password-1", "brand-new-pass-9"), "current password is not right")
PW["pat@other.test"] = "old-password-1"
refuses(("pat@other.test", "old-password-1", "brand-new-pass-9"), "could not find that mailbox")
s = refuses(("sam@shop.test", "old-password-1", "brand-new-pass-9"), "current one still works", Syn(fail=True))
s = refuses(("sam@shop.test", "old-password-1", "brand-new-pass-9"), "not taken effect")   # supplier said OK, platform not yet
class Good(Syn):
    def call(self, command, **f):
        r = super().call(command, **f)
        if command == "hostingChangePassword": PW["sam@shop.test"] = f["newPassword"]
        return r
g = Good(); mailpw.change(" Sam@Shop.test ", "old-password-1", "brand-new-pass-9", g, check=check, wait=0)
ok(g.calls[-1] == ("hostingChangePassword", {"identifier": "bbb", "hoid": "bbb", "newPassword": "brand-new-pass-9"}), "right mailbox, right call")
ok(PW["sam@shop.test"] == "brand-new-pass-9", "changed")

os.environ["HOSTRAL_WEBMAIL_KEY"] = "k" * 32; os.environ.setdefault("HOSTRAL_NO_WATCHERS", "1")
import app as A
c = A.app.test_client()
ok(c.post("/webmail/password/wrong", data={"user": "a@b.test"}).status_code == 404, "wrong key")
r = c.post("/webmail/password/" + "k" * 32, data={"user": "sam@shop.test", "curpass": "x", "newpass": "short"})
ok(r.status_code == 400 and b"at least 10" in r.data, "route refuses a short password")
os.environ["HOSTRAL_WEBMAIL_KEY"] = ""
ok(c.post("/webmail/password/", data={}).status_code in (404, 405) and c.post("/webmail/password/x", data={}).status_code == 404, "off without a key")
print(n, "checks pass")
