"""
Hostral Drive: the shopfront over the storage.

A Backblaze bucket and an application key are useless to a dentist. What a
customer buys is a drive they sign into with their email address and open in
a browser, on a phone, or as a folder on the desktop. That is what this
module creates.

The architecture is deliberately the simple one:

    one Nextcloud instance
      primary storage -> one Backblaze B2 bucket (S3 compatible)
      one user per customer, with a quota

Nextcloud keeps customers apart and enforces the quota, so there is no
per-customer bucket to create, meter or clean up. b2.py still exists for
customers who want raw object storage, which is a different product.

Everything here goes through Nextcloud's OCS provisioning API: Basic auth
with an admin account, an OCS-APIRequest header on every call, and a
statuscode inside the body that matters more than the HTTP status - a
failed call still comes back 200.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import string
from dataclasses import dataclass
from typing import Any

import requests

log = logging.getLogger("drive")

TIMEOUT = 30

# OCS returns 200 whatever happens; the real result is in meta.statuscode.
OK = 100
USER_EXISTS = 102
INVALID_INPUT = 101


class DriveError(RuntimeError):
    def __init__(self, action: str, code: int | str, message: str):
        self.action, self.code, self.message = action, code, message
        super().__init__(f"{action}: {code}: {message}")


# What each status code actually means, so a failure reads like a sentence
# rather than a number. From Nextcloud's provisioning API documentation.
MEANINGS = {
    101: "invalid input data",
    102: "that user already exists",
    103: "cannot create sub-admins for the admin group",
    104: "group does not exist",
    105: "insufficient privileges for that group",
    106: "no group specified",
    107: "the server rejected the request",
    108: "an email address is required so the password link can be sent",
    109: "the invitation email could not be sent",
    110: "an email address was required and not provided",
    111: "could not create the user id",
    997: "not authorised - check the admin credentials",
}


@dataclass
class Drive:
    base_url: str          # https://drive.hostral.com.au
    admin_user: str
    admin_pass: str
    dry_run: bool = False

    @classmethod
    def from_env(cls) -> "Drive":
        base = os.environ.get("DRIVE_URL", "").rstrip("/")
        user = os.environ.get("DRIVE_ADMIN_USER", "")
        pw = os.environ.get("DRIVE_ADMIN_PASS", "")
        dry = os.environ.get("DRIVE_DRY_RUN", "").lower() in ("1", "true", "yes")
        if not dry and not (base and user and pw):
            raise DriveError("config", "NO_CREDENTIALS",
                             "set DRIVE_URL, DRIVE_ADMIN_USER and DRIVE_ADMIN_PASS, "
                             "or DRIVE_DRY_RUN=1 to run without them")
        if base and not base.startswith("https://") and "localhost" not in base:
            raise DriveError("config", "INSECURE",
                             "DRIVE_URL must be https; the admin password travels on every call")
        return cls(base_url=base, admin_user=user, admin_pass=pw, dry_run=dry)

    # -- the one place a request leaves -----------------------------------

    def call(self, method: str, path: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.dry_run:
            log.info("dry run: %s %s %s", method, path, _redact(data or {}))
            return _pretend(method, path, data or {})

        reply = requests.request(
            method,
            f"{self.base_url}/ocs/v1.php/cloud/{path}",
            data=data or {},
            auth=(self.admin_user, self.admin_pass),
            headers={
                "OCS-APIRequest": "true",       # without this every call is refused
                "Accept": "application/json",
            },
            timeout=TIMEOUT,
        )
        if reply.status_code == 401:
            raise DriveError(path, 997, MEANINGS[997])
        if reply.status_code >= 500:
            raise DriveError(path, f"HTTP_{reply.status_code}", "the drive server is not answering")

        try:
            body = reply.json()["ocs"]
        except (ValueError, KeyError) as exc:
            raise DriveError(path, "BAD_REPLY", f"not an OCS response: {reply.text[:200]}") from exc

        code = int(body.get("meta", {}).get("statuscode", -1))
        if code != OK:
            raise DriveError(path, code,
                             MEANINGS.get(code) or body.get("meta", {}).get("message") or "refused")
        return body.get("data") or {}

    # -- customers ---------------------------------------------------------

    def create_customer(self, email: str, quota_gb: int, display_name: str | None = None
                        ) -> dict[str, Any]:
        """Make a drive for one customer. Returns the sign-in details.

        The customer receives Nextcloud's own invitation email with a link
        to set a password. That needs outgoing mail configured on the drive
        server, which install-drive.sh asks for.
        """
        userid = user_id_for(email)
        try:
            # No password is sent. With an email and no password, Nextcloud
            # emails the customer its own link to choose one, so a password
            # never exists on this server, in a log, or on an order record.
            self.call("POST", "users", {
                "userid": userid,
                "password": "",
                "email": email,
                "displayname": display_name or email.split("@")[0],
                "quota": f"{quota_gb} GB",
            })
        except DriveError as exc:
            if exc.code == USER_EXISTS:
                # Idempotent: a retried order resizes instead of failing.
                log.info("drive for %s already exists, resizing instead", email)
                self.set_quota(userid, quota_gb)
                return {"login": userid, "url": self.base_url, "invited": False,
                        "existing": True, "quota_gb": quota_gb}
            raise
        return {"login": userid, "url": self.base_url, "invited": True,
                "existing": False, "quota_gb": quota_gb}

    # -- teams ---------------------------------------------------------------
    #
    # What a business buys is a team space: one shared folder of the size
    # they paid for, and a login for each of their people. The buyer is the
    # team's admin. Each person has their own password; nobody shares one.
    # The shared folder is a Nextcloud "team folder" (the groupfolders app),
    # whose quota is the purchased size, so adding people never adds space.

    PERSONAL_GB = 1     # a little private room each; the team folder is the product

    def _folders(self, method: str, path: str = "", data: dict[str, Any] | None = None) -> Any:
        """The team-folder app has its own address, outside the user API."""
        if self.dry_run:
            log.info("dry run: folders %s %s %s", method, path, data or {})
            return {"id": 4242} if method == "POST" and not path else {}
        reply = requests.request(
            method, f"{self.base_url}/index.php/apps/groupfolders/folders{path}",
            data=data or {}, auth=(self.admin_user, self.admin_pass),
            headers={"OCS-APIRequest": "true", "Accept": "application/json"}, timeout=TIMEOUT)
        if reply.status_code == 401:
            raise DriveError("folders" + path, 997, MEANINGS[997])
        if reply.status_code == 404:
            raise DriveError("folders" + path, "NO_TEAM_FOLDERS",
                             "team folders are not switched on in the drive (occ app:enable groupfolders)")
        if reply.status_code >= 400:
            raise DriveError("folders" + path, f"HTTP_{reply.status_code}", reply.text[:200])
        try:
            return (reply.json().get("ocs") or {}).get("data") or {}
        except ValueError as exc:
            raise DriveError("folders" + path, "BAD_REPLY", reply.text[:200]) from exc

    def _ensure_user(self, email: str, group: str, display_name: str | None = None) -> dict[str, Any]:
        """Give this person a login in the team. Someone who already has a
        drive login (they belong to another team too) is simply added."""
        userid = user_id_for(email)
        try:
            self.call("POST", "users", {
                "userid": userid, "password": "", "email": email,
                "displayname": display_name or email.split("@")[0],
                "quota": f"{self.PERSONAL_GB} GB", "groups[]": group,
            })
            return {"login": userid, "email": email, "invited": True}
        except DriveError as exc:
            if exc.code != USER_EXISTS:
                raise
        self.call("POST", f"users/{userid}/groups", {"groupid": group})
        return {"login": userid, "email": email, "invited": False}

    def create_team(self, team_id: str, name: str, admin_email: str, quota_gb: int) -> dict[str, Any]:
        """Make the team, its shared folder and its admin. Safe to run again."""
        group = "team-" + re.sub(r"[^a-z0-9]", "", team_id.lower())[:24]
        try:
            self.call("POST", "groups", {"groupid": group})
        except DriveError as exc:
            if exc.code != 102:                      # 102: the group is already there
                raise
        label = re.sub(r"[^A-Za-z0-9 ._-]", "", name).strip()[:60] or "Team files"
        folder = self._folders("POST", "", {"mountpoint": label})
        folder_id = int(folder.get("id") if isinstance(folder, dict) else folder)
        self._folders("POST", f"/{folder_id}/groups", {"group": group})
        self._folders("POST", f"/{folder_id}/groups/{group}", {"permissions": 31})   # read, write, share, delete
        self._folders("POST", f"/{folder_id}/quota", {"quota": quota_gb * 1024 ** 3})
        admin = self._ensure_user(admin_email, group, name)
        self.call("POST", f"users/{admin['login']}/subadmins", {"groupid": group})
        return {"group": group, "folder_id": folder_id, "folder": label, "url": self.base_url,
                "admin": admin["login"], "quota_gb": quota_gb, "invited": admin["invited"]}

    def team_members(self, group: str) -> list[str]:
        data = self.call("GET", f"groups/{group}")
        return sorted(data.get("users") or [])

    def add_member(self, group: str, email: str) -> dict[str, Any]:
        return self._ensure_user(email, group)

    def remove_member(self, group: str, userid: str) -> None:
        """Take someone out of the team. Their login is switched off; what
        they put in the team folder stays with the team. Nothing is deleted."""
        self.call("DELETE", f"users/{userid}/groups", {"groupid": group})
        self.call("PUT", f"users/{userid}/disable")

    def resize_team(self, folder_id: int, quota_gb: int) -> None:
        self._folders("POST", f"/{folder_id}/quota", {"quota": quota_gb * 1024 ** 3})

    def team_used_gb(self, folder_id: int) -> float:
        data = self._folders("GET", f"/{folder_id}")
        size = int((data or {}).get("size") or 0) if isinstance(data, dict) else 0
        return round(size / 1024 ** 3, 2)

    def suspend_team(self, group: str) -> list[str]:
        """Non-payment: every login in the team is switched off, files kept."""
        off = []
        for userid in self.team_members(group):
            self.call("PUT", f"users/{userid}/disable"); off.append(userid)
        return off

    def restore_team(self, group: str) -> list[str]:
        on = []
        for userid in self.team_members(group):
            self.call("PUT", f"users/{userid}/enable"); on.append(userid)
        return on

    def resend_invite(self, userid: str) -> None:
        """Send the set-your-password email again."""
        self.call("POST", f"users/{userid}/welcome")

    def set_quota(self, userid: str, quota_gb: int) -> None:
        """Resize. Nextcloud accepts a human string, not bytes."""
        self.call("PUT", f"users/{userid}", {"key": "quota", "value": f"{quota_gb} GB"})

    def suspend(self, userid: str) -> None:
        """They cannot sign in; the files stay. This is what non-payment does."""
        self.call("PUT", f"users/{userid}/disable")

    def restore(self, userid: str) -> None:
        self.call("PUT", f"users/{userid}/enable")

    def delete(self, userid: str) -> None:
        """Irreversible: Nextcloud removes the user and their files. Never
        wire this to automatic cancellation."""
        self.call("DELETE", f"users/{userid}")

    def usage(self, userid: str) -> dict[str, Any]:
        d = self.call("GET", f"users/{userid}")
        q = d.get("quota") or {}
        used = int(q.get("used") or 0)
        total = int(q.get("quota") or 0)
        return {
            "login": userid,
            "enabled": bool(d.get("enabled", True)),
            "used_gb": round(used / 1024 ** 3, 2),
            "quota_gb": round(total / 1024 ** 3, 2) if total > 0 else None,
            "percent": round(used / total * 100, 1) if total > 0 else None,
        }


# ---------------------------------------------------------------- helpers

def user_id_for(email: str) -> str:
    """A stable login derived from the email address.

    Nextcloud user ids are case sensitive and cannot hold every character an
    address can, so the address is normalised rather than used raw. The same
    address always gives the same id, which is what makes create_customer
    safe to retry.
    """
    address = str(email or "").strip().lower()
    if "@" not in address:
        raise DriveError("user_id", "BAD_EMAIL", f"{email!r} is not an email address")
    cleaned = re.sub(r"[^a-z0-9._@-]", "-", address)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    if not cleaned or len(cleaned) > 64:
        raise DriveError("user_id", "BAD_EMAIL", f"{email!r} does not make a usable login")
    return cleaned


def new_password(length: int = 20) -> str:
    """Long and random. The customer changes it or keeps it in a manager;
    either way nobody here has to think about password rules."""
    alphabet = string.ascii_letters + string.digits + "!@#%^&*-_=+"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        # Nextcloud's default policy wants a mix; generate until it has one
        # rather than hand the customer a password the server will reject.
        if (any(c.islower() for c in pw) and any(c.isupper() for c in pw)
                and any(c.isdigit() for c in pw)):
            return pw


def _redact(data: dict[str, Any]) -> dict[str, Any]:
    safe = dict(data)
    if safe.get("password"):
        safe["password"] = "***"
    return safe


_PRETEND_GROUPS: dict[str, set[str]] = {}
_PRETEND_USERS: set[str] = set()


def _pretend(method: str, path: str, data: dict[str, Any]) -> dict[str, Any]:
    """Replies shaped like Nextcloud's, for running the pipeline before the
    drive server exists. Team membership is remembered so the tests see what
    the real server would show."""
    if method == "POST" and path == "users":
        if str(data.get("email", "")).startswith("taken@") or data.get("userid") in _PRETEND_USERS:
            raise DriveError(path, USER_EXISTS, MEANINGS[USER_EXISTS])
        _PRETEND_USERS.add(str(data.get("userid")))
        if data.get("groups[]"):
            _PRETEND_GROUPS.setdefault(str(data["groups[]"]), set()).add(str(data.get("userid")))
        return {}
    if method == "POST" and path == "groups":
        if data.get("groupid") in _PRETEND_GROUPS:
            raise DriveError(path, 102, "group already exists")
        _PRETEND_GROUPS[str(data.get("groupid"))] = set()
        return {}
    m = re.fullmatch(r"users/([^/]+)/groups", path)
    if m and method == "POST":
        _PRETEND_GROUPS.setdefault(str(data.get("groupid")), set()).add(m.group(1)); return {}
    if m and method == "DELETE":
        _PRETEND_GROUPS.get(str(data.get("groupid")), set()).discard(m.group(1)); return {}
    if method == "GET" and path.startswith("groups/"):
        return {"users": sorted(_PRETEND_GROUPS.get(path.split("/", 1)[1], set()))}
    if method == "GET" and path.startswith("users/"):
        return {"enabled": True, "id": path.split("/", 1)[1],
                "quota": {"used": 2 * 1024 ** 3, "quota": 500 * 1024 ** 3}}
    return {}
