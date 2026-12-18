"""Offline test of the provisioning service against a fake B2 API."""
import hashlib
import hmac
import json
import os
import tempfile

os.environ["B2_KEY_ID"] = "testkey"
os.environ["B2_APP_KEY"] = "testsecret"
os.environ["PROVISION_SECRET"] = "shared-secret"
os.environ["PROVISION_DB"] = tempfile.mkdtemp() + "/provision.db"

import b2 as b2mod  # noqa: E402

STORE = {"buckets": {}, "keys": {}, "files": {}}
COUNTER = {"n": 0}


class FakeResp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status
        self.headers = {"content-type": "application/json"}
        self.text = json.dumps(payload)

    def json(self):
        return self._p


def fake_get(url, auth=None, timeout=None, **kw):
    return FakeResp({
        "accountId": "acct123",
        "authorizationToken": "tok",
        "apiInfo": {"storageApi": {
            "apiUrl": "https://api.fake",
            "s3ApiUrl": "https://s3.ap-southeast-2.fake",
        }},
    })


def fake_post(url, json=None, headers=None, timeout=None, **kw):
    op = url.rsplit("/", 1)[-1]
    d = json or {}
    if op == "b2_list_buckets":
        name = d.get("bucketName")
        b = STORE["buckets"].get(name)
        return FakeResp({"buckets": [b] if b else []})
    if op == "b2_create_bucket":
        name = d["bucketName"]
        if name in STORE["buckets"]:
            return FakeResp({"code": "duplicate_bucket_name", "message": "exists"}, 400)
        b = {"bucketId": "bkt_" + str(len(STORE["buckets"])), "bucketName": name,
             "fileLockEnabled": d.get("fileLockEnabled")}
        STORE["buckets"][name] = b
        STORE["files"][b["bucketId"]] = []
        return FakeResp(b)
    if op == "b2_create_key":
        COUNTER["n"] += 1
        kid = "key_%d" % COUNTER["n"]
        STORE["keys"][kid] = {"bucketId": d.get("bucketId"), "capabilities": d["capabilities"]}
        return FakeResp({"applicationKeyId": kid, "applicationKey": "secret_" + kid,
                         "capabilities": d["capabilities"]})
    if op == "b2_delete_key":
        STORE["keys"].pop(d["applicationKeyId"], None)
        return FakeResp({"applicationKeyId": d["applicationKeyId"]})
    if op == "b2_list_file_versions":
        files = STORE["files"].get(d["bucketId"], [])
        return FakeResp({"files": files, "nextFileName": None, "nextFileId": None})
    if op == "b2_delete_bucket":
        for n, b in list(STORE["buckets"].items()):
            if b["bucketId"] == d["bucketId"]:
                del STORE["buckets"][n]
        return FakeResp({"bucketId": d["bucketId"]})
    return FakeResp({"code": "unknown", "message": op}, 400)


b2mod.requests.get = fake_get
b2mod.requests.post = fake_post

import app as appmod  # noqa: E402

client = appmod.app.test_client()


def call(path, payload, secret="shared-secret"):
    raw = json.dumps(payload).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post(path, data=raw, headers={"X-Signature": sig, "Content-Type": "application/json"})


def check(label, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + label + (" :: " + str(detail) if detail and not cond else ""))
    assert cond, label


# 1. unsigned request is refused
r = client.post("/provision", data=b"{}", headers={"X-Signature": "nope"})
check("unsigned request rejected", r.status_code == 401)

# 2. missing fields
r = call("/provision", {"service_id": "s1"})
check("missing fields rejected", r.status_code == 400)

# 3. provision
r = call("/provision", {"service_id": "s1", "customer_ref": "Hallam Smash Repairs", "quota_gb": 1000})
d = r.get_json()
check("provision created", r.status_code == 201 and d["status"] == "created", d)
check("bucket name sanitised", d["bucket"] == "synapvex-hallam-smash-repairs", d["bucket"])
check("application key returned once", d["application_key"].startswith("secret_"), d)
check("object lock on", STORE["buckets"][d["bucket"]]["fileLockEnabled"] is True)
bucket_id = STORE["buckets"][d["bucket"]]["bucketId"]
first_key = d["key_id"]

# 4. retry is idempotent
r = call("/provision", {"service_id": "s1", "customer_ref": "Hallam Smash Repairs", "quota_gb": 1000})
check("retry does not duplicate", r.get_json()["status"] == "exists" and len(STORE["buckets"]) == 1)

# 5. usage under quota
STORE["files"][bucket_id] = [{"contentLength": 200 * 1024**3}]
r = call("/usage", {"service_id": "s1"})
d = r.get_json()
check("usage reported", d["used_gb"] == 200.0 and d["over"] is False, d)
check("no action under quota", d["action"] == "none")

# 6. over quota stops writes
STORE["files"][bucket_id] = [{"contentLength": 1100 * 1024**3}]
r = call("/usage", {"service_id": "s1"})
d = r.get_json()
check("over quota detected", d["over"] is True and d["action"] == "writes_stopped", d)
check("old key revoked", first_key not in STORE["keys"])
new_key = d["new_key_id"]
check("replacement key is read-only", "writeFiles" not in STORE["keys"][new_key]["capabilities"])

# 7. upgrade restores writes
r = call("/resize", {"service_id": "s1", "quota_gb": 2000})
d = r.get_json()
check("upgrade restores writes", d.get("writes") == "restored", d)
check("new key can write", "writeFiles" in STORE["keys"][d["key_id"]]["capabilities"])
restored_key = d["key_id"]

# 8. suspend
r = call("/suspend", {"service_id": "s1"})
check("suspend revokes key", r.get_json()["status"] == "suspended" and restored_key not in STORE["keys"])

# 9. unsuspend
r = call("/unsuspend", {"service_id": "s1"})
d = r.get_json()
check("unsuspend issues a write key", d["status"] == "active" and "writeFiles" in STORE["keys"][d["key_id"]]["capabilities"])

# 10. terminate keeps data by default
r = call("/terminate", {"service_id": "s1"})
check("terminate keeps the bucket", r.get_json()["action"] == "key_revoked" and len(STORE["buckets"]) == 1)

# 11. explicit delete removes it
r = call("/terminate", {"service_id": "s1", "delete_data": True})
check("explicit delete removes the bucket", len(STORE["buckets"]) == 0)

# 12. unknown service
r = call("/usage", {"service_id": "nope"})
check("unknown service is 404", r.status_code == 404)

print("\nAll checks passed.")
