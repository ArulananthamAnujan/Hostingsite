"""Second read-only look at a hosting account: switched-on features, limits,
and how the PHP, WordPress and backup add-ons answer. Changes nothing.

  python3 panel_probe2.py ord_xxx 0 [features|stats|php|soft|jet|get PATH]
"""
import json, os, re, sys, urllib.parse, urllib.request
sys.path.insert(0, "/opt/hostral")
import orders, manage, sites
from synergy import Synergy

oid, line, what = sys.argv[1], sys.argv[2], sys.argv[3]
email = str(orders.get_order(oid)["email"]).lower()
panel = sites.Panel(manage.panel_link(email, oid, line, Synergy.from_env()))
root = panel._root.replace("/execute/", "")

def get(path, data=None, headers=None):
    req = urllib.request.Request(root + path, data=urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data, headers=headers or {})
    try:
        with panel._open(req, timeout=60) as r:
            return r.status, r.headers.get("content-type", ""), r.geturl().replace(root, ""), r.read(3_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type", ""), path, e.read(200000).decode("utf-8", "replace")

if what == "features":
    d = panel.uapi("Features", "list_features")["data"]
    print("ON :", " ".join(sorted(k for k, v in d.items() if str(v) == "1")))
    print("OFF:", " ".join(sorted(k for k, v in d.items() if str(v) != "1")))
if what == "stats":
    for r in panel.uapi("StatsBar", "get_stats", display="diskusage|bandwidthusage|sqldatabases|ftpaccounts|emailaccounts|addondomains|parkeddomains|subdomains|fileusage|mysqlversion|phpversion|localip|sharedip|hostname|cachedmysqldiskusage")["data"]:
        print(r.get("id"), "|", r.get("item"), "| value", r.get("value", r.get("count")), r.get("units", ""), "| max", r.get("max"), "| maxed", r.get("is_maxed"))
    for r in panel.uapi("ResourceUsage", "get_usages")["data"]:
        print("USE", r.get("id"), r.get("usage"), "of", r.get("maximum"), r.get("formatter"))
if what == "get":
    st, ct, url, body = get(sys.argv[4])
    open("/root/probe.html", "w").write(body)
    print(st, ct, url, len(body), "title:", (re.search(r"<title>([^<]*)", body) or [0, ""])[1][:100])
    print("scripts:", re.findall(r'<script[^>]+src="([^"]+)"', body)[-12:])
    print("calls:", sorted(set(re.findall(r'["\']([^"\'<> ]*(?:json-api|execute/|\.live\.pl|\.live\.php|ajax|\.cgi)[^"\'<> ]*)["\']', body)))[:30])
if what == "soft":
    for q in ("act=home&api=json", "act=installations&api=json", "act=software&soft=26&api=json", "act=wordpress&api=json"):
        st, ct, url, body = get("/frontend/jupiter/softaculous/index.live.php?" + q)
        try:
            j = json.loads(body); keys = list(j.keys())
        except ValueError:
            j, keys = None, body[:160].replace("\n", " ")
        print(q, st, ct[:30], len(body), "keys:", str(keys)[:420])
        if j and "installations" in j: print("   installations:", json.dumps(j["installations"])[:300])
        if j and "settings" in j and q.startswith("act=software"): print("   settings:", json.dumps(j["settings"])[:900])
        if j and "software" in j: print("   software:", json.dumps(j["software"])[:300])
if what == "jet":
    for path in ("/frontend/jupiter/jetbackup5/index.html", "/frontend/jupiter/jetbackup/index.live.php", "/frontend/jupiter/jetbackup5/index.live.php", "/frontend/jupiter/backup/index.html", "/frontend/jupiter/backup_wizard/index.html", "/3rdparty/jetbackup5/index.html"):
        st, ct, url, body = get(path)
        print(path, st, ct[:24], len(body), (re.search(r"<title>([^<]*)", body) or [0, ""])[1].strip()[:80])
if what == "menu":
    st, ct, url, body = get("/frontend/jupiter/index.html")
    print(st, len(body))
    names = sorted(set(re.findall(r'href="([^"]*?/?frontend/jupiter/[^"]+|[a-z_0-9]+/[^" ]*?(?:html|php|pl|cgi)[^" ]*)"', body)))
    print("\n".join(n.replace("/frontend/jupiter/", "") for n in names)[:3500])
if what == "phpget":
    st, ct, url, body = get("/frontend/jupiter/lveversion/php_selector.live.pl?cgiaction=sendRequest",
                            {"command": "cloudlinux-selector", "method": "get", "params[interpreter]": "php"})
    open("/root/php.json", "w").write(body)
    print(st, ct, len(body)); 
    try:
        j = json.loads(body)
        print("keys:", list(j.keys()))
        print({k: v for k, v in j.items() if not isinstance(v, (list, dict))})
        for v in j.get("available_versions", []) or []:
            print("  version:", {k: x for k, x in v.items() if not isinstance(x, (list, dict))}, "extensions:", len(v.get("extensions", [])), "options:", len(v.get("options", [])))
        first = (j.get("available_versions") or [{}])[0]
        print("  sample option:", json.dumps((first.get("options") or [{}])[0])[:300])
        print("  option names:", [o.get("name") for o in first.get("options", [])][:60] if isinstance(first.get("options"), list) else str(first.get("options"))[:300])
    except ValueError:
        print(body[:600])
if what == "text":
    st, ct, url, body = get(sys.argv[4])
    body = re.sub(r"(?s)<(script|style|svg)[^>]*>.*?</\1>", " ", body)
    print(st, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))[int(sys.argv[5]) if len(sys.argv) > 5 else 0:][:3000])
if what == "uapi":
    f = dict(a.split("=", 1) for a in sys.argv[6:])
    print(json.dumps(panel.uapi(sys.argv[4], sys.argv[5], **f), default=str)[:3000])
