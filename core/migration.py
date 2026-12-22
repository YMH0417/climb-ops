"""Idempotent first-boot migration from legacy v1 config.yaml + history.db into panel.db."""

from __future__ import annotations

import pathlib
import sqlite3
from typing import Any, Optional

import yaml

from core.db import Database


def maybe_migrate_legacy(
    db: Database,
    base_dir: pathlib.Path,
    legacy_config_path: Optional[pathlib.Path] = None,
    legacy_history_path: Optional[pathlib.Path] = None,
) -> dict[str, Any]:
    """Import v1 config.yaml & history.db once if the new SQLite DB has no users yet."""
    if db.count_users() > 0:
        return {"migrated": False, "reason": "already_initialized"}

    cfg_path = legacy_config_path or (base_dir / "config.yaml")
    if not cfg_path.exists():
        return {"migrated": False, "reason": "no_legacy_config"}

    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    auth_cfg = cfg.get("auth") or {}
    username = str(auth_cfg.get("username") or "").strip()
    pw_hash = str(auth_cfg.get("password_hash") or "").strip()
    if not username or not pw_hash:
        return {"migrated": False, "reason": "incomplete_legacy_auth"}

    site_cfg = cfg.get("site") or {}
    db.update_settings(
        site_title=str(site_cfg.get("title") or "Climb Ops · OCI IP Console"),
        cooldown_seconds=int(site_cfg.get("cooldown_seconds", 30)),
        session_secret=str(auth_cfg["session_secret"]) if auth_cfg.get("session_secret") else None,
        initialized=True,
    )

    admin_user = db.create_user(
        username=username,
        password_hash=pw_hash,
        role="admin",
        display_name="Administrator",
        all_nodes=True,
        is_active=True,
    )

    # Create Local Xboard Docker integration if configured or referenced
    xb_cfg = cfg.get("xboard") or {}
    container_name = str(xb_cfg.get("container") or "xboard-xboard-1").strip()
    panel_id: Optional[int] = None
    legacy_nodes = cfg.get("nodes") or []
    if container_name or any(n.get("xboard_nodes") for n in legacy_nodes):
        panel = db.create_panel(
            name="Local Xboard",
            panel_type="xboard_docker",
            config={"container": container_name or "xboard-xboard-1"},
            is_enabled=True,
        )
        panel_id = int(panel["id"])

    # Import deduplicated OCI private keys
    key_id_by_path: dict[str, int] = {}
    key_idx = 1
    slug_to_node_id: dict[str, int] = {}

    for order, n in enumerate(legacy_nodes):
        oci_cfg = n.get("oci") or {}
        kf_raw = str(oci_cfg.get("key_file") or "").strip()
        if not kf_raw:
            continue
        kf_path = pathlib.Path(kf_raw)
        if not kf_path.is_absolute():
            kf_path = base_dir / kf_path
        resolved_key = str(kf_path.resolve()) if kf_path.exists() else kf_raw
        if resolved_key not in key_id_by_path:
            pem_text = kf_path.read_text(encoding="utf-8")
            key_name = "Primary OCI Key" if key_idx == 1 else f"OCI Key #{key_idx}"
            key_rec = db.create_oci_key(name=key_name, private_key_pem=pem_text)
            key_id_by_path[resolved_key] = int(key_rec["id"])
            key_idx += 1

        xb_bindings = n.get("xboard_nodes") or []
        created_node = db.create_node(
            slug=str(n.get("key") or ""),
            name=str(n.get("name") or n.get("key") or f"Node-{order + 1}"),
            sort_order=order,
            oci_key_id=key_id_by_path[resolved_key],
            oci_user_ocid=str(oci_cfg["user"]),
            oci_tenancy_ocid=str(oci_cfg["tenancy"]),
            oci_region=str(oci_cfg["region"]),
            oci_private_ip_ocid=str(oci_cfg["private_ip_id"]),
            oci_compartment_ocid=oci_cfg.get("compartment_id"),
            quota_limit_gb=float(n.get("quota_limit_gb", 10000.0)),
            panel_id=panel_id if xb_bindings else None,
            panel_bindings=xb_bindings if xb_bindings else [],
        )
        slug_to_node_id[created_node["slug"]] = int(created_node["id"])

    # Migrate legacy history.db rows
    hist_path = legacy_history_path or (base_dir / "data" / "history.db")
    migrated_logs = 0
    if hist_path.exists():
        try:
            conn = sqlite3.connect(str(hist_path))
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM history ORDER BY id ASC").fetchall()
            conn.close()
            for r in rows:
                nkey = str(r["node_key"] or "")
                db.add_audit(
                    created_at=int(r["created_at"]),
                    actor_user_id=admin_user["id"],
                    actor_username=admin_user["username"],
                    target_type="node",
                    node_id=slug_to_node_id.get(nkey),
                    node_key=nkey,
                    node_name=str(r["node_name"] or ""),
                    action=str(r["action"] or "rotate"),
                    old_ip=r["old_ip"],
                    new_ip=r["new_ip"],
                    status=str(r["status"] or "success"),
                    duration_ms=int(r["duration_ms"] or 0),
                    message=str(r["message"] or ""),
                )
                migrated_logs += 1
        except Exception:
            pass

    return {
        "migrated": True,
        "admin": admin_user["username"],
        "keys": len(key_id_by_path),
        "nodes": len(slug_to_node_id),
        "logs": migrated_logs,
    }
