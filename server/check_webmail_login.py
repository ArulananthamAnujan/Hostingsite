"""Sign in to Hostral Mail the way a browser does, with the sending mailbox's
stored details, and report how long the sign-in and one inbox listing take.
Prints page titles, times and a message count only."""
import http.cookiejar, os, re, time, urllib.parse, urllib.request, json
for line in open("/etc/hostral.env"):
    k, _, v = line.strip().partition("=")
    if k in ("HOSTRAL_SMTP_USER", "HOSTRAL_SMTP_PASS"): os.environ[k] = v.strip('"\'')
B = "https://webmail.hostral.com.au/"
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
page = op.open(B, timeout=30).read().decode("utf-8", "replace")
tok = re.search(r'name="_token" value="([^"]+)"', page).group(1)
t = time.time()
out = op.open(B + "?_task=login", urllib.parse.urlencode({"_token": tok, "_task": "login", "_action": "login", "_timezone": "Australia/Sydney",
      "_url": "", "_user": os.environ["HOSTRAL_SMTP_USER"], "_pass": os.environ["HOSTRAL_SMTP_PASS"]}).encode(), timeout=60).read().decode("utf-8", "replace")
print("sign-in %.2fs ->" % (time.time() - t), re.search(r"<title>([^<]*)", out).group(1))
rt = re.search(r'"request_token":"([^"]+)"', out)
for label, q in (("inbox list", "_action=list&_mbox=INBOX&_refresh=1"), ("inbox list again", "_action=list&_mbox=INBOX"), ("focused tab", "_action=search&_mbox=INBOX&_filter=" + urllib.parse.quote('NOT HEADER List-Unsubscribe ""'))):
    t = time.time()
    r = urllib.request.Request(B + "?_task=mail&_remote=1&" + q, headers={"X-Roundcube-Request": rt.group(1) if rt else "", "X-Requested-With": "XMLHttpRequest"})
    body = op.open(r, timeout=60).read().decode("utf-8", "replace")
    print("%s %.2fs, rows in reply: %d" % (label, time.time() - t, body.count("add_message_row")))

# What a new message starts with: formatting on, and a copy kept in Sent.
page = op.open(B + "?_task=mail&_action=compose&_mbox=INBOX", timeout=60).read().decode("utf-8", "replace")
html = re.search(r'name="_is_html"[^>]*value="(\d)"|value="(\d)"[^>]*name="_is_html"', page)
keep = re.search(r'<select[^>]*name="_store_target".*?</select>', page, re.S)
picked = re.search(r'<option[^>]*selected[^>]*>([^<]*)', keep.group(0)) if keep else None
print("new message: formatting", {"1": "on", "0": "OFF"}.get(next((g for g in (html.groups() if html else ()) if g), ""), "unknown"),
      "| copy kept in", picked.group(1) if picked else "NOTHING", "| our script", "yes" if "webmail.js?v=" in page else "NO")
