"""Makes one address on a real website, reads and sends mail with it in Hostral
Mail the way a person would, changes its password, and takes it away again.
Passwords are made here, kept in memory and never printed.

    python server/checks/mail_live.py <order> <line>
"""
import html
import http.cookiejar
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hosttools as T                             # noqa: E402
import mailpw                                     # noqa: E402
import orders as pipeline                         # noqa: E402
from synergy import Synergy                       # noqa: E402

WEB = os.environ.get("HOSTRAL_WEBMAIL_URL", "https://webmail.hostral.com.au/")
order_id, line = sys.argv[1], int(sys.argv[2])
at, syn = (pipeline.get_order(order_id)["email"].lower(), order_id, line), Synergy.from_env()
began = time.time()


def say(label, ok, extra=""):
    global began
    print(f"{'ok  ' if ok else 'FAIL'}  {label}  ({time.time() - began:.1f}s)  {extra}"[:400], flush=True)
    began = time.time()


class Person:
    """A browser, as far as the webmail can tell."""

    def __init__(self):
        self.open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())).open
        self.token = ""

    def get(self, query, data=None, ajax=False):
        req = urllib.request.Request(WEB + query, data=urllib.parse.urlencode(data).encode() if data is not None else None, headers={"User-Agent": "Mozilla/5.0 (Hostral check)"})
        if ajax:
            req.add_header("X-Requested-With", "XMLHttpRequest")
            req.add_header("X-Roundcube-Request", self.token)
        try:
            with self.open(req, timeout=60) as r:
                text = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:              # a refused sign-in answers with 401 and the form again
            text = exc.read().decode("utf-8", "replace")
        found = re.search(r'"request_token":"([^"]+)"', text)
        self.token = found[1] if found else self.token
        return text

    def sign_in(self, who, password):
        page = self.get("?_user=" + urllib.parse.quote(who))
        named = f'value="{who}"' in page
        token = re.search(r'name="_token" value="([^"]+)"', page)[1]
        page = self.get("?_task=login", {"_task": "login", "_action": "login", "_timezone": "Australia/Sydney", "_url": "", "_token": token, "_user": who, "_pass": password})
        return named, '"task":"mail"' in page, page


made = T.mail_view(*at, {}, syn)
name = made["domain"]
who, secret, second = f"hstest@{name}", "Hs-" + os.urandom(9).hex() + "!", "Hs-" + os.urandom(9).hex() + "?"
server = made["server"]
print("server", server, "| mailboxes before:", len(made["mailboxes"]))

try:
    with socket.create_connection((server, 993), 15) as raw, ssl.create_default_context().wrap_socket(raw, server_hostname=server) as s:
        say("the mail server's certificate is good on 993", True, s.version())
    with socket.create_connection((server, 465), 15) as raw, ssl.create_default_context().wrap_socket(raw, server_hostname=server) as s:
        say("and on 465", True, s.version())
except (OSError, ssl.SSLError) as exc:
    say("the mail server's certificate", False, exc)

T.mail_add(*at, {"address": "hstest", "password": secret}, syn)
say("an address is made", True, who)
try:
    folder = os.path.join(os.path.dirname(pipeline.DB_PATH), "webmail")
    print("      list:", open(os.path.join(folder, "domains.json")).read()[:300], "|", open(os.path.join(folder, "servers.txt")).read().strip())
    p = Person()
    named, inside, page = p.sign_in(who, secret)
    say("Hostral Mail opens it", named and inside, "" if inside else re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))[-200:])
    print("      folders:", re.findall(r'"(INBOX[^"]*)":\{"id":"[^"]*","name":"([^"]*)"[^}]*?"class":"([^"]*)"', page))
    began = time.time()
    p.get("?_task=mail&_action=list&_refresh=1&_remote=1&_mbox=INBOX", ajax=True)
    say("the list refreshes", True)
    page = p.get("?_task=mail&_action=compose&_to=" + urllib.parse.quote(who))
    ident, sender = re.search(r'name="_id" value="([^"]+)"', page), re.search(r'name="_from".*?<option value="(\d+)"', page, re.S)
    say("a new message opens", bool(ident and sender))
    page = p.get("?_task=mail&_unlock=0&_framed=1&_lang=en", {"_token": p.token, "_task": "mail", "_action": "send", "_id": ident[1], "_attachments": "", "_from": sender[1], "_to": who, "_cc": "", "_bcc": "",
                 "_replyto": "", "_followupto": "", "_subject": "hstest one", "_is_html": "0", "_message": "A line sent by the check.", "_store_target": "", "_draft_saveid": "", "_draft": "", "_framed": "1", "editorSelector": "plain"})
    sent = "sent_successfully" in page
    say("it is sent through the website's server", sent, "" if sent else html.unescape(re.sub(r"\s+", " ", page))[-300:])
    seen = False
    for _ in range(10):
        time.sleep(2)
        got = p.get("?_task=mail&_action=list&_refresh=1&_remote=1&_mbox=INBOX", ajax=True)
        if "hstest one" in got:
            seen = True
            break
    say("and arrives", seen)
    again = Person()
    say("a wrong password is refused", not again.sign_in(who, "not-the-password")[1])
    mailpw.change(who, secret, second, Synergy.from_env, home=T.mail_home)
    say("its password changes", True)
    say("the new one opens it", Person().sign_in(who, second)[1])
    say("the old one does not", not Person().sign_in(who, secret)[1])
finally:
    began = time.time()
    left = T.mail_remove(*at, {"address": who, "confirm": who}, syn)
    say("it is taken away again", all(m["address"] != who for m in left["mailboxes"]), json.dumps([m["address"] for m in left["mailboxes"]]))
