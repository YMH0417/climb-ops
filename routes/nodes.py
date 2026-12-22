"""Node inspection, IP rotation, sync, job polling, and scoped activity log routes."""

from __future__ import annotations

import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request

from core.auth import AuthManager, get_client_ip, require_csrf
from core.db import Database
from services.adapters import build_adapter
from services.probe import probe_node_reachability
from services.rotator import NodeRuntimeService


def _resolve_node(db: Database, node_ref: str, include_secrets: bool = True):
    ref = node_ref.strip()
    if ref.isdigit():
        node = db.get_node_by_id(int(ref), include_secrets=include_secrets)
        if node:
            return node
    node = db.get_node_by_slug(ref, include_secrets=include_secrets)
    if not node:
        raise HTTPException(status_code=404, detail=f"Node not found: {node_ref}")
    return node


def build_nodes_router(db: Database, auth: AuthManager, runtime: NodeRuntimeService) -> APIRouter:
    router = APIRouter()

    @router.get("/api/nodes")
    def api_nodes(request: Request, refresh_quota: int = 0):
        user = auth.require_user(request)
        all_nodes = db.list_nodes(include_secrets=True)
        visible = [n for n in all_nodes if auth.can_view_node(user, n["id"])]
        results = runtime.inspect_nodes(visible, force_quota=bool(refresh_quota))
        for item in results:
            item["can_operate"] = auth.can_operate_node(user, item["id"])
        return {
            "ok": True,
            "nodes": results,
            "role": user["role"],
            "server_time": int(time.time()),
        }

    @router.get("/api/history")
    def api_history(
        request: Request,
        limit: int = 30,
        action: str = "all",
        status: str = "all",
        node_id: Optional[int] = None,
        q: str = "",
    ):
        user = auth.require_user(request)
        safe_limit = max(1, min(200, int(limit)))
        is_admin = user["role"] == "admin"
        items, total = db.list_audits(
            limit=safe_limit,
            include_admin_events=is_admin,
            allowed_node_ids=auth.allowed_node_ids(user),
            action_filter=action,
            status_filter=status,
            node_id_filter=node_id,
            search_query=q,
        )
        return {"ok": True, "items": items, "total": total, "limit": safe_limit}

    @router.post("/api/nodes/{node_ref}/sync")
    def api_sync_node(node_ref: str, request: Request):
        user = auth.require_user(request)
        require_csrf(request)
        node_rec = _resolve_node(db, node_ref, include_secrets=True)
        if not auth.can_operate_node(user, node_rec["id"]):
            raise HTTPException(status_code=403, detail="You do not have permission to operate this node")
        try:
            return runtime.sync_node(node_rec, actor=user, client_ip=get_client_ip(request))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            if "already running" in str(exc).lower():
                raise HTTPException(status_code=409, detail=str(exc))
            raise HTTPException(status_code=500, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.post("/api/nodes/{node_ref}/rotate")
    def api_rotate_node(node_ref: str, request: Request):
        user = auth.require_user(request)
        require_csrf(request)
        node_rec = _resolve_node(db, node_ref, include_secrets=True)
        if not auth.can_operate_node(user, node_rec["id"]):
            raise HTTPException(status_code=403, detail="You do not have permission to operate this node")
        try:
            job_id = runtime.start_rotate_job(node_rec, actor=user, client_ip=get_client_ip(request))
            return {"ok": True, "job_id": job_id}
        except PermissionError as exc:
            raise HTTPException(status_code=429, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @router.post("/api/nodes/{node_ref}/ping")
    def api_ping_node(node_ref: str, request: Request):
        user = auth.require_user(request)
        require_csrf(request)
        node_rec = _resolve_node(db, node_ref, include_secrets=True)
        if not auth.can_view_node(user, node_rec["id"]):
            raise HTTPException(status_code=403, detail="You do not have permission to access this node")

        try:
            client = runtime.build_oci_client(node_rec)
            pub = client.get_public_ip_by_private_ip_id(node_rec["oci_private_ip_ocid"])
            if not pub or not pub.get("ipAddress"):
                raise HTTPException(status_code=400, detail="No public IP attached to this node")
            ip = pub["ipAddress"]
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to read OCI public IP: {exc}")

        port: Optional[int] = None
        if node_rec.get("panel_id") and node_rec.get("panel_type") and node_rec.get("panel_bindings"):
            try:
                adapter = build_adapter(node_rec["panel_type"], node_rec["panel_config"])
                pb = adapter.fetch_nodes(node_rec["panel_bindings"])
                for x in pb:
                    if x.get("port"):
                        port = int(x["port"])
                        break
            except Exception:
                port = None

        try:
            res = probe_node_reachability(ip, port=port)
            res["node_id"] = node_rec["id"]
            res["node_name"] = node_rec["name"]
            return res
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.get("/api/jobs/{job_id}")
    def api_job_status(job_id: str, request: Request):
        user = auth.require_user(request)
        job = runtime.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found or expired")
        if not auth.can_view_node(user, int(job["node_id"])):
            raise HTTPException(status_code=403, detail="You do not have permission to view this job")
        return {"ok": True, "job": job}

    return router
