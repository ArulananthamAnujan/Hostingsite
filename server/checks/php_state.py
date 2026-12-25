"""Shows the raw PHP state of one hosting account (reads only)."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hostpanel                                  # noqa: E402
import orders as pipeline                         # noqa: E402
from synergy import Synergy                       # noqa: E402

order_id, line = sys.argv[1], int(sys.argv[2])
email = pipeline.get_order(order_id)["email"].lower()
panel, _ = hostpanel._open(email, order_id, line, Synergy.from_env())
raw = panel.php("get")
print({k: v for k, v in raw.items() if not isinstance(v, (list, dict))})
for v in raw.get("available_versions") or []:
    ext = v.get("extensions") or []
    print(v.get("version"), v.get("status"), {k: x for k, x in v.items() if k not in ("version", "status", "extensions", "options")},
          "ON:", ",".join(e["name"] for e in ext if e.get("state") == "enabled"), "| BUILT-IN:", len([e for e in ext if e.get("state") == "built-in"]))
cur = next((v for v in raw["available_versions"] if v["version"] == raw["selected_version"]), {})
print("states:", sorted({str(e.get("state")) for e in cur.get("extensions") or []}))
print("mysql ones:", [(e["name"], e["state"]) for e in cur.get("extensions") or [] if "mysql" in e["name"] or "pdo" in e["name"]])
o = cur.get("options") or {}
for n in ("max_execution_time", "max_input_vars", "display_errors", "upload_max_filesize"):
    print(n, json.dumps(o.get(n))[:300])
