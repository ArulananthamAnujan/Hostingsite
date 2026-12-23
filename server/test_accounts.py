"""Customer accounts: create, confirm, sign in, forgot, reset, sign out, lock.

Run: python3 test_accounts.py   (no network, no real email)
"""
import time
import os, re, sqlite3, sys, tempfile

DB = os.path.join(tempfile.mkdtemp(), "accounts.db")
os.environ.update(SYNERGY_DRY_RUN="1", STRIPE_DRY_RUN="1", HOSTRAL_MAIL_DRY_RUN="1",
                  HOSTRAL_MAIL_FROM="noreply@hostral.com.au", HOSTRAL_SITE_URL="https://hostral.com.au",
                  PROVISION_SECRET="test-secret", PROVISION_DB=DB, STRIPE_WEBHOOK_SECRET="whsec_test")
import accounts, mailer   # noqa: E402

passed = failed = 0
def check(label, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else f"   [{detail}]"))
def refuses(label, fn, needle):
    try:
        fn(); check(label, False, "no error raised")
    except accounts.AccountError as e:
        check(label, needle.lower() in str(e).lower(), str(e))
link = lambda kind: re.search(r"\?%s=([\w-]+)" % kind, mailer.SENT[-1]["body"]).group(1)

refuses("a short password is refused", lambda: accounts.register("a@b.co", "short"), "at least")
refuses("a bad email is refused", lambda: accounts.register("not-an-email", "long enough pass"), "valid email")
accounts.register("Cust@Example.com", "correct horse 42", "Anna")
check("creating an account sends a confirmation link", "Confirm" in mailer.SENT[-1]["subject"])
refuses("an unconfirmed account cannot sign in", lambda: accounts.sign_in("cust@example.com", "correct horse 42"), "confirm your email")
token = accounts.verify(link("verify"))
check("the link confirms the address and signs in", accounts.who(token) == "cust@example.com")
refuses("a confirmation link works once", lambda: accounts.verify("nope"), "expired")
refuses("a wrong password is refused", lambda: accounts.sign_in("cust@example.com", "wrong wrong wrong"), "not right")
refuses("an unknown address gets the same answer", lambda: accounts.sign_in("ghost@example.com", "whatever 123"), "not right")
check("the right password signs in, any letter case in the email", bool(accounts.sign_in("CUST@example.com", "correct horse 42")))
n = len(mailer.SENT); accounts.forgot("ghost@example.com")
check("forgot password is silent for an unknown address", len(mailer.SENT) == n)
accounts.forgot("cust@example.com")
reset_token = link("reset")
new_token = accounts.reset(reset_token, "brand new pass 77")
check("the reset link sets a new password and signs in", accounts.who(new_token) == "cust@example.com")
refuses("a reset link works once", lambda: accounts.reset(reset_token, "another pass 9999"), "expired")
refuses("a reset ends every other sign-in", lambda: accounts.who(token), "sign in again")
refuses("the old password no longer works", lambda: accounts.sign_in("cust@example.com", "correct horse 42"), "not right")
accounts.register("cust@example.com", "attacker pass 123", "Mallory")
check("re-registering an existing address changes nothing", bool(accounts.sign_in("cust@example.com", "brand new pass 77"))
      and "already have" in mailer.SENT[-1]["subject"])
accounts.sign_out(new_token)
refuses("signing out ends the sign-in", lambda: accounts.who(new_token), "sign in again")
for i in range(accounts.MAX_FAILS):
    try: accounts.sign_in("cust@example.com", f"bad password {i}")
    except accounts.AccountError: pass
refuses("repeated wrong passwords lock the account for a while",
        lambda: accounts.sign_in("cust@example.com", "brand new pass 77"), "too many")
stored = sqlite3.connect(DB).execute("SELECT pw_hash FROM account_users").fetchone()[0]
check("only a salted hash of the password is stored", stored.startswith("scrypt$") and "brand new" not in stored)
check("no email ever contains a password", not any("brand new pass" in m["body"] or "correct horse" in m["body"] for m in mailer.SENT))

