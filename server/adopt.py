"""Put a domain the business already holds with the supplier into a customer's
Hostral account, so they can manage it from their dashboard.

    python3 adopt.py someone@example.com example.com.au

Nothing is bought, charged or changed at the supplier: this only records that
the domain belongs to that customer. Running it twice does nothing the second
time.
"""
from __future__ import annotations

import json
import secrets
import sys

import orders


def adopt(email: str, domain: str) -> str:
    email, domain = email.strip().lower(), orders._clean_domain(domain)
    with orders.db() as conn:
        for row in conn.execute("SELECT id, lines_json FROM orders WHERE lower(email) = ? AND state = 'active'", (email,)):
            if any(l.get("type") == "domain" and l.get("domain") == domain for l in json.loads(row["lines_json"])):
                return row["id"]
        order_id = "ord_" + secrets.token_hex(8)
        line = {"type": "domain", "name": domain, "domain": domain, "years": 1, "price": 0, "cost": 0,
                "cycle": "annual", "state": "done", "adopted": True}
        result = [{"line": "0", "name": domain, "state": "done", "detail": {"adopted": True}}]
        conn.execute("""INSERT INTO orders (id, email, business, contact_json, lines_json, total_cents, cost_cents, state, result_json)
                        VALUES (?,?,?,?,?,0,0,'active',?)""",
                     (order_id, email, "", "{}", json.dumps([line]), json.dumps(result)))
    return order_id


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print("recorded as", adopt(sys.argv[1], sys.argv[2]))
