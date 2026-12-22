"""Dynamic node runtime: parallel inspection, quota caching, mutex locks, and background rotation."""

from __future__ import annotations

import datetime
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

from core.db import Database
from services.adapters import build_adapter
from services.oci_client import OciApiError, OciCredentials, OciNetworkClient

QUOTA_CACHE_TTL = 900
QUOTA_ERROR_TTL = 30


class NodeRuntimeService:
    def __init__(self, db: Database):
        self.db = db
        self._meta_lock = threading.Lock()
        self._node_locks: dict[int, threading.Lock] = {}
        self._node_last_rotate: dict[int, float] = {}
        self._node_active_job: dict[int, Optional[str]] = {}
        self._jobs: dict[str, dict[str, Any]] = {}
        self._jobs_lock = threading.Lock()
        self._quota_cache: dict[int, dict[str, Any]] = {}
        self._quota_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=6)

    def _get_lock(self, node_id: int) -> threading.Lock:
        with self._meta_lock:
            lock = self._node_locks.get(node_id)
            if lock is None:
                lock = threading.Lock()
                self._node_locks[node_id] = lock
            return lock

    def invalidate_node_cache(self, node_id: Optional[int] = None) -> None:
        with self._quota_lock:
            if node_id is None:
                self._quota_cache.clear()
            else:
                self._quota_cache.pop(node_id, None)

    @staticmethod
    def build_oci_client(node_rec: dict[str, Any]) -> OciNetworkClient:
        creds = OciCredentials(
            user=node_rec["oci_user_ocid"],
            tenancy=node_rec["oci_tenancy_ocid"],
            fingerprint=node_rec["oci_fingerprint"],
            region=node_rec["oci_region"],
            private_key_pem=node_rec["oci_private_key_pem"],
        )
        return OciNetworkClient(creds)

    def _fetch_node_quota(
        self,
        node_rec: dict[str, Any],
        client: Optional[OciNetworkClient],
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        node_id = int(node_rec["id"])
        limit_gb = float(node_rec.get("quota_limit_gb") or 10000.0)
        cur_month = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m")

        if not force_refresh:
            with self._quota_lock:
                cached = self._quota_cache.get(node_id)
                if cached and cached.get("month") == cur_month and cached.get("limit_gb") == limit_gb:
                    ttl = QUOTA_ERROR_TTL if cached.get("error") else QUOTA_CACHE_TTL
                    if (time.time() - cached.get("fetched_at", 0)) < ttl:
                        return {**cached, "cached": True}

        try:
            oci_client = client or self.build_oci_client(node_rec)
            result = oci_client.get_monthly_outbound_quota(limit_gb=limit_gb)
        except OciApiError as exc:
            if exc.status_code in (401, 403, 404):
                err_code = "unauthorized"
                err_msg = "Add 'read usage-report' permission in OCI Policy"
            else:
                err_code = "api_error"
                err_msg = str(exc)
            result = {
                "month": cur_month,
                "used_gb": None,
                "limit_gb": limit_gb,
                "remaining_gb": None,
                "overage_gb": None,
                "percent": None,
                "skus": [],
                "fetched_at": int(time.time()),
                "error": err_msg,
                "error_code": err_code,
            }
        except Exception as exc:
            result = {
                "month": cur_month,
                "used_gb": None,
                "limit_gb": limit_gb,
                "remaining_gb": None,
                "overage_gb": None,
                "percent": None,
                "skus": [],
                "fetched_at": int(time.time()),
                "error": str(exc),
                "error_code": "api_error",
            }

        with self._quota_lock:
            self._quota_cache[node_id] = result
        return {**result, "cached": False}

    def inspect_node(self, node_rec: dict[str, Any], force_quota: bool = False) -> dict[str, Any]:
        node_id = int(node_rec["id"])
        oci_info: dict[str, Any] = {
            "ip": None,
            "lifetime": None,
            "state": None,
            "private_ip": None,
            "error": None,
        }
        client: Optional[OciNetworkClient] = None
        try:
            client = self.build_oci_client(node_rec)
            priv = client.get_private_ip(node_rec["oci_private_ip_ocid"])
            oci_info["private_ip"] = priv.get("ipAddress")
            pub = client.get_public_ip_by_private_ip_id(node_rec["oci_private_ip_ocid"])
            if pub:
                oci_info["ip"] = pub.get("ipAddress")
                oci_info["lifetime"] = pub.get("lifetime")
                oci_info["state"] = pub.get("lifecycleState")
            else:
                oci_info["state"] = "NONE"
        except Exception as exc:
            oci_info["error"] = str(exc)

        quota_info = self._fetch_node_quota(node_rec, client, force_refresh=force_quota)

        has_panel = bool(node_rec.get("panel_id") and node_rec.get("panel_type") and node_rec.get("panel_bindings"))
        panel_nodes: list[dict[str, Any]] = []
        panel_error: Optional[str] = None
        if has_panel:
            try:
                adapter = build_adapter(node_rec["panel_type"], node_rec["panel_config"])
                panel_nodes = adapter.fetch_nodes(node_rec["panel_bindings"])
            except Exception as exc:
                panel_error = str(exc)

        if has_panel:
            in_sync = bool(
                oci_info["ip"]
                and panel_nodes
                and not oci_info["error"]
                and not panel_error
                and all((not x.get("missing")) and x.get("host") == oci_info["ip"] for x in panel_nodes)
            )
        else:
            in_sync = bool(oci_info["ip"] and not oci_info["error"])

        cooldown_cfg = int(self.db.get_setting("cooldown_seconds", "30"))
        cooldown_left = 0
        last_ts = self._node_last_rotate.get(node_id, 0.0)
        if last_ts:
            cooldown_left = max(0, int(cooldown_cfg - (time.time() - last_ts)))

        return {
            "id": node_id,
            "key": node_rec["slug"],
            "name": node_rec["name"],
            "region": node_rec["oci_region"],
            "oci": oci_info,
            "quota": quota_info,
            "panel_id": node_rec.get("panel_id"),
            "panel_name": node_rec.get("panel_name"),
            "panel_type": node_rec.get("panel_type"),
            "has_panel": has_panel,
            "xboard_nodes": panel_nodes,
            "xboard_error": panel_error,
            "in_sync": in_sync,
            "busy": self._node_active_job.get(node_id) is not None,
            "active_job_id": self._node_active_job.get(node_id),
            "cooldown_left": cooldown_left,
        }

    def inspect_nodes(self, node_records: list[dict[str, Any]], force_quota: bool = False) -> list[dict[str, Any]]:
        if not node_records:
            return []
        return list(self._executor.map(lambda r: self.inspect_node(r, force_quota=force_quota), node_records))

    def sync_node(self, node_rec: dict[str, Any], actor: dict[str, Any], client_ip: str) -> dict[str, Any]:
        node_id = int(node_rec["id"])
        if not (node_rec.get("panel_id") and node_rec.get("panel_type") and node_rec.get("panel_bindings")):
            raise ValueError("This node is configured as OCI-only with no panel bindings to sync")

        lock = self._get_lock(node_id)
        if not lock.acquire(blocking=False):
            raise RuntimeError("A task is already running on this node")

        started = time.monotonic()
        old_panel_ip: Optional[str] = None
        oci_ip: Optional[str] = None
        try:
            client = self.build_oci_client(node_rec)
            pub = client.get_public_ip_by_private_ip_id(node_rec["oci_private_ip_ocid"])
            if not pub or not pub.get("ipAddress"):
                raise RuntimeError("No public IP attached to this node in OCI")
            oci_ip = pub["ipAddress"]
            adapter = build_adapter(node_rec["panel_type"], node_rec["panel_config"])
            current_pb = adapter.fetch_nodes(node_rec["panel_bindings"])
            if current_pb:
                old_panel_ip = current_pb[0].get("host")
            updated = adapter.update_host(node_rec["panel_bindings"], oci_ip)
            duration_ms = int((time.monotonic() - started) * 1000)
            names = ", ".join(f"{u['name']} ({u['type']}#{u['id']})" for u in updated)
            self.db.add_audit(
                actor_user_id=actor["id"],
                actor_username=actor["username"],
                client_ip=client_ip,
                target_type="node",
                node_id=node_id,
                node_key=node_rec["slug"],
                node_name=node_rec["name"],
                action="sync",
                old_ip=old_panel_ip,
                new_ip=oci_ip,
                status="success",
                duration_ms=duration_ms,
                message=f"Synced {node_rec.get('panel_name') or 'panel'}: {names}",
            )
            return {"ok": True, "oci_ip": oci_ip, "updated": updated, "duration_ms": duration_ms}
        except Exception as exc:
            duration_ms = int((time.monotonic() - started) * 1000)
            self.db.add_audit(
                actor_user_id=actor["id"],
                actor_username=actor["username"],
                client_ip=client_ip,
                target_type="node",
                node_id=node_id,
                node_key=node_rec["slug"],
                node_name=node_rec["name"],
                action="sync",
                old_ip=old_panel_ip,
                new_ip=oci_ip,
                status="error",
                duration_ms=duration_ms,
                message=str(exc),
            )
            raise
        finally:
            lock.release()

    @staticmethod
    def _initial_steps(has_panel: bool, panel_label: str) -> list[dict[str, str]]:
        steps = [
            {"key": "inspect", "label": "Inspect current OCI IP", "status": "pending", "detail": ""},
            {"key": "allocate", "label": "Allocate new Reserved IP", "status": "pending", "detail": ""},
            {"key": "unassign", "label": "Unassign previous Reserved IP", "status": "pending", "detail": ""},
            {"key": "assign", "label": "Assign new IP to VNIC", "status": "pending", "detail": ""},
            {"key": "cleanup", "label": "Release previous Reserved IP", "status": "pending", "detail": ""},
        ]
        if has_panel:
            steps.append({"key": "sync_panel", "label": f"Sync {panel_label} bindings", "status": "pending", "detail": ""})
        return steps

    def _update_job_step(self, job_id: str, step_key: str, status: str, detail: str) -> None:
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            for s in job["steps"]:
                if s["key"] == step_key:
                    s["status"] = status
                    s["detail"] = detail
                    break
            job["updated_at"] = time.time()

    def _run_rotate_job(
        self,
        job_id: str,
        node_rec: dict[str, Any],
        actor: dict[str, Any],
        client_ip: str,
        lock: threading.Lock,
    ) -> None:
        node_id = int(node_rec["id"])
        started = time.monotonic()
        old_ip: Optional[str] = None
        new_ip: Optional[str] = None
        has_panel = bool(node_rec.get("panel_id") and node_rec.get("panel_type") and node_rec.get("panel_bindings"))
        try:
            client = self.build_oci_client(node_rec)
            res = client.rotate_reserved_ip(
                node_key=node_rec["slug"],
                private_ip_id=node_rec["oci_private_ip_ocid"],
                compartment_id=node_rec.get("oci_compartment_ocid"),
                on_step=lambda sk, st, dt: self._update_job_step(job_id, sk, st, dt),
            )
            old_ip = res.get("old_ip")
            new_ip = res.get("new_ip")
            warning = res.get("warning")

            updated: list[dict[str, Any]] = []
            if has_panel:
                panel_label = node_rec.get("panel_name") or "panel"
                self._update_job_step(job_id, "sync_panel", "running", f"Writing {new_ip} to {panel_label}...")
                adapter = build_adapter(node_rec["panel_type"], node_rec["panel_config"])
                updated = adapter.update_host(node_rec["panel_bindings"], new_ip)
                names = ", ".join(f"{u['name']} ({u['type']}#{u['id']})" for u in updated)
                self._update_job_step(job_id, "sync_panel", "done", f"Synced: {names}")
                msg = f"Updated {names}" + (f"; Warning: {warning}" if warning else "")
            else:
                msg = "Rotated OCI IP (OCI-only)" + (f"; Warning: {warning}" if warning else "")

            duration_ms = int((time.monotonic() - started) * 1000)
            self.db.add_audit(
                actor_user_id=actor["id"],
                actor_username=actor["username"],
                client_ip=client_ip,
                target_type="node",
                node_id=node_id,
                node_key=node_rec["slug"],
                node_name=node_rec["name"],
                action="rotate",
                old_ip=old_ip,
                new_ip=new_ip,
                status="warning" if warning else "success",
                duration_ms=duration_ms,
                message=msg,
            )
            self._node_last_rotate[node_id] = time.time()

            with self._jobs_lock:
                job = self._jobs[job_id]
                job["status"] = "success"
                job["old_ip"] = old_ip
                job["new_ip"] = new_ip
                job["warning"] = warning
                job["updated_nodes"] = updated
                job["duration_ms"] = duration_ms
                job["finished_at"] = time.time()
        except Exception as exc:
            duration_ms = int((time.monotonic() - started) * 1000)
            err_msg = str(exc)
            with self._jobs_lock:
                job = self._jobs[job_id]
                for s in job["steps"]:
                    if s["status"] == "running":
                        s["status"] = "error"
                        s["detail"] = err_msg
                job["status"] = "error"
                job["error"] = err_msg
                job["old_ip"] = old_ip
                job["new_ip"] = new_ip
                job["duration_ms"] = duration_ms
                job["finished_at"] = time.time()
            self.db.add_audit(
                actor_user_id=actor["id"],
                actor_username=actor["username"],
                client_ip=client_ip,
                target_type="node",
                node_id=node_id,
                node_key=node_rec["slug"],
                node_name=node_rec["name"],
                action="rotate",
                old_ip=old_ip,
                new_ip=new_ip,
                status="error",
                duration_ms=duration_ms,
                message=err_msg,
            )
        finally:
            self._node_active_job[node_id] = None
            lock.release()

    def start_rotate_job(self, node_rec: dict[str, Any], actor: dict[str, Any], client_ip: str) -> str:
        node_id = int(node_rec["id"])
        cooldown_cfg = int(self.db.get_setting("cooldown_seconds", "30"))
        last_ts = self._node_last_rotate.get(node_id, 0.0)
        if last_ts and cooldown_cfg > 0 and (time.time() - last_ts) < cooldown_cfg:
            left = int(cooldown_cfg - (time.time() - last_ts)) + 1
            raise PermissionError(f"Cooldown active; retry in {left}s")

        lock = self._get_lock(node_id)
        if not lock.acquire(blocking=False):
            raise RuntimeError("Rotation already in progress for this node")

        has_panel = bool(node_rec.get("panel_id") and node_rec.get("panel_type") and node_rec.get("panel_bindings"))
        panel_label = node_rec.get("panel_name") or "Panel"
        job_id = uuid.uuid4().hex[:12]
        job_obj = {
            "job_id": job_id,
            "node_id": node_id,
            "node_key": node_rec["slug"],
            "node_name": node_rec["name"],
            "status": "running",
            "steps": self._initial_steps(has_panel, panel_label),
            "old_ip": None,
            "new_ip": None,
            "warning": None,
            "error": None,
            "updated_nodes": [],
            "duration_ms": 0,
            "started_at": time.time(),
            "updated_at": time.time(),
            "finished_at": None,
        }
        with self._jobs_lock:
            if len(self._jobs) > 60:
                oldest = sorted(self._jobs.values(), key=lambda j: j["started_at"])[:25]
                for j in oldest:
                    if j["status"] != "running":
                        self._jobs.pop(j["job_id"], None)
            self._jobs[job_id] = job_obj

        self._node_active_job[node_id] = job_id
        t = threading.Thread(
            target=self._run_rotate_job,
            args=(job_id, node_rec, actor, client_ip, lock),
            daemon=True,
        )
        t.start()
        return job_id

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            return json.loads(json.dumps(job)) if job else None
