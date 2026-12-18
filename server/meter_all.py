"""
Nightly meter. Checks every active tenant against the quota they bought,
throttles writes on anyone over it, and prints a report you can mail to
yourself or pipe into a ticket.

    17 2 * * * /opt/synapvex/venv/bin/python /opt/synapvex/meter_all.py
"""

from __future__ import annotations

import logging
import sys

from b2 import B2Client, B2Error, Tenant
from app import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("meter")

WARN_AT = 85  # percent


def main() -> int:
    with db() as conn:
        rows = conn.execute("SELECT * FROM tenants WHERE state IN ('active','over_quota')").fetchall()
    if not rows:
        print("No active tenants.")
        return 0

    client = B2Client()
    warned, throttled, failed = [], [], []

    for row in rows:
        tenant = Tenant(
            bucket_id=row["bucket_id"],
            bucket_name=row["bucket_name"],
            key_id=row["key_id"],
            application_key="",
            endpoint=row["endpoint"],
            quota_gb=row["quota_gb"],
        )
        try:
            result = client.enforce_quota(tenant)
        except B2Error as e:
            failed.append((row["customer_ref"], str(e)))
            log.error("%s: %s", row["customer_ref"], e)
            continue

        print(
            f"{row['customer_ref']:<34} {result['used_gb']:>8.1f} GB "
            f"of {result['quota_gb']:>5} GB  {result['percent']:>5.1f}%"
        )

        if result["action"] == "writes_stopped":
            with db() as conn:
                conn.execute(
                    "UPDATE tenants SET key_id=?, state='over_quota' WHERE service_id=?",
                    (result["new_key_id"], row["service_id"]),
                )
            throttled.append(row["customer_ref"])
        elif result["percent"] >= WARN_AT and row["state"] == "active":
            warned.append((row["customer_ref"], result["percent"]))

    print()
    if warned:
        print("Approaching quota, worth an upgrade call:")
        for name, pct in warned:
            print(f"  {name} at {pct:.0f}%")
    if throttled:
        print("Writes stopped, over quota:")
        for name in throttled:
            print(f"  {name}")
    if failed:
        print("Could not be checked:")
        for name, err in failed:
            print(f"  {name}: {err}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
