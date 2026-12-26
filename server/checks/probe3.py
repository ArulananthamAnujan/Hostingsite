"""Four questions for one real hosting account. Everything made here is named
hstest and taken away again; sign-in links are never printed."""
import json
import os
import re
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hostpanel                                  # noqa: E402
import hosttools as T                             # noqa: E402
import manage                                     # noqa: E402
import orders as pipeline                         # noqa: E402
from synergy import Synergy                       # noqa: E402

order_id, line, todo = sys.argv[1], int(sys.argv[2]), sys.argv[3:] or ["mail", "box", "bin", "park"]
email = pipeline.get_order(order_id)["email"].lower()
at, syn = (email, order_id, line), Synergy.from_env()
panel, domain = hostpanel._open(*at, syn)
user = hostpanel._user(*at, syn)
hide = lambda t: re.sub(r"(session\"?[:=]\s*\"?)[^\"&, ]+", r"\1***", re.sub(r"/?cpsess\d+", "/cpsess***", t))       # noqa: E731


def show(name, value, cut=900):
    print(f"-- {name}: {hide(json.dumps(value, default=str))[:cut]}", flush=True)


if "mail" in todo:
    for fn in ("validate_current_dkims", "validate_current_spfs"):
        show(fn, panel.uapi("EmailAuth", fn, domain=domain), 1100)
    show("mxs", panel.uapi("Email", "list_mxs", domain=domain), 500)
    show("client settings", panel.uapi("Email", "get_client_settings", account="x@" + domain), 900)
if "box" in todo:
    pw = "Hs-" + os.urandom(9).hex()
    show("make", panel.uapi("Email", "add_pop", email="hstest1", domain=domain, password=pw, quota="0"), 300)
    r = panel.uapi("Session", "create_webmail_session_for_mail_user", login="hstest1", domain=domain, remote_address=socket.gethostbyname("api.hostral.com.au"))
    show("session", {k: (v if k in ("status", "errors") else (sorted(v) if isinstance(v, dict) else v)) for k, v in r.items() if k in ("status", "errors", "data", "messages")})
    d = r.get("data") or {}
    host = d.get("hostname") or panel._host.split(":")[0]
    show("client settings", panel.uapi("Email", "get_client_settings", account="hstest1@" + domain), 900)
    if d.get("session"):
        import http.cookiejar
        import urllib.request
        for extra in ("", "&goto_uri=" + "%2F3rdparty%2Froundcube%2Findex.php"):
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            try:
                with op.open(f"https://{host}:2096{d['token']}/login?session={d['session']}{extra}", timeout=30) as p:
                    body = p.read(200000).decode("utf-8", "replace")
                    m = re.search(r"<title>(.*?)</title>", body, re.S)
                    print("   lands on", hide(p.geturl())[:200], "|", (m.group(1).strip() if m else "")[:80])
            except Exception as exc:                 # noqa: BLE001
                print("   did not open:", type(exc).__name__, str(exc)[:120])
    show("remove", panel.uapi("Email", "delete_pop", email="hstest1", domain=domain), 200)
if "bin" in todo:
    hostpanel.file_write(*at, {"folder": "public_html/test-copy", "name": "hstest-bin.txt", "content": "keep me"}, syn)
    hostpanel.file_bin(*at, "public_html/test-copy/hstest-bin.txt", syn)
    r = panel.uapi("Fileman", "list_files", dir=".trash", show_hidden="1")
    rows = r.get("data") or []
    print("   in the bin:", [f.get("file") for f in rows][:30])
    show("a row", next((f for f in rows if "hstest-bin" in str(f.get("file"))), None), 700)
    show("the notes file", (panel.uapi("Fileman", "get_file_content", dir="", file=".trash_restore").get("data") or {}).get("content", "")[-400:], 500)
    for src in ("/home/%s/.trash/hstest-bin.txt" % user, "hstest-bin.txt"):
        try:
            out = panel.api2(user, "Fileman", "fileop", op="restorefile", sourcefiles=src, doubledecode="0")
            show("restorefile " + src.replace(user, "USER"), out, 300)
        except manage.ManageError as exc:
            print("   refused:", exc)
        back = [f["name"] for f in hostpanel.files_list(*at, "public_html/test-copy", syn)["files"] if "hstest" in f["name"]]
        print("   back:", back)
        if back:
            hostpanel.file_bin(*at, "public_html/test-copy/hstest-bin.txt", syn)
            break
if "park" in todo:
    name = "hstest-park.hostral.com.au"
    ip = str((T._domains(panel).get("main_domain") or {}).get("ip"))
    syn.call("addDNSRecord", domainName="hostral.com.au", recordName=name, recordType="A", recordContent=ip, recordTTL=300, recordPrio=0)
    time.sleep(20)
    print("   it points to:", T._public(name))
    try:
        show("park", panel.api2(user, "Park", "park", domain=name), 400)
        d = T._domains(panel)
        show("parked now", d.get("parked_domains"))
        pw = "Hs-" + os.urandom(9).hex()
        show("mailbox at it", panel.uapi("Email", "add_pop", email="hstest1", domain=name, password=pw, quota="0"), 300)
        show("listed", [b.get("email") for b in panel.uapi("Email", "list_pops_with_disk").get("data") or []])
        show("mxs", panel.uapi("Email", "list_mxs", domain=name), 400)
        show("remove mailbox", panel.uapi("Email", "delete_pop", email="hstest1", domain=name), 200)
        show("a part of it", panel.uapi("SubDomain", "addsubdomain", domain="hsteste", rootdomain=name, dir="public_html/hstest1"), 300)
        show("parts now", [a.get("domain") for a in T._domains(panel).get("sub_domains") or []], 300)
        show("remove the part", panel.api2(user, "SubDomain", "delsubdomain", domain="hsteste." + name), 300)
        show("unpark", panel.api2(user, "Park", "unpark", domain=name), 300)
        show("parked now", T._domains(panel).get("parked_domains"))
    except manage.ManageError as exc:
        print("   refused:", exc)
    for r in manage._records(syn.call("listDNSZone", domainName="hostral.com.au")):
        if str(r["name"]).lower().rstrip(".") == name:
            syn.call("deleteDNSRecord", domainName="hostral.com.au", recordID=str(r["id"]))
            print("   test record removed")