# settings: name and password changed from inside the account
accounts.register("set@example.com", "first settings pass 1", "Old Name")
accounts.verify(accounts._link("set@example.com", "verify").split("=")[-1])
here = accounts.sign_in("set@example.com", "first settings pass 1")
other = accounts.sign_in("set@example.com", "first settings pass 1")
check("the name can be changed", accounts.rename("set@example.com", "  New   Name ") == "New Name"
      and accounts.profile("set@example.com")["name"] == "New Name")
refuses("an empty name is refused", lambda: accounts.rename("set@example.com", " "), "name")
refuses("changing the password needs the current one",
        lambda: accounts.change_password("set@example.com", here, "wrong guess 123", "second settings pass 2"), "current password")
refuses("the new password must be different",
        lambda: accounts.change_password("set@example.com", here, "first settings pass 1", "first settings pass 1"), "different")
refuses("a weak new password is refused",
        lambda: accounts.change_password("set@example.com", here, "first settings pass 1", "short"), "at least")
accounts.change_password("set@example.com", here, "first settings pass 1", "second settings pass 2")
check("this device stays signed in after a password change", accounts.who(here) == "set@example.com")
refuses("other devices are signed out by a password change", lambda: accounts.who(other), "sign in again")
refuses("the old password no longer works", lambda: accounts.sign_in("set@example.com", "first settings pass 1"), "")
check("the new password works", bool(accounts.sign_in("set@example.com", "second settings pass 2")))
check("the customer is told by email that the password changed",
      any(m["to"] == "set@example.com" and "password was changed" in m["subject"] for m in mailer.SENT))
check("a customer with no orders has an empty history", accounts.orders("set@example.com") == [])

# two-step sign-in
accounts.register("two@example.com", "two step password 1", "Two")
accounts.verify(accounts._link("two@example.com", "verify").split("=")[-1])
check("two-step is off to begin with", accounts.totp_state("two@example.com") is False)
setup = accounts.totp_begin("two@example.com")
check("setting up gives a key for the authenticator app", len(setup["secret"]) == 32 and setup["uri"].startswith("otpauth://totp/Hostral:"))
check("it is not on until a code proves the app works", bool(accounts.sign_in("two@example.com", "two step password 1")))
refuses("a wrong code does not switch it on", lambda: accounts.totp_confirm("two@example.com", "000000"), "not right")
good = lambda: accounts._totp_at(setup["secret"], int(time.time() // 30))
accounts.totp_confirm("two@example.com", good())
check("the right code switches it on", accounts.totp_state("two@example.com") is True)
check("the customer is told by email", any("Two-step sign-in is now on" in m["subject"] for m in mailer.SENT))
try:
    accounts.sign_in("two@example.com", "two step password 1"); check("the password alone no longer signs in", False)
except accounts.CodeNeeded:
    check("the password alone no longer signs in", True)
try:
    accounts.sign_in("two@example.com", "two step password 1", "123456"); check("a wrong code is refused", False)
except accounts.CodeNeeded:
    check("a wrong code is refused", True)
refuses("a wrong password is still just a wrong password", lambda: accounts.sign_in("two@example.com", "nope nope nope", good()), "not right")
check("password and code together sign in", bool(accounts.sign_in("two@example.com", "two step password 1", good())))
refuses("switching it off needs the password", lambda: accounts.totp_off("two@example.com", "wrong"), "password")
accounts.totp_off("two@example.com", "two step password 1")
check("switched off, the password is enough again", bool(accounts.sign_in("two@example.com", "two step password 1")))
refuses("support cannot switch off what is not on", lambda: accounts.totp_staff_off("two@example.com", "Sam"), "does not have")
setup = accounts.totp_begin("two@example.com"); accounts.totp_confirm("two@example.com", accounts._totp_at(setup["secret"], int(time.time() // 30)))
held = accounts.sign_in("two@example.com", "two step password 1", accounts._totp_at(setup["secret"], int(time.time() // 30)))
mailer.SENT.clear()
accounts.totp_staff_off("Two@Example.com ", "Sam")
check("support can switch it off for a lost phone", accounts.totp_state("two@example.com") is False)
check("the customer is emailed when support does that", any("switched off" in m["subject"] and "did not ask" in m["body"] for m in mailer.SENT))
check("and the password is enough again", bool(accounts.sign_in("two@example.com", "two step password 1")))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
