"""Lightweight native OCI Virtual Network & Usage API client (RSA-SHA256 HTTP Signature v1)."""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import pathlib
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding


class OciApiError(RuntimeError):
    def __init__(self, status_code: int, message: str, body: Any = None):
        super().__init__(f"OCI API HTTP {status_code}: {message}")
        self.status_code = status_code
        self.body = body


# OCI Outbound Data Transfer SKUs (Zone 1: NA/EU/UK, Zone 2: APAC/JP/SA, Zone 3: MEA)
OUTBOUND_DATA_TRANSFER_SKUS = {"B88327", "B93455", "B93456"}


@dataclass
class OciCredentials:
    user: str
    tenancy: str
    fingerprint: str
    region: str
    private_key_pem: Optional[str] = None
    key_file: Optional[str] = None


class OciNetworkClient:
    """Minimal OCI Core/VirtualNetwork + Usage API client with zero heavy SDK overhead."""

    def __init__(self, creds: OciCredentials, timeout: float = 20.0):
        self.creds = creds
        self.host = f"iaas.{creds.region}.oraclecloud.com"
        self.key_id = f"{creds.tenancy}/{creds.user}/{creds.fingerprint}"
        self.timeout = timeout
        if creds.private_key_pem:
            key_bytes = creds.private_key_pem.encode("utf-8")
        elif creds.key_file:
            key_bytes = pathlib.Path(creds.key_file).read_bytes()
        else:
            raise ValueError("Either private_key_pem or key_file must be provided")
        self._priv_key = serialization.load_pem_private_key(key_bytes, password=None)

    def _sign_headers(
        self,
        method: str,
        path: str,
        body_bytes: Optional[bytes],
        host: Optional[str] = None,
    ) -> dict[str, str]:
        target_host = host or self.host
        date = datetime.datetime.now(datetime.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        headers: dict[str, str] = {"date": date, "host": target_host}
        signing_headers = ["date", "(request-target)", "host"]

        if body_bytes is not None:
            sha = base64.b64encode(hashlib.sha256(body_bytes).digest()).decode("ascii")
            headers["content-type"] = "application/json"
            headers["content-length"] = str(len(body_bytes))
            headers["x-content-sha256"] = sha
            signing_headers.extend(["content-length", "content-type", "x-content-sha256"])

        lines = [
            f"(request-target): {method.lower()} {path}" if h == "(request-target)" else f"{h}: {headers[h]}"
            for h in signing_headers
        ]
        sig_input = "\n".join(lines).encode("utf-8")
        signature = base64.b64encode(
            self._priv_key.sign(sig_input, padding.PKCS1v15(), hashes.SHA256())
        ).decode("ascii")

        headers["Authorization"] = (
            f'Signature version="1",keyId="{self.key_id}",algorithm="rsa-sha256",'
            f'headers="{" ".join(signing_headers)}",signature="{signature}"'
        )
        return headers

    def request(
        self,
        method: str,
        path: str,
        body: Optional[dict[str, Any]] = None,
        allow_404: bool = False,
        host: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        target_host = host or self.host
        body_bytes = json.dumps(body).encode("utf-8") if body is not None else None
        headers = self._sign_headers(method, path, body_bytes, host=target_host)
        url = f"https://{target_host}{path}"

        with httpx.Client(timeout=self.timeout) as client:
            resp = client.request(method, url, headers=headers, content=body_bytes)

        if resp.status_code == 404 and allow_404:
            return None
        if resp.status_code == 204:
            return {}
        if resp.status_code >= 400:
            try:
                err_body = resp.json()
                msg = err_body.get("message") or resp.text
            except Exception:
                err_body = resp.text
                msg = resp.text[:300]
            raise OciApiError(resp.status_code, msg, err_body)

        if not resp.content:
            return {}
        return resp.json()

    def get_private_ip(self, private_ip_id: str) -> dict[str, Any]:
        data = self.request("GET", f"/20160918/privateIps/{private_ip_id}")
        assert data is not None
        return data

    def get_public_ip_by_private_ip_id(self, private_ip_id: str) -> Optional[dict[str, Any]]:
        return self.request(
            "POST",
            "/20160918/publicIps/actions/getByPrivateIpId",
            body={"privateIpId": private_ip_id},
            allow_404=True,
        )

    def get_public_ip(self, public_ip_id: str) -> Optional[dict[str, Any]]:
        return self.request("GET", f"/20160918/publicIps/{public_ip_id}", allow_404=True)

    def create_reserved_public_ip(
        self,
        compartment_id: str,
        display_name: str,
        private_ip_id: Optional[str] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "compartmentId": compartment_id,
            "lifetime": "RESERVED",
            "displayName": display_name,
        }
        if private_ip_id:
            payload["privateIpId"] = private_ip_id
        data = self.request("POST", "/20160918/publicIps", body=payload)
        assert data is not None
        return data

    def update_public_ip(self, public_ip_id: str, private_ip_id: str) -> dict[str, Any]:
        data = self.request(
            "PUT",
            f"/20160918/publicIps/{public_ip_id}",
            body={"privateIpId": private_ip_id},
        )
        assert data is not None
        return data

    def delete_public_ip(self, public_ip_id: str) -> None:
        self.request("DELETE", f"/20160918/publicIps/{public_ip_id}", allow_404=True)

    def get_monthly_outbound_quota(self, limit_gb: float = 10000.0) -> dict[str, Any]:
        """Query OCI Usage API for current UTC month Outbound Data Transfer usage."""
        now = datetime.datetime.now(datetime.timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if month_start.month == 12:
            next_month = month_start.replace(year=month_start.year + 1, month=1)
        else:
            next_month = month_start.replace(month=month_start.month + 1)

        usage_host = f"usageapi.{self.creds.region}.oci.oraclecloud.com"
        payload = {
            "tenantId": self.creds.tenancy,
            "timeUsageStarted": month_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timeUsageEnded": next_month.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "granularity": "MONTHLY",
            "queryType": "USAGE",
            "groupBy": ["service", "skuPartNumber", "skuName", "unit"],
        }
        data = self.request("POST", "/20200107/usage", body=payload, host=usage_host) or {}
        total_gb = 0.0
        matched_skus: list[dict[str, Any]] = []
        for item in data.get("items") or []:
            sku = str(item.get("skuPartNumber") or "").strip()
            sku_name = str(item.get("skuName") or "").strip()
            if sku in OUTBOUND_DATA_TRANSFER_SKUS or "outbound data transfer" in sku_name.lower():
                qty = float(item.get("computedQuantity") or 0.0)
                total_gb += qty
                matched_skus.append({"sku": sku, "name": sku_name, "gb": round(qty, 3)})

        used_gb = round(total_gb, 3)
        pct = round((used_gb / limit_gb) * 100.0, 2) if limit_gb > 0 else 0.0
        remaining_gb = round(max(0.0, limit_gb - used_gb), 3)
        overage_gb = round(max(0.0, used_gb - limit_gb), 3)
        return {
            "month": month_start.strftime("%Y-%m"),
            "used_gb": used_gb,
            "limit_gb": limit_gb,
            "remaining_gb": remaining_gb,
            "overage_gb": overage_gb,
            "percent": pct,
            "skus": matched_skus,
            "fetched_at": int(time.time()),
            "error": None,
            "error_code": None,
        }

    def test_connection(self, private_ip_id: str, limit_gb: float = 10000.0) -> dict[str, Any]:
        priv = self.get_private_ip(private_ip_id)
        pub = self.get_public_ip_by_private_ip_id(private_ip_id)
        quota: dict[str, Any]
        try:
            quota = self.get_monthly_outbound_quota(limit_gb=limit_gb)
        except OciApiError as exc:
            quota = {"ok": False, "error": f"Quota check failed (HTTP {exc.status_code}): {exc}"}
        except Exception as exc:
            quota = {"ok": False, "error": str(exc)}
        return {
            "ok": True,
            "private_ip": priv.get("ipAddress"),
            "compartment_id": priv.get("compartmentId"),
            "public_ip": pub.get("ipAddress") if pub else None,
            "lifetime": pub.get("lifetime") if pub else "NONE",
            "state": pub.get("lifecycleState") if pub else "NONE",
            "quota": quota,
        }

    def wait_public_ip_state(
        self,
        public_ip_id: str,
        target_states: set[str],
        timeout: float = 40.0,
        interval: float = 1.5,
        accept_404: bool = False,
    ) -> Optional[dict[str, Any]]:
        deadline = time.monotonic() + timeout
        last_state = None
        while time.monotonic() < deadline:
            data = self.get_public_ip(public_ip_id)
            if data is None:
                if accept_404:
                    return None
                raise RuntimeError(f"Public IP {public_ip_id} disappeared unexpectedly")
            last_state = data.get("lifecycleState")
            if last_state in target_states:
                return data
            time.sleep(interval)
        raise TimeoutError(
            f"Timed out waiting for public IP {public_ip_id} to reach {sorted(target_states)} (last: {last_state})"
        )

    def rotate_reserved_ip(
        self,
        node_key: str,
        private_ip_id: str,
        compartment_id: Optional[str] = None,
        on_step: Optional[Callable[[str, str, str], None]] = None,
    ) -> dict[str, Any]:
        """PAYG hot-swap: allocate new Reserved IP -> unassign old -> assign new -> delete old."""

        def emit(step: str, status: str, detail: str) -> None:
            if on_step:
                on_step(step, status, detail)

        emit("inspect", "running", "Reading current OCI IP status...")
        priv = self.get_private_ip(private_ip_id)
        comp_id = compartment_id or priv["compartmentId"]
        old_pub = self.get_public_ip_by_private_ip_id(private_ip_id)
        old_ip = old_pub.get("ipAddress") if old_pub else None
        old_id = old_pub.get("id") if old_pub else None
        old_lifetime = old_pub.get("lifetime") if old_pub else None
        emit("inspect", "done", f"Current public IP: {old_ip or 'None'} ({old_lifetime or 'NONE'})")

        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S")
        display_name = f"ops-{node_key}-{ts}"

        if not old_pub:
            emit("allocate", "running", "No public IP attached; allocating and assigning new Reserved IP...")
            new_pub = self.create_reserved_public_ip(comp_id, display_name, private_ip_id=private_ip_id)
            new_id = new_pub["id"]
            new_ip = new_pub["ipAddress"]
            self.wait_public_ip_state(new_id, {"ASSIGNED"})
            emit("allocate", "done", f"Allocated and assigned new IP: {new_ip}")
            emit("unassign", "skipped", "No previous IP to unassign")
            emit("assign", "done", f"Assigned {new_ip}")
            emit("cleanup", "skipped", "No previous IP to release")
            return {"old_ip": None, "new_ip": new_ip, "new_id": new_id, "warning": None}

        if old_lifetime != "RESERVED":
            emit("allocate", "skipped", "Current IP is ephemeral; releasing before allocating Reserved IP")
            emit("unassign", "running", f"Releasing ephemeral IP {old_ip}...")
            self.delete_public_ip(old_id)
            self.wait_public_ip_state(old_id, {"TERMINATED"}, accept_404=True)
            emit("unassign", "done", f"Released ephemeral IP {old_ip}")
            emit("assign", "running", "Allocating and assigning new Reserved IP...")
            new_pub = self.create_reserved_public_ip(comp_id, display_name, private_ip_id=private_ip_id)
            new_id = new_pub["id"]
            new_ip = new_pub["ipAddress"]
            self.wait_public_ip_state(new_id, {"ASSIGNED"})
            emit("assign", "done", f"Assigned new Reserved IP: {new_ip}")
            emit("cleanup", "skipped", "Previous ephemeral IP already released")
            return {"old_ip": old_ip, "new_ip": new_ip, "new_id": new_id, "warning": None}

        emit("allocate", "running", "Allocating new Reserved IP (current IP stays online)...")
        new_pub = self.create_reserved_public_ip(comp_id, display_name)
        new_id = new_pub["id"]
        new_ip = new_pub["ipAddress"]
        if new_pub.get("lifecycleState") != "AVAILABLE":
            self.wait_public_ip_state(new_id, {"AVAILABLE"})
        emit("allocate", "done", f"New Reserved IP ready: {new_ip}")

        emit("unassign", "running", f"Unassigning previous IP {old_ip}...")
        try:
            self.update_public_ip(old_id, "")
            self.wait_public_ip_state(old_id, {"AVAILABLE"})
        except Exception:
            try:
                self.delete_public_ip(new_id)
            except Exception:
                pass
            raise
        emit("unassign", "done", f"Unassigned previous IP {old_ip}")

        emit("assign", "running", f"Assigning new IP {new_ip} to VNIC...")
        try:
            self.update_public_ip(new_id, private_ip_id)
            self.wait_public_ip_state(new_id, {"ASSIGNED"})
        except Exception as assign_err:
            emit("assign", "error", f"Failed to assign new IP; rolling back to {old_ip}...")
            try:
                self.update_public_ip(old_id, private_ip_id)
                self.wait_public_ip_state(old_id, {"ASSIGNED"}, timeout=25.0)
                self.delete_public_ip(new_id)
                raise RuntimeError(f"Failed to assign new IP (rolled back to {old_ip}): {assign_err}") from assign_err
            except Exception as rb_err:
                raise RuntimeError(
                    f"Failed to assign new IP and rollback failed; check OCI Console: {assign_err} | rollback: {rb_err}"
                ) from assign_err
        emit("assign", "done", f"Assigned new IP {new_ip}")

        warning = None
        emit("cleanup", "running", f"Releasing previous Reserved IP {old_ip}...")
        try:
            self.delete_public_ip(old_id)
            emit("cleanup", "done", f"Released previous IP {old_ip}")
        except Exception as del_err:
            warning = f"New IP is active, but releasing previous IP {old_ip} failed: {del_err}"
            emit("cleanup", "warning", warning)

        return {"old_ip": old_ip, "new_ip": new_ip, "new_id": new_id, "warning": warning}
