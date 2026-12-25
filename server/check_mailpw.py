"""Prove the webmail password change on a real mailbox, without showing a password.

  python3 check_mailpw.py support@hostral.com.au /root/support-mailbox-password.txt

Reads the current password from the file, asks the live service to change it to
a fresh random one, and puts the new one in the same file. The new password is
written beside the file first, so it cannot be lost if this stops half way.
Prints only what happened.
"""
import os, secrets, string, sys, urllib.error, urllib.parse, urllib.request

address, path = sys.argv[1], sys.argv[2]
key = ""
for line in open("/etc/hostral.env"):
    if line.startswith("HOSTRAL_WEBMAIL_KEY="):
        key = line.split("=", 1)[1].strip()
if not key:
    sys.exit("no webmail key on this server: run install-webmail.sh first")
current = open(path).read().strip().splitlines()[-1].strip()
new = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(20)) + secrets.choice("#*+-") + secrets.choice("23456789")
fd = os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, (new + "\n").encode()); os.close(fd)
data = urllib.parse.urlencode({"user": address, "curpass": current, "newpass": new}).encode()
try:
    with urllib.request.urlopen(urllib.request.Request("https://api.hostral.com.au/webmail/password/" + key, data=data), timeout=120) as r:
        code, text = r.status, r.read().decode()[:200]
except urllib.error.HTTPError as e:
    code, text = e.code, e.read().decode()[:200]
if code == 200 and text.strip() == "ok":
    os.replace(path + ".new", path)
    print("changed: the mail service accepts the new password, and", path, "now holds it")
else:
    print("not changed (%s): %s" % (code, text))
    print("the password that was tried is in", path + ".new", "in case the change took effect late")
