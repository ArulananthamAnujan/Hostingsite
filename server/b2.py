"""
Backblaze B2 tenant provisioning for SynapVex Hosting.

One bucket per customer, one application key scoped to that bucket, and a
usage meter so a quota you sold is a quota you can actually enforce.

B2 does not cap a bucket's size, so enforcement here means revoking write
access when a customer passes their quota. The key is replaced with a
read-only one: their existing backups stay readable, new ones stop.

Docs: https://www.backblaze.com/apidocs/
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Any

import requests

log = logging.getLogger("b2")

AUTH_URL = "https://api.backblazeb2.com/b2api/v4/b2_authorize_account"
TIMEOUT = 30

WRITE_CAPS = [
    "listBuckets",
    "listFiles",
    "readFiles",
    "shareFiles",
    "writeFiles",
    "deleteFiles",
    "readBucketEncryption",
    "readBucketRetentions",
    "writeFileRetentions",
]
READ_CAPS = ["listBuckets", "listFiles", "readFiles", "readBucketEncryption"]


class B2Error(RuntimeError):
    """A call to B2 failed in a way the caller has to deal with."""

    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass
class Tenant:
    """What provisioning hands back. Store all of it against the customer."""

    bucket_id: str
    bucket_name: str
    key_id: str
    application_key: str
    endpoint: str
    quota_gb: int


class B2Client:
    """Thin wrapper over the B2 native API with one retry on 5xx and 503."""

    def __init__(self, key_id: str | None = None, app_key: str | None = None):
        self.key_id = key_id or os.environ.get("B2_KEY_ID", "")
        self.app_key = app_key or os.environ.get("B2_APP_KEY", "")
        if not self.key_id or not self.app_key:
            raise B2Error("B2_KEY_ID and B2_APP_KEY must be set in the environment")
        self._auth: dict[str, Any] | None = None
        self._auth_at = 0.0

    # ---------- plumbing ----------

    def _authorize(self) -> dict[str, Any]:
        # Tokens are good for 24h; re-authorize hourly so a long-running
        # process never trips over an expired one.
        if self._auth and time.time() - self._auth_at < 3600:
            return self._auth
        r = requests.get(AUTH_URL, auth=(self.key_id, self.app_key), timeout=TIMEOUT)
        if r.status_code != 200:
            raise B2Error(f"authorize failed: {r.status_code} {r.text[:200]}", r.status_code)
        self._auth = r.json()
        self._auth_at = time.time()
        return self._auth

    def _call(self, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        auth = self._authorize()
        url = f"{auth['apiInfo']['storageApi']['apiUrl']}/b2api/v4/{name}"
        headers = {"Authorization": auth["authorizationToken"]}
        for attempt in (1, 2):
            r = requests.post(url, json=payload, headers=headers, timeout=TIMEOUT)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 401 and attempt == 1:
                self._auth = None  # token went stale; get a new one and retry
                auth = self._authorize()
                headers["Authorization"] = auth["authorizationToken"]
                continue
            if r.status_code in (429, 500, 502, 503) and attempt == 1:
                time.sleep(2)
                continue
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            raise B2Error(
                f"{name} failed: {body.get('message') or r.text[:200]}",
                r.status_code,
                body.get("code"),
            )
        raise B2Error(f"{name} failed after retry")

    @property
    def account_id(self) -> str:
        return self._authorize()["accountId"]

    @property
    def s3_endpoint(self) -> str:
        return self._authorize()["apiInfo"]["storageApi"]["s3ApiUrl"]

    # ---------- provisioning ----------

    def provision(self, customer_ref: str, quota_gb: int, object_lock: bool = True) -> Tenant:
        """Create a customer's bucket and a key that opens only that bucket.

        Idempotent: if the bucket already exists it is reused, so a retried
        webhook never leaves a customer with two buckets.
        """
        bucket_name = self.bucket_name_for(customer_ref)
        bucket = self.find_bucket(bucket_name)
        if bucket:
            log.info("bucket %s already exists, reusing", bucket_name)
        else:
            bucket = self._call(
                "b2_create_bucket",
                {
                    "accountId": self.account_id,
                    "bucketName": bucket_name,
                    "bucketType": "allPrivate",
                    "fileLockEnabled": object_lock,
                    "bucketInfo": {"customer": customer_ref, "quotaGb": str(quota_gb)},
                },
            )
        key = self.issue_key(bucket["bucketId"], bucket_name, WRITE_CAPS)
        return Tenant(
            bucket_id=bucket["bucketId"],
            bucket_name=bucket_name,
            key_id=key["applicationKeyId"],
            application_key=key["applicationKey"],
            endpoint=self.s3_endpoint,
            quota_gb=quota_gb,
        )

    @staticmethod
    def bucket_name_for(customer_ref: str) -> str:
        """B2 bucket names are global, 6-50 chars, lowercase alphanumeric and dashes."""
        clean = "".join(c if (c.isalnum() or c == "-") else "-" for c in customer_ref.lower())
        clean = clean.strip("-")[:30] or "customer"
        return f"synapvex-{clean}"

    def find_bucket(self, bucket_name: str) -> dict[str, Any] | None:
        res = self._call("b2_list_buckets", {"accountId": self.account_id, "bucketName": bucket_name})
        buckets = res.get("buckets") or []
        return buckets[0] if buckets else None

    def issue_key(self, bucket_id: str, label: str, caps: list[str]) -> dict[str, Any]:
        return self._call(
            "b2_create_key",
            {
                "accountId": self.account_id,
                "capabilities": caps,
                "keyName": f"{label}-{int(time.time())}"[:100],
                "bucketId": bucket_id,
            },
        )

    def revoke_key(self, key_id: str) -> None:
        try:
            self._call("b2_delete_key", {"applicationKeyId": key_id})
        except B2Error as e:
            if e.code != "bad_request":  # already gone
                raise

    # ---------- metering ----------

    def usage_bytes(self, bucket_id: str) -> int:
        """Sum the bucket's current file versions.

        B2 has no single 'how big is this bucket' call, so this pages through
        the file list. Fine up to tens of thousands of files; past that, run
        it on a schedule rather than on request.
        """
        total = 0
        start_name: str | None = None
        start_id: str | None = None
        while True:
            payload: dict[str, Any] = {"bucketId": bucket_id, "maxFileCount": 1000}
            if start_name:
                payload["startFileName"] = start_name
            if start_id:
                payload["startFileId"] = start_id
            res = self._call("b2_list_file_versions", payload)
            for f in res.get("files", []):
                total += int(f.get("contentLength") or 0)
            start_name = res.get("nextFileName")
            start_id = res.get("nextFileId")
            if not start_name:
                return total

    def enforce_quota(self, tenant: Tenant, grace: float = 1.0) -> dict[str, Any]:
        """Check usage against the sold quota and stop writes if it is over.

        Returns what happened, so the caller can invoice, email or alert.
        Replacing the key rather than deleting it keeps their data readable:
        a customer over quota can still restore, just not back up more.
        """
        used = self.usage_bytes(tenant.bucket_id)
        limit = int(tenant.quota_gb * 1024**3 * grace)
        over = used > limit
        result = {
            "bucket": tenant.bucket_name,
            "used_bytes": used,
            "used_gb": round(used / 1024**3, 2),
            "quota_gb": tenant.quota_gb,
            "percent": round(used / limit * 100, 1) if limit else 0,
            "over": over,
            "action": "none",
        }
        if over:
            self.revoke_key(tenant.key_id)
            new = self.issue_key(tenant.bucket_id, tenant.bucket_name + "-ro", READ_CAPS)
            result["action"] = "writes_stopped"
            result["new_key_id"] = new["applicationKeyId"]
            result["new_application_key"] = new["applicationKey"]
            log.warning("%s over quota: %.1f of %d GB", tenant.bucket_name, result["used_gb"], tenant.quota_gb)
        return result

    def restore_writes(self, tenant: Tenant, old_key_id: str | None = None) -> dict[str, Any]:
        """Give write access back, after an upgrade or a payment."""
        if old_key_id:
            self.revoke_key(old_key_id)
        key = self.issue_key(tenant.bucket_id, tenant.bucket_name, WRITE_CAPS)
        return {"key_id": key["applicationKeyId"], "application_key": key["applicationKey"]}

    def terminate(self, tenant: Tenant, delete_data: bool = False) -> dict[str, Any]:
        """Revoke the key. Deleting the bucket is deliberately opt-in.

        Never wire delete_data=True to an automatic cancellation. Keep the
        data through the retention window you promised, then remove it by
        hand or on a dated job.
        """
        self.revoke_key(tenant.key_id)
        if not delete_data:
            return {"action": "key_revoked", "bucket": tenant.bucket_name}
        self._call("b2_delete_bucket", {"accountId": self.account_id, "bucketId": tenant.bucket_id})
        return {"action": "bucket_deleted", "bucket": tenant.bucket_name}
