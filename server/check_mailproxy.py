"""Time a sign-in through the relay and straight to the mail platform.
Uses the sending mailbox's stored details; prints times and counts only."""
import imaplib, os, subprocess, time
for line in open("/etc/hostral.env"):
    k, _, v = line.strip().partition("=")
    if k in ("HOSTRAL_SMTP_USER", "HOSTRAL_SMTP_PASS"): os.environ[k] = v.strip('"\'')
u, p = os.environ["HOSTRAL_SMTP_USER"], os.environ["HOSTRAL_SMTP_PASS"]
bridge = subprocess.check_output(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", "hostral-mailrelay"]).decode().strip()
def go(make):
    t = time.time(); m = make(); m.login(u, p); a = time.time()
    m.select("INBOX", readonly=True); n = len(m.search(None, "ALL")[1][0].split())
    o = len(m.search(None, "HEADER", "List-Unsubscribe", '""')[1][0].split()); b = time.time()
    try: m.logout()
    except Exception: pass
    return "sign-in %.2fs, list %.2fs, %d messages, %d in Other" % (a - t, b - a, n, o)
print("direct      :", go(lambda: imaplib.IMAP4_SSL("ax.email", 993)))
for i in (1, 2, 3):
    print("relay try %d :" % i, go(lambda: imaplib.IMAP4(bridge, 1144)))
try:
    imaplib.IMAP4(bridge, 1144).login(u, "definitely-not-the-password"); print("WRONG PASSWORD ACCEPTED")
except imaplib.IMAP4.error:
    print("wrong password refused")
