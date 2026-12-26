"""Nexora standalone server provisioning."""

import os
import re
import httpx
from fastapi import HTTPException
from .ptero_provider import PteroServer
from .catalog import configured_payload


class Provisioner:
    def __init__(self, manager, key):
        self.manager = manager
        self.node = int(os.getenv("PTERO_NODE_ID", "1"))
        self.owner = os.getenv("PTERO_OWNER", "").strip()

        self.http = httpx.Client(
            base_url=manager.url,
            headers={
                "Authorization": "Bearer " + key,
                "Accept": "application/json"
            },
            timeout=30,
            trust_env=False
        )

    def req(self, method, path, missing=False, **kw):
        try:
            r = self.http.request(
                method, "/api/application/" + path, **kw
            )

            if missing and r.status_code == 404:
                return None

            if not r.is_success:
                raise HTTPException(
                    502,
                    f"Application API: {method} {path}: HTTP {r.status_code}"
                )

            return r.json() if r.content else {}

        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "Application API недоступен")

    def pages(self, path):
        page = 1

        while True:
            d = self.req(
                "GET", path,
                params={"page": page, "per_page": 100}
            )

            yield from (x["attributes"] for x in d["data"])

            if page >= d.get("meta", {}).get(
                "pagination", {}
            ).get("total_pages", 1):
                break

            page += 1

    def capacity(self):
        node = self.req("GET", f"nodes/{self.node}")["attributes"]
        used = [s for s in self.pages("servers") if s["node"] == self.node]
        return {
            "free_ram": max(0, node["memory"] - sum(s["limits"]["memory"] for s in used)),
            "free_disk": max(0, node["disk"] - sum(s["limits"]["disk"] for s in used)),
            "free_ports": sum(not a["assigned"] for a in self.pages(f"nodes/{self.node}/allocations")),
        }

    def check_capacity(self, plan):
        r = self.capacity()
        if plan["ram"]*1024 > r["free_ram"] or plan["disk"]*1024 > r["free_disk"]:
            raise HTTPException(409, "Недостаточно RAM или диска на ноде")
        if not r["free_ports"]:
            raise HTTPException(409, "Нет свободных портов")
        return r

    def create(self, o, plan):
        external = "nexora-" + o["id"]

        existing = self.req(
            "GET", "servers/external/" + external,
            missing=True
        )

        if existing:
            return existing["attributes"]

        custom = configured_payload(o["version"])

        owner = next(
            (
                u for u in self.pages("users")
                if u["email"].lower() == self.owner.lower()
            ),
            None
        )

        if not owner:
            raise HTTPException(
                409, "Не найден владелец серверов PTERO_OWNER"
            )

        node = self.req(
            "GET", f"nodes/{self.node}"
        )["attributes"]

        used = [
            s for s in self.pages("servers")
            if s["node"] == self.node
        ]

        memory = plan["ram"] * 1024
        disk = plan["disk"] * 1024

        free_ram = node["memory"] - sum(
            s["limits"]["memory"] for s in used
        )

        free_disk = node["disk"] - sum(
            s["limits"]["disk"] for s in used
        )

        if memory > free_ram or disk > free_disk:
            raise HTTPException(
                409,
                f"Недостаточно ресурсов. "
                f"Свободно RAM: {free_ram} МБ, "
                f"диск: {free_disk} МБ. "
                f"Требуется RAM: {memory} МБ, "
                f"диск: {disk} МБ."
            )

        allocation = next(
            (
                a for a in self.pages(
                    f"nodes/{self.node}/allocations"
                )
                if not a["assigned"]
            ),
            None
        )

        if not allocation:
            raise HTTPException(409, "Нет свободных портов")

        payload = {
            "external_id": external,
            "name": o["name"],
            "user": owner["id"],
            "limits": {
                "memory": memory,
                "swap": 0,
                "disk": disk,
                "io": 500,
                "cpu": plan["cpu"] * 100
            },
            "feature_limits": {
                "databases": 0,
                "allocations": 1,
                "backups": 2
            },
            "allocation": {
                "default": allocation["id"]
            },
            "start_on_completion": False
        }

        payload.update(custom)

        return self.req(
            "POST", "servers", json=payload
        )["attributes"]

    def adapter(self, ident):
        if not re.fullmatch("[0-9a-f]{8}", ident):
            raise HTTPException(
                502, "Некорректный идентификатор сервера"
            )

        return PteroServer(self.manager, ident)