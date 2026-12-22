"""Admin-only CRUD routes for OCI keys, panels, nodes, users/RBAC, and system settings."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from core.auth import AuthManager, get_client_ip, hash_password, require_csrf
from core.crypto import generate_rsa_keypair, parse_oci_config_preview
from core.db import Database
from services.adapters import build_adapter
from services.oci_client import OciCredentials, OciNetworkClient
from services.rotator import NodeRuntimeService


async def _read_json(request: Request) -> dict:
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("JSON object required")
        return data
    except Exception:
        raise HTTPException(status_code=400, detail="Malformed request payload")


def build_admin_router(db: Database, auth: AuthManager, runtime: NodeRuntimeService) -> APIRouter:
    router = APIRouter(prefix="/api/admin")

    # ---------- OCI Keys ----------

    @router.get("/keys")
    def list_keys(request: Request):
        auth.require_admin(request)
        return {"ok": True, "items": db.list_oci_keys()}

    @router.post("/keys")
    async def create_key(request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        name = str(body.get("name") or "").strip()
        mode = str(body.get("mode") or "import").strip().lower()

        try:
            if mode == "generate":
                priv_pem, _, _ = generate_rsa_keypair()
            else:
                priv_pem = str(body.get("private_key_pem") or "")
                if not priv_pem.strip():
                    raise ValueError("Private key PEM is required")
            created = db.create_oci_key(name=name, private_key_pem=priv_pem)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="key",
            node_name=created["name"],
            action="key_generate" if mode == "generate" else "key_import",
            status="success",
            message=f"Added OCI key '{created['name']}' ({created['fingerprint']})",
        )
        return {"ok": True, "item": created}

    @router.put("/keys/{key_id}")
    async def rename_key(key_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            updated = db.rename_oci_key(key_id, str(body.get("name") or ""))
        except KeyError:
            raise HTTPException(status_code=404, detail="OCI key not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="key",
            node_name=updated["name"],
            action="key_update",
            status="success",
            message=f"Renamed OCI key #{key_id} to '{updated['name']}'",
        )
        return {"ok": True, "item": updated}

    @router.delete("/keys/{key_id}")
    def delete_key(key_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        try:
            deleted = db.delete_oci_key(key_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="OCI key not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="key",
            node_name=deleted["name"],
            action="key_delete",
            status="success",
            message=f"Deleted OCI key '{deleted['name']}' ({deleted['fingerprint']})",
        )
        return {"ok": True}

    @router.post("/oci/parse-config")
    async def parse_oci_config(request: Request):
        auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        parsed = parse_oci_config_preview(str(body.get("text") or ""))
        matched_key_id = None
        if parsed.get("fingerprint"):
            for k in db.list_oci_keys():
                if k["fingerprint"].lower() == parsed["fingerprint"].lower():
                    matched_key_id = k["id"]
                    break
        parsed["matched_key_id"] = matched_key_id
        return {"ok": True, "parsed": parsed}

    # ---------- Panel Integrations ----------

    @router.get("/panels")
    def list_panels(request: Request):
        auth.require_admin(request)
        return {"ok": True, "items": db.list_panels(include_secrets=False)}

    @router.post("/panels")
    async def create_panel(request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            created = db.create_panel(
                name=str(body.get("name") or ""),
                panel_type=str(body.get("type") or ""),
                config=body.get("config") or {},
                is_enabled=bool(body.get("is_enabled", True)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="panel",
            node_name=created["name"],
            action="panel_create",
            status="success",
            message=f"Created panel integration '{created['name']}' ({created['type']})",
        )
        return {"ok": True, "item": created}

    @router.put("/panels/{panel_id}")
    async def update_panel(panel_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            updated = db.update_panel(
                panel_id,
                name=body.get("name"),
                panel_type=body.get("type"),
                config=body.get("config"),
                is_enabled=body.get("is_enabled"),
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Panel integration not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="panel",
            node_name=updated["name"],
            action="panel_update",
            status="success",
            message=f"Updated panel integration '{updated['name']}' ({updated['type']})",
        )
        return {"ok": True, "item": updated}

    @router.delete("/panels/{panel_id}")
    def delete_panel(panel_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        try:
            deleted = db.delete_panel(panel_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Panel integration not found")

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="panel",
            node_name=deleted["name"],
            action="panel_delete",
            status="success",
            message=f"Deleted panel integration '{deleted['name']}'",
        )
        return {"ok": True}

    @router.post("/panels/{panel_id}/test")
    def test_saved_panel(panel_id: int, request: Request):
        auth.require_admin(request)
        require_csrf(request)
        panel = db.get_panel(panel_id, include_secrets=True)
        if not panel:
            raise HTTPException(status_code=404, detail="Panel integration not found")
        try:
            adapter = build_adapter(panel["type"], panel["config"])
            res = adapter.test_connection()
            return {"ok": True, **res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/panels/test-draft")
    async def test_draft_panel(request: Request):
        auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        panel_type = str(body.get("type") or "")
        raw_cfg = body.get("config") or {}
        existing_cfg = None
        if body.get("panel_id"):
            saved = db.get_panel(int(body["panel_id"]), include_secrets=True)
            if saved and saved["type"] == panel_type:
                existing_cfg = saved["config"]
        try:
            clean_cfg = db._validate_panel_config(panel_type, raw_cfg, existing=existing_cfg)
            adapter = build_adapter(panel_type, clean_cfg)
            res = adapter.test_connection()
            return {"ok": True, **res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    # ---------- Managed Nodes ----------

    @router.get("/nodes")
    def list_admin_nodes(request: Request):
        auth.require_admin(request)
        return {"ok": True, "items": db.list_nodes(include_secrets=False)}

    @router.post("/nodes/test-oci")
    async def test_node_oci(request: Request):
        auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            key_id = int(body.get("oci_key_id") or 0)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Valid OCI key is required")
        key_rec = db.get_oci_key(key_id, include_private=True)
        if not key_rec:
            raise HTTPException(status_code=404, detail="Selected OCI key not found")

        user_ocid = str(body.get("oci_user_ocid") or "").strip()
        tenancy_ocid = str(body.get("oci_tenancy_ocid") or "").strip()
        region = str(body.get("oci_region") or "").strip()
        priv_ip_id = str(body.get("oci_private_ip_ocid") or "").strip()
        limit_gb = float(body.get("quota_limit_gb") or 10000.0)
        if not (user_ocid and tenancy_ocid and region and priv_ip_id):
            raise HTTPException(status_code=400, detail="User OCID, Tenancy OCID, Region, and Private IP OCID are required")

        try:
            client = OciNetworkClient(
                OciCredentials(
                    user=user_ocid,
                    tenancy=tenancy_ocid,
                    fingerprint=key_rec["fingerprint"],
                    region=region,
                    private_key_pem=key_rec["private_key_pem"],
                )
            )
            return client.test_connection(priv_ip_id, limit_gb=limit_gb)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/nodes")
    async def create_node(request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            panel_id_raw = body.get("panel_id")
            panel_id = int(panel_id_raw) if panel_id_raw not in (None, "", 0) else None
            created = db.create_node(
                name=str(body.get("name") or ""),
                slug=body.get("slug"),
                sort_order=int(body.get("sort_order") or 0),
                oci_key_id=int(body.get("oci_key_id") or 0),
                oci_user_ocid=str(body.get("oci_user_ocid") or ""),
                oci_tenancy_ocid=str(body.get("oci_tenancy_ocid") or ""),
                oci_region=str(body.get("oci_region") or ""),
                oci_private_ip_ocid=str(body.get("oci_private_ip_ocid") or ""),
                oci_compartment_ocid=body.get("oci_compartment_ocid"),
                quota_limit_gb=body.get("quota_limit_gb"),
                panel_id=panel_id,
                panel_bindings=body.get("panel_bindings") or [],
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="node",
            node_id=created["id"],
            node_key=created["slug"],
            node_name=created["name"],
            action="node_create",
            status="success",
            message=f"Added node '{created['name']}' ({created['oci_region']})",
        )
        return {"ok": True, "item": created}

    @router.put("/nodes/{node_id}")
    async def update_node(node_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            updated = db.update_node(node_id, body)
        except KeyError:
            raise HTTPException(status_code=404, detail="Node not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        runtime.invalidate_node_cache(node_id)
        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="node",
            node_id=updated["id"],
            node_key=updated["slug"],
            node_name=updated["name"],
            action="node_update",
            status="success",
            message=f"Updated node '{updated['name']}' ({updated['oci_region']})",
        )
        return {"ok": True, "item": updated}

    @router.delete("/nodes/{node_id}")
    def delete_node(node_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        try:
            deleted = db.delete_node(node_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Node not found")

        runtime.invalidate_node_cache(node_id)
        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="node",
            node_id=deleted["id"],
            node_key=deleted["slug"],
            node_name=deleted["name"],
            action="node_delete",
            status="success",
            message=f"Deleted node '{deleted['name']}'",
        )
        return {"ok": True}

    # ---------- Users & RBAC ----------

    @router.get("/users")
    def list_users(request: Request):
        auth.require_admin(request)
        return {"ok": True, "items": db.list_users()}

    @router.post("/users")
    async def create_user(request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            pw_hash = hash_password(str(body.get("password") or ""))
            created = db.create_user(
                username=str(body.get("username") or ""),
                display_name=str(body.get("display_name") or ""),
                password_hash=pw_hash,
                role=str(body.get("role") or "viewer").strip().lower(),
                all_nodes=bool(body.get("all_nodes", False)),
                node_ids=body.get("node_ids") or [],
                is_active=bool(body.get("is_active", True)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="user",
            node_name=created["username"],
            action="user_create",
            status="success",
            message=f"Created user '{created['username']}' ({created['role']})",
        )
        return {"ok": True, "item": created}

    @router.put("/users/{user_id}")
    async def update_user(user_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        pw_raw = body.get("password")
        try:
            pw_hash = hash_password(str(pw_raw)) if pw_raw else None
            updated = db.update_user(
                user_id,
                display_name=body.get("display_name"),
                role=str(body["role"]).strip().lower() if body.get("role") is not None else None,
                all_nodes=body.get("all_nodes"),
                node_ids=body.get("node_ids"),
                is_active=body.get("is_active"),
                password_hash=pw_hash,
                acting_user_id=admin["id"],
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="User not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="user",
            node_name=updated["username"],
            action="user_update",
            status="success",
            message=f"Updated user '{updated['username']}' ({updated['role']}, active={updated['is_active']})",
        )
        return {"ok": True, "item": updated}

    @router.delete("/users/{user_id}")
    def delete_user(user_id: int, request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        try:
            deleted = db.delete_user(user_id, acting_user_id=admin["id"])
        except KeyError:
            raise HTTPException(status_code=404, detail="User not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="user",
            node_name=deleted["username"],
            action="user_delete",
            status="success",
            message=f"Deleted user '{deleted['username']}'",
        )
        return {"ok": True}

    # ---------- System Settings ----------

    @router.get("/system")
    def get_system(request: Request):
        auth.require_admin(request)
        return {
            "ok": True,
            "settings": db.get_all_settings(),
            "stats": {
                "users": db.count_users(),
                "nodes": len(db.list_nodes()),
                "keys": len(db.list_oci_keys()),
                "panels": len(db.list_panels()),
            },
        }

    @router.put("/system")
    async def update_system(request: Request):
        admin = auth.require_admin(request)
        require_csrf(request)
        body = await _read_json(request)
        try:
            updated = db.update_settings(
                site_title=body.get("site_title"),
                cooldown_seconds=body.get("cooldown_seconds"),
                default_quota_gb=body.get("default_quota_gb"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="system",
            action="system_update",
            status="success",
            message=f"Updated system settings (title='{updated['site_title']}', cooldown={updated['cooldown_seconds']}s)",
        )
        return {"ok": True, "settings": updated}

    return router
