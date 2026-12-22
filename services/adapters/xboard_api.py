"""Remote Xboard / V2Board HTTP Admin API adapter (v1 & v2)."""

from __future__ import annotations

import threading
import time
from typing import Any, Optional

import httpx

from services.adapters.base import PanelAdapter

_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_TOKEN_LOCK = threading.Lock()
_TOKEN_TTL = 1800.0

_STRIP_SAVE_FIELDS = {
    "created_at",
    "updated_at",
    "available_status",
    "online",
    "last_check_at",
    "last_push_at",
    "cache_key",
    "is_online",
    "parent_name",
    "load_status",
    "type",
}


class XboardApiAdapter(PanelAdapter):
    def __init__(self, config: dict[str, Any], timeout: float = 20.0):
        self.base_url = str(config["base_url"]).rstrip("/")
        self.admin_path = str(config["admin_path"]).strip("/")
        self.api_version = str(config.get("api_version") or "v1").lower()
        self.auth_mode = str(config.get("auth_mode") or "login").lower()
        self.email = str(config.get("email") or "")
        self.password = str(config.get("password") or "")
        self.static_token = str(config.get("auth_token") or "")
        self.verify_ssl = bool(config.get("verify_ssl", True))
        self.timeout = timeout
        self._cache_key = f"{self.base_url}|{self.admin_path}|{self.email}"

    def _login(self, client: httpx.Client) -> str:
        url = f"{self.base_url}/api/v1/passport/auth/login"
        resp = client.post(url, json={"email": self.email, "password": self.password})
        if resp.status_code >= 400:
            raise RuntimeError(f"Panel login failed (HTTP {resp.status_code}): {resp.text[:200]}")
        data = resp.json()
        inner = data.get("data") if isinstance(data, dict) else None
        token = (inner or {}).get("auth_data") or (inner or {}).get("token")
        if not token:
            msg = data.get("message") if isinstance(data, dict) else "Missing auth_data"
            raise RuntimeError(f"Panel login failed: {msg}")
        with _TOKEN_LOCK:
            _TOKEN_CACHE[self._cache_key] = (str(token), time.monotonic() + _TOKEN_TTL)
        return str(token)

    def _get_token(self, client: httpx.Client, force_refresh: bool = False) -> str:
        if self.auth_mode == "token":
            return self.static_token
        if not force_refresh:
            with _TOKEN_LOCK:
                cached = _TOKEN_CACHE.get(self._cache_key)
                if cached and cached[1] > time.monotonic():
                    return cached[0]
        return self._login(client)

    def _api_request(
        self,
        method: str,
        path: str,
        json_body: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        with httpx.Client(timeout=self.timeout, verify=self.verify_ssl, follow_redirects=True) as client:
            token = self._get_token(client, force_refresh=False)
            headers = {"Authorization": token, "Accept": "application/json"}
            resp = client.request(method, url, headers=headers, json=json_body)
            if resp.status_code in (401, 403) and self.auth_mode == "login":
                token = self._get_token(client, force_refresh=True)
                headers["Authorization"] = token
                resp = client.request(method, url, headers=headers, json=json_body)

        if resp.status_code >= 400:
            try:
                body = resp.json()
                msg = body.get("message") or resp.text[:200]
            except Exception:
                msg = resp.text[:200]
            raise RuntimeError(f"Remote panel HTTP {resp.status_code}: {msg}")

        data = resp.json()
        if isinstance(data, dict) and data.get("status") == "fail":
            raise RuntimeError(f"Remote panel error: {data.get('message') or data}")
        return data

    def _fetch_raw_nodes(self) -> list[dict[str, Any]]:
        path = f"/api/{self.api_version}/{self.admin_path}/server/manage/getNodes"
        resp = self._api_request("GET", path)
        items = resp.get("data") if isinstance(resp, dict) else resp
        if not isinstance(items, list):
            raise RuntimeError("Unexpected getNodes response format from remote panel")
        return items

    @staticmethod
    def _normalize_node(raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": str(raw.get("type") or "").strip().lower(),
            "id": int(raw["id"]),
            "name": str(raw.get("name") or ""),
            "host": str(raw.get("host") or ""),
            "port": raw.get("port"),
            "show": int(raw.get("show") or 0),
        }

    def test_connection(self) -> dict[str, Any]:
        nodes = self.list_all_nodes()
        return {"ok": True, "node_count": len(nodes), "nodes": nodes}

    def list_all_nodes(self) -> list[dict[str, Any]]:
        raw_nodes = self._fetch_raw_nodes()
        out = []
        for r in raw_nodes:
            if isinstance(r, dict) and r.get("id") is not None and r.get("type"):
                out.append(self._normalize_node(r))
        return out

    def fetch_nodes(self, bindings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not bindings:
            return []
        raw_nodes = self._fetch_raw_nodes()
        by_key = {
            (str(r.get("type") or "").lower(), int(r["id"])): self._normalize_node(r)
            for r in raw_nodes
            if isinstance(r, dict) and r.get("id") is not None and r.get("type")
        }
        result = []
        for b in bindings:
            t = str(b.get("type") or "").lower()
            nid = int(b.get("id") or 0)
            found = by_key.get((t, nid))
            if found:
                result.append(found)
            else:
                result.append(
                    {
                        "type": t,
                        "id": nid,
                        "name": "(Not found)",
                        "host": None,
                        "port": None,
                        "show": 0,
                        "missing": True,
                    }
                )
        return result

    def update_host(self, bindings: list[dict[str, Any]], new_ip: str) -> list[dict[str, Any]]:
        if not bindings:
            return []
        raw_nodes = self._fetch_raw_nodes()
        by_key = {
            (str(r.get("type") or "").lower(), int(r["id"])): r
            for r in raw_nodes
            if isinstance(r, dict) and r.get("id") is not None and r.get("type")
        }
        updated: list[dict[str, Any]] = []
        for b in bindings:
            t = str(b.get("type") or "").lower()
            nid = int(b.get("id") or 0)
            raw = by_key.get((t, nid))
            if not raw:
                raise RuntimeError(f"Remote panel node not found: {t}#{nid}")

            old_host = str(raw.get("host") or "")
            payload = {k: v for k, v in raw.items() if k not in _STRIP_SAVE_FIELDS and v is not None}
            payload["id"] = nid
            payload["host"] = new_ip
            if self.api_version == "v2":
                payload["type"] = t
                save_path = f"/api/v2/{self.admin_path}/server/manage/save"
            else:
                save_path = f"/api/v1/{self.admin_path}/server/{t}/save"

            self._api_request("POST", save_path, json_body=payload)
            updated.append(
                {
                    "type": t,
                    "id": nid,
                    "name": str(raw.get("name") or ""),
                    "old_host": old_host,
                    "host": new_ip,
                    "port": raw.get("port"),
                    "show": int(raw.get("show") or 0),
                }
            )
        return updated
