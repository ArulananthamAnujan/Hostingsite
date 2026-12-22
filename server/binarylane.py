"""Virtual servers, built in Australia through BinaryLane's API.

    BINARYLANE_API_TOKEN   made in BinaryLane's panel under Developer API
    BINARYLANE_SIZE        the size slug sold as the self-managed VPS
    BINARYLANE_REGION      syd by default
    BINARYLANE_DRY_RUN=1   pretend, for tests and for running before the account exists

A server is created the moment its order is paid. Non-payment powers it off;
paying powers it back on. Nothing here ever deletes a server: that is a
person's decision, made in BinaryLane's panel.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any

import requests

log = logging.getLogger("binarylane")
API = "https://api.binarylane.com.au/v2"
TIMEOUT = 40

# What the customer may pick, and the image it becomes.
IMAGES = {"ubuntu": "ubuntu-24.04", "debian": "debian-12", "almalinux": "almalinux-9"}


class ServerError(RuntimeError):
    def __init__(self, code: Any, message: str):
        self.code, self.message = code, message
        super().__init__(f"binarylane: {code} {message}")


def hostname_ok(name: str) -> bool:
    return bool(re.fullmatch(r"(?=.{3,63}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*", name or ""))


@dataclass
class BinaryLane:
    token: str
    size: str
    region: str = "syd"
    dry_run: bool = False

    @classmethod
    def configured(cls) -> bool:
        return bool(os.environ.get("BINARYLANE_DRY_RUN") == "1"
                    or (os.environ.get("BINARYLANE_API_TOKEN") and os.environ.get("BINARYLANE_SIZE")))

    @classmethod
    def from_env(cls) -> "BinaryLane":
        dry = os.environ.get("BINARYLANE_DRY_RUN") == "1"
        token = os.environ.get("BINARYLANE_API_TOKEN", "").strip()
        size = os.environ.get("BINARYLANE_SIZE", "").strip()
        if not dry and not (token and size):
            raise ServerError("NOT_CONFIGURED", "BINARYLANE_API_TOKEN and BINARYLANE_SIZE must be set")
        return cls(token=token, size=size or "dry-size",
                   region=os.environ.get("BINARYLANE_REGION", "syd").strip() or "syd", dry_run=dry)

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.dry_run:
            log.info("dry run: %s %s %s", method, path, {k: v for k, v in (body or {}).items() if k != "password"})
            if method == "POST" and path == "/servers":
                return {"server": {"id": 900001, "status": "new", "networks": {"v4": [{"ip_address": "203.0.113.10"}]}}}
            return {"action": {"id": 1, "status": "in-progress"}}
        try:
            reply = requests.request(method, API + path, json=body, timeout=TIMEOUT,
                                     headers={"Authorization": f"Bearer {self.token}"})
        except requests.RequestException as exc:
            raise ServerError("NETWORK", str(exc)) from exc
        if reply.status_code >= 400:
            raise ServerError(f"HTTP_{reply.status_code}", reply.text[:300])
        try:
            return reply.json() if reply.text else {}
        except ValueError as exc:
            raise ServerError("BAD_REPLY", reply.text[:200]) from exc

    def create_server(self, hostname: str, os_name: str, password: str) -> dict[str, Any]:
        if os_name not in IMAGES:
            raise ServerError("BAD_OS", f"choose one of {', '.join(IMAGES)}")
        if not hostname_ok(hostname):
            raise ServerError("BAD_NAME", "the server name may use letters, numbers, hyphens and dots")
        server = self._call("POST", "/servers", {
            "name": hostname, "size": self.size, "image": IMAGES[os_name], "region": self.region,
            "password": password, "backups": False,
        }).get("server") or {}
        if not server.get("id"):
            raise ServerError("NO_SERVER", "the server was not created")
        v4 = ((server.get("networks") or {}).get("v4") or [{}])
        return {"server_id": server["id"], "ip": v4[0].get("ip_address"), "hostname": hostname,
                "os": os_name, "region": self.region}

    def power_off(self, server_id: Any) -> None:
        """Non-payment. A clean shutdown first would be kinder, but a server
        that ignores it would keep running unpaid; the disk is kept either way."""
        self._call("POST", f"/servers/{int(server_id)}/actions", {"type": "power_off"})

    def power_on(self, server_id: Any) -> None:
        self._call("POST", f"/servers/{int(server_id)}/actions", {"type": "power_on"})
