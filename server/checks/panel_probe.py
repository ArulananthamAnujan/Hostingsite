"""What a hosting account lets us do from our own pages. Read-only.

  cd /opt/hostral && set -a && . /etc/hostral.env && set +a && python3 /opt/src/server/checks/panel_probe.py ord_xxx 0

Asks the control panel which tools and limits the account has and prints a
short line for each. Changes nothing. Anything that looks like a password,
key or token is left out of the output.
"""
import json, os, re, sys
sys.path.insert(0, "/opt/hostral")
import orders, manage, sites
from synergy import Synergy

HIDE = re.compile(r"pass|secret|token|key|hash|session|auth", re.I)

def clean(v, depth=0):
    if isinstance(v, dict):
        return {k: ("(hidden)" if HIDE.search(str(k)) and not isinstance(x, (dict, list, int)) else clean(x, depth + 1)) for k, x in list(v.items())[:40]}
    if isinstance(v, list):
        return [clean(x, depth + 1) for x in v[:6]] + ([f"... {len(v)} in all"] if len(v) > 6 else [])
    return v

def show(name, value, limit=330):
    print(f"{name}: {json.dumps(clean(value), default=str)[:limit]}", flush=True)

oid, line = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "0")
email = str(orders.get_order(oid)["email"]).lower()
syn = Synergy.from_env()
panel = sites.Panel(manage.panel_link(email, oid, line, syn))
CALLS = [
    ("Features", "list_features", {}), ("Variables", "get_user_information", {}), ("Variables", "get_server_information", {}),
    ("StatsBar", "get_stats", {"display": "diskusage|bandwidthusage|sqldatabases|ftpaccounts|emailaccounts|addondomains|parkeddomains|subdomains|fileusage"}),
    ("ResourceUsage", "get_usages", {}), ("DomainInfo", "list_domains", {}),
    ("Mysql", "get_restrictions", {}), ("Mysql", "get_server_information", {}), ("Mysql", "list_databases", {}), ("Mysql", "list_users", {}),
    ("LangPHP", "php_get_installed_versions", {}), ("LangPHP", "php_get_vhost_versions", {}), ("LangPHP", "php_get_system_default_version", {}),
    ("Backup", "list_backups", {}), ("Ftp", "list_ftp", {"include_acct_types": "main|sub"}), ("Ftp", "get_port", {}), ("SSH", "get_port", {}),
    ("Mime", "list_redirects", {}), ("Email", "list_forwarders", {}), ("Email", "list_auto_responders", {}), ("BlockIP", "list_ips", {}), ("DirectoryPrivacy", "list_directories", {"dir": "public_html"}),
    ("WordPressInstanceManager", "get_instances", {}), ("DNS", "parse_zone", {}), ("Stats", "get_bandwidth", {}), ("Site", "get_site_quality_monitoring_app_token", {}),
]
only = sys.argv[3].split(",") if len(sys.argv) > 3 else None
for mod, fn, f in CALLS:
    if only and mod not in only:
        continue
    try:
        r = panel.uapi(mod, fn, **f)
        show(f"{mod}::{fn} status={r.get('status')}", r.get("data") if r.get("status") else (r.get("errors") or r.get("data")), 1500 if only else 330)
    except Exception as e:
        print(f"{mod}::{fn} ERROR {type(e).__name__} {str(e)[:120]}")
