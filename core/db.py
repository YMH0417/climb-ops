"""SQLite database schema and encrypted repository layer."""

from __future__ import annotations

import json
import pathlib
import re
import secrets
import sqlite3
import threading
import time
from typing import Any, Optional

from core.crypto import MasterKeyManager, validate_private_key_pem

VALID_ROLES = {"admin", "operator", "viewer"}
VALID_PANEL_TYPES = {"xboard_docker", "xboard_api"}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")


def normalize_slug(value: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", value.strip().lower()).strip("-_")
    if not s:
        s = f"node-{secrets.token_hex(3)}"
    return s[:48]


class Database:
    def __init__(self, db_path: pathlib.Path, crypto: MasterKeyManager):
        self.db_path = pathlib.Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.crypto = crypto
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS system_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS oci_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    fingerprint TEXT NOT NULL,
                    public_key_pem TEXT NOT NULL,
                    private_key_enc TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS panel_integrations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    type TEXT NOT NULL CHECK(type IN ('xboard_docker', 'xboard_api')),
                    config_enc TEXT NOT NULL,
                    is_enabled INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    oci_key_id INTEGER NOT NULL REFERENCES oci_keys(id) ON DELETE RESTRICT,
                    oci_user_ocid TEXT NOT NULL,
                    oci_tenancy_ocid TEXT NOT NULL,
                    oci_region TEXT NOT NULL,
                    oci_private_ip_ocid TEXT NOT NULL,
                    oci_compartment_ocid TEXT,
                    quota_limit_gb REAL NOT NULL DEFAULT 10000.0,
                    panel_id INTEGER REFERENCES panel_integrations(id) ON DELETE SET NULL,
                    panel_bindings_json TEXT NOT NULL DEFAULT '[]',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'operator', 'viewer')),
                    all_nodes INTEGER NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    token_version INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    last_login_at INTEGER
                );

                CREATE TABLE IF NOT EXISTS user_node_scopes (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
                    PRIMARY KEY (user_id, node_id)
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at INTEGER NOT NULL,
                    actor_user_id INTEGER,
                    actor_username TEXT NOT NULL DEFAULT 'system',
                    client_ip TEXT NOT NULL DEFAULT '',
                    target_type TEXT NOT NULL DEFAULT 'node',
                    node_id INTEGER,
                    node_key TEXT NOT NULL DEFAULT '',
                    node_name TEXT NOT NULL DEFAULT '',
                    action TEXT NOT NULL,
                    old_ip TEXT,
                    new_ip TEXT,
                    status TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(id DESC);
                CREATE INDEX IF NOT EXISTS idx_audit_node ON audit_logs(node_id);
                """
            )
            defaults = {
                "site_title": "Climb Ops · OCI IP Console",
                "cooldown_seconds": "30",
                "default_quota_gb": "10000",
                "session_secret": secrets.token_hex(32),
                "initialized": "0",
            }
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO system_settings (key, value) VALUES (?, ?)",
                    (k, v),
                )
            conn.commit()

    # ---------- System Settings ----------

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def get_all_settings(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM system_settings").fetchall()
            raw = {r["key"]: r["value"] for r in rows}
        return {
            "site_title": raw.get("site_title", "Climb Ops · OCI IP Console"),
            "cooldown_seconds": int(raw.get("cooldown_seconds", "30")),
            "default_quota_gb": float(raw.get("default_quota_gb", "10000")),
            "initialized": raw.get("initialized", "0") == "1",
        }

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO system_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
            conn.commit()

    def update_settings(
        self,
        *,
        site_title: Optional[str] = None,
        cooldown_seconds: Optional[int] = None,
        default_quota_gb: Optional[float] = None,
        initialized: Optional[bool] = None,
        session_secret: Optional[str] = None,
    ) -> dict[str, Any]:
        updates: dict[str, str] = {}
        if site_title is not None:
            t = site_title.strip()
            if not t:
                raise ValueError("Site title cannot be empty")
            updates["site_title"] = t[:80]
        if cooldown_seconds is not None:
            c = int(cooldown_seconds)
            if c < 0 or c > 3600:
                raise ValueError("Cooldown must be between 0 and 3600 seconds")
            updates["cooldown_seconds"] = str(c)
        if default_quota_gb is not None:
            q = float(default_quota_gb)
            if q <= 0 or q > 1_000_000:
                raise ValueError("Default monthly quota must be greater than 0 GB")
            updates["default_quota_gb"] = str(q)
        if initialized is not None:
            updates["initialized"] = "1" if initialized else "0"
        if session_secret is not None:
            updates["session_secret"] = session_secret

        if updates:
            with self._lock, self._connect() as conn:
                for k, v in updates.items():
                    conn.execute(
                        "INSERT INTO system_settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (k, v),
                    )
                conn.commit()
        return self.get_all_settings()

    def is_initialized(self) -> bool:
        return self.count_users() > 0

    # ---------- Users & RBAC Scopes ----------

    def count_users(self) -> int:
        with self._lock, self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def _hydrate_user(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["all_nodes"] = bool(d["all_nodes"])
        d["is_active"] = bool(d["is_active"])
        scopes = conn.execute(
            "SELECT node_id FROM user_node_scopes WHERE user_id = ? ORDER BY node_id",
            (d["id"],),
        ).fetchall()
        d["node_ids"] = [int(r["node_id"]) for r in scopes]
        return d

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
            out = []
            for r in rows:
                u = self._hydrate_user(conn, r)
                u.pop("password_hash", None)
                out.append(u)
            return out

    def get_user_by_id(self, user_id: int, include_hash: bool = False) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                return None
            u = self._hydrate_user(conn, row)
            if not include_hash:
                u.pop("password_hash", None)
            return u

    def get_user_by_username(self, username: str, include_hash: bool = False) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
            if not row:
                return None
            u = self._hydrate_user(conn, row)
            if not include_hash:
                u.pop("password_hash", None)
            return u

    def create_user(
        self,
        *,
        username: str,
        password_hash: str,
        role: str,
        display_name: str = "",
        all_nodes: bool = False,
        node_ids: Optional[list[int]] = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        uname = username.strip()
        if not uname or len(uname) > 80:
            raise ValueError("Username must be 1–80 characters")
        if role not in VALID_ROLES:
            raise ValueError(f"Invalid role: {role}")
        eff_all = True if role == "admin" else bool(all_nodes)
        now = int(time.time())
        with self._lock, self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO users (username, display_name, password_hash, role, all_nodes, is_active, token_version, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (uname, display_name.strip()[:80], password_hash, role, 1 if eff_all else 0, 1 if is_active else 0, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Username '{uname}' already exists") from exc
            uid = int(cur.lastrowid)
            if not eff_all and node_ids:
                for nid in sorted(set(int(x) for x in node_ids)):
                    conn.execute(
                        "INSERT OR IGNORE INTO user_node_scopes (user_id, node_id) VALUES (?, ?)",
                        (uid, nid),
                    )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            u = self._hydrate_user(conn, row)
            u.pop("password_hash", None)
            return u

    def _active_admin_count(self, conn: sqlite3.Connection, exclude_user_id: Optional[int] = None) -> int:
        if exclude_user_id is not None:
            row = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                (exclude_user_id,),
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1").fetchone()
        return int(row[0])

    def update_user(
        self,
        user_id: int,
        *,
        display_name: Optional[str] = None,
        role: Optional[str] = None,
        all_nodes: Optional[bool] = None,
        node_ids: Optional[list[int]] = None,
        is_active: Optional[bool] = None,
        password_hash: Optional[str] = None,
        acting_user_id: Optional[int] = None,
    ) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                raise KeyError("User not found")
            cur_role = row["role"]
            cur_active = bool(row["is_active"])
            new_role = role if role is not None else cur_role
            if new_role not in VALID_ROLES:
                raise ValueError(f"Invalid role: {new_role}")
            new_active = is_active if is_active is not None else cur_active

            if acting_user_id == user_id and not new_active:
                raise ValueError("Cannot disable your own signed-in account")
            if cur_role == "admin" and cur_active and (new_role != "admin" or not new_active):
                if self._active_admin_count(conn, exclude_user_id=user_id) == 0:
                    raise ValueError("Cannot demote or disable the last active administrator")

            new_disp = display_name.strip()[:80] if display_name is not None else row["display_name"]
            new_all = True if new_role == "admin" else (bool(all_nodes) if all_nodes is not None else bool(row["all_nodes"]))
            bump_tv = (
                password_hash is not None
                or new_role != cur_role
                or new_active != cur_active
            )
            new_tv = int(row["token_version"]) + (1 if bump_tv else 0)
            new_hash = password_hash if password_hash is not None else row["password_hash"]

            conn.execute(
                """
                UPDATE users
                SET display_name = ?, role = ?, all_nodes = ?, is_active = ?, password_hash = ?, token_version = ?
                WHERE id = ?
                """,
                (new_disp, new_role, 1 if new_all else 0, 1 if new_active else 0, new_hash, new_tv, user_id),
            )

            if new_all:
                conn.execute("DELETE FROM user_node_scopes WHERE user_id = ?", (user_id,))
            elif node_ids is not None:
                conn.execute("DELETE FROM user_node_scopes WHERE user_id = ?", (user_id,))
                for nid in sorted(set(int(x) for x in node_ids)):
                    conn.execute(
                        "INSERT OR IGNORE INTO user_node_scopes (user_id, node_id) VALUES (?, ?)",
                        (user_id, nid),
                    )
            conn.commit()
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            u = self._hydrate_user(conn, updated)
            u.pop("password_hash", None)
            return u

    def delete_user(self, user_id: int, *, acting_user_id: Optional[int] = None) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                raise KeyError("User not found")
            if acting_user_id == user_id:
                raise ValueError("Cannot delete your own signed-in account")
            if row["role"] == "admin" and bool(row["is_active"]):
                if self._active_admin_count(conn, exclude_user_id=user_id) == 0:
                    raise ValueError("Cannot delete the last active administrator")
            snap = {"id": row["id"], "username": row["username"], "role": row["role"]}
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
            return snap

    def touch_user_login(self, user_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (int(time.time()), user_id))
            conn.commit()

    # ---------- OCI Keys ----------

    def list_oci_keys(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT k.id, k.name, k.fingerprint, k.public_key_pem, k.created_at,
                       COUNT(n.id) AS node_count
                FROM oci_keys k
                LEFT JOIN nodes n ON n.oci_key_id = k.id
                GROUP BY k.id
                ORDER BY k.id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_oci_key(self, key_id: int, include_private: bool = False) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM oci_keys WHERE id = ?", (key_id,)).fetchone()
            if not row:
                return None
            d = {
                "id": row["id"],
                "name": row["name"],
                "fingerprint": row["fingerprint"],
                "public_key_pem": row["public_key_pem"],
                "created_at": row["created_at"],
            }
            if include_private:
                d["private_key_pem"] = self.crypto.decrypt(row["private_key_enc"])
            return d

    def create_oci_key(self, *, name: str, private_key_pem: str) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("Key name must be 1–80 characters")
        norm_priv, pub_pem, fingerprint = validate_private_key_pem(private_key_pem)
        enc = self.crypto.encrypt(norm_priv)
        now = int(time.time())
        with self._lock, self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO oci_keys (name, fingerprint, public_key_pem, private_key_enc, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (clean_name, fingerprint, pub_pem, enc, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"OCI key '{clean_name}' already exists") from exc
            conn.commit()
            return {
                "id": int(cur.lastrowid),
                "name": clean_name,
                "fingerprint": fingerprint,
                "public_key_pem": pub_pem,
                "created_at": now,
                "node_count": 0,
            }

    def rename_oci_key(self, key_id: int, name: str) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("Key name must be 1–80 characters")
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM oci_keys WHERE id = ?", (key_id,)).fetchone()
            if not row:
                raise KeyError("OCI key not found")
            try:
                conn.execute("UPDATE oci_keys SET name = ? WHERE id = ?", (clean_name, key_id))
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"OCI key '{clean_name}' already exists") from exc
            conn.commit()
        return self.get_oci_key(key_id)  # type: ignore[return-value]

    def delete_oci_key(self, key_id: int) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id, name, fingerprint FROM oci_keys WHERE id = ?", (key_id,)).fetchone()
            if not row:
                raise KeyError("OCI key not found")
            used = int(conn.execute("SELECT COUNT(*) FROM nodes WHERE oci_key_id = ?", (key_id,)).fetchone()[0])
            if used > 0:
                raise ValueError(f"Cannot delete key '{row['name']}': still assigned to {used} node(s)")
            conn.execute("DELETE FROM oci_keys WHERE id = ?", (key_id,))
            conn.commit()
            return dict(row)

    # ---------- Panel Integrations ----------

    @staticmethod
    def _mask_panel_config(panel_type: str, cfg: dict[str, Any]) -> dict[str, Any]:
        if panel_type == "xboard_docker":
            return {"container": str(cfg.get("container") or "xboard-xboard-1")}
        return {
            "base_url": str(cfg.get("base_url") or ""),
            "admin_path": str(cfg.get("admin_path") or ""),
            "api_version": str(cfg.get("api_version") or "v1"),
            "auth_mode": str(cfg.get("auth_mode") or "login"),
            "email": str(cfg.get("email") or ""),
            "has_password": bool(cfg.get("password")),
            "has_token": bool(cfg.get("auth_token")),
            "verify_ssl": bool(cfg.get("verify_ssl", True)),
        }

    def list_panels(self, include_secrets: bool = False) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.*, COUNT(n.id) AS node_count
                FROM panel_integrations p
                LEFT JOIN nodes n ON n.panel_id = p.id
                GROUP BY p.id
                ORDER BY p.id ASC
                """
            ).fetchall()
            out = []
            for r in rows:
                cfg = json.loads(self.crypto.decrypt(r["config_enc"]))
                out.append(
                    {
                        "id": r["id"],
                        "name": r["name"],
                        "type": r["type"],
                        "is_enabled": bool(r["is_enabled"]),
                        "node_count": int(r["node_count"]),
                        "config": cfg if include_secrets else self._mask_panel_config(r["type"], cfg),
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                    }
                )
            return out

    def get_panel(self, panel_id: int, include_secrets: bool = False) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM panel_integrations WHERE id = ?", (panel_id,)).fetchone()
            if not row:
                return None
            cfg = json.loads(self.crypto.decrypt(row["config_enc"]))
            return {
                "id": row["id"],
                "name": row["name"],
                "type": row["type"],
                "is_enabled": bool(row["is_enabled"]),
                "config": cfg if include_secrets else self._mask_panel_config(row["type"], cfg),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }

    @staticmethod
    def _validate_panel_config(panel_type: str, cfg: dict[str, Any], existing: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        if panel_type not in VALID_PANEL_TYPES:
            raise ValueError(f"Unsupported panel type: {panel_type}")
        if panel_type == "xboard_docker":
            container = str(cfg.get("container") or "").strip()
            if not container:
                raise ValueError("Docker container name is required")
            if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$", container):
                raise ValueError("Invalid Docker container name")
            return {"container": container}

        # Remote Xboard / V2Board Admin API
        base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("Panel Base URL must start with http:// or https://")
        admin_path = str(cfg.get("admin_path") or "").strip().strip("/")
        if not admin_path:
            raise ValueError("Admin secure path is required")
        api_version = str(cfg.get("api_version") or "v1").strip().lower()
        if api_version not in ("v1", "v2"):
            api_version = "v1"
        auth_mode = str(cfg.get("auth_mode") or "login").strip().lower()
        if auth_mode not in ("login", "token"):
            auth_mode = "login"

        email = str(cfg.get("email") or "").strip()
        password = str(cfg.get("password") or "")
        auth_token = str(cfg.get("auth_token") or "").strip()

        if existing:
            if not password and existing.get("password"):
                password = str(existing["password"])
            if not auth_token and existing.get("auth_token"):
                auth_token = str(existing["auth_token"])

        if auth_mode == "login":
            if not email or not password:
                raise ValueError("Admin email and password are required for login auth mode")
        else:
            if not auth_token:
                raise ValueError("Authorization token is required for token auth mode")

        return {
            "base_url": base_url,
            "admin_path": admin_path,
            "api_version": api_version,
            "auth_mode": auth_mode,
            "email": email,
            "password": password,
            "auth_token": auth_token,
            "verify_ssl": bool(cfg.get("verify_ssl", True)),
        }

    def create_panel(self, *, name: str, panel_type: str, config: dict[str, Any], is_enabled: bool = True) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("Panel name must be 1–80 characters")
        clean_cfg = self._validate_panel_config(panel_type, config)
        enc = self.crypto.encrypt(json.dumps(clean_cfg))
        now = int(time.time())
        with self._lock, self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO panel_integrations (name, type, config_enc, is_enabled, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (clean_name, panel_type, enc, 1 if is_enabled else 0, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Panel '{clean_name}' already exists") from exc
            conn.commit()
            return self.get_panel(int(cur.lastrowid), include_secrets=False)  # type: ignore[return-value]

    def update_panel(
        self,
        panel_id: int,
        *,
        name: Optional[str] = None,
        panel_type: Optional[str] = None,
        config: Optional[dict[str, Any]] = None,
        is_enabled: Optional[bool] = None,
    ) -> dict[str, Any]:
        existing = self.get_panel(panel_id, include_secrets=True)
        if not existing:
            raise KeyError("Panel integration not found")
        new_name = (name.strip() if name is not None else existing["name"])
        if not new_name or len(new_name) > 80:
            raise ValueError("Panel name must be 1–80 characters")
        new_type = panel_type if panel_type is not None else existing["type"]
        base_existing_cfg = existing["config"] if new_type == existing["type"] else None
        new_cfg = self._validate_panel_config(new_type, config if config is not None else existing["config"], existing=base_existing_cfg)
        new_enabled = existing["is_enabled"] if is_enabled is None else bool(is_enabled)
        enc = self.crypto.encrypt(json.dumps(new_cfg))
        now = int(time.time())
        with self._lock, self._connect() as conn:
            try:
                conn.execute(
                    """
                    UPDATE panel_integrations
                    SET name = ?, type = ?, config_enc = ?, is_enabled = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_name, new_type, enc, 1 if new_enabled else 0, now, panel_id),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Panel '{new_name}' already exists") from exc
            conn.commit()
        return self.get_panel(panel_id, include_secrets=False)  # type: ignore[return-value]

    def delete_panel(self, panel_id: int) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id, name, type FROM panel_integrations WHERE id = ?", (panel_id,)).fetchone()
            if not row:
                raise KeyError("Panel integration not found")
            conn.execute("UPDATE nodes SET panel_id = NULL, panel_bindings_json = '[]' WHERE panel_id = ?", (panel_id,))
            conn.execute("DELETE FROM panel_integrations WHERE id = ?", (panel_id,))
            conn.commit()
            return dict(row)

    # ---------- Managed Nodes ----------

    @staticmethod
    def _clean_bindings(bindings: Any) -> list[dict[str, Any]]:
        if not bindings:
            return []
        if not isinstance(bindings, list):
            raise ValueError("Panel bindings must be a list")
        valid_types = {"vless", "vmess", "trojan", "hysteria", "shadowsocks"}
        cleaned: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for item in bindings:
            if not isinstance(item, dict):
                continue
            t = str(item.get("type") or "").strip().lower()
            try:
                nid = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            if t in valid_types and nid > 0 and (t, nid) not in seen:
                seen.add((t, nid))
                cleaned.append({"type": t, "id": nid})
        return cleaned

    def _row_to_node(self, row: sqlite3.Row, include_secrets: bool = False) -> dict[str, Any]:
        bindings = json.loads(row["panel_bindings_json"] or "[]")
        d: dict[str, Any] = {
            "id": int(row["id"]),
            "slug": row["slug"],
            "name": row["name"],
            "sort_order": int(row["sort_order"]),
            "oci_key_id": int(row["oci_key_id"]),
            "oci_key_name": row["oci_key_name"],
            "oci_fingerprint": row["oci_fingerprint"],
            "oci_user_ocid": row["oci_user_ocid"],
            "oci_tenancy_ocid": row["oci_tenancy_ocid"],
            "oci_region": row["oci_region"],
            "oci_private_ip_ocid": row["oci_private_ip_ocid"],
            "oci_compartment_ocid": row["oci_compartment_ocid"],
            "quota_limit_gb": float(row["quota_limit_gb"]),
            "panel_id": int(row["panel_id"]) if row["panel_id"] is not None else None,
            "panel_name": row["panel_name"],
            "panel_type": row["panel_type"],
            "panel_bindings": bindings,
            "created_at": int(row["created_at"]),
            "updated_at": int(row["updated_at"]),
        }
        if include_secrets:
            d["oci_private_key_pem"] = self.crypto.decrypt(row["private_key_enc"])
            if row["panel_id"] is not None and row["panel_config_enc"]:
                d["panel_config"] = json.loads(self.crypto.decrypt(row["panel_config_enc"]))
            else:
                d["panel_config"] = None
        return d

    def _node_select_sql(self) -> str:
        return """
            SELECT n.*,
                   k.name AS oci_key_name,
                   k.fingerprint AS oci_fingerprint,
                   k.private_key_enc AS private_key_enc,
                   p.name AS panel_name,
                   p.type AS panel_type,
                   p.config_enc AS panel_config_enc
            FROM nodes n
            JOIN oci_keys k ON k.id = n.oci_key_id
            LEFT JOIN panel_integrations p ON p.id = n.panel_id AND p.is_enabled = 1
        """

    def list_nodes(self, include_secrets: bool = False) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                self._node_select_sql() + " ORDER BY n.sort_order ASC, n.id ASC"
            ).fetchall()
            return [self._row_to_node(r, include_secrets=include_secrets) for r in rows]

    def get_node_by_id(self, node_id: int, include_secrets: bool = False) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                self._node_select_sql() + " WHERE n.id = ?",
                (node_id,),
            ).fetchone()
            return self._row_to_node(row, include_secrets=include_secrets) if row else None

    def get_node_by_slug(self, slug: str, include_secrets: bool = False) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                self._node_select_sql() + " WHERE n.slug = ?",
                (slug.strip(),),
            ).fetchone()
            return self._row_to_node(row, include_secrets=include_secrets) if row else None

    def create_node(
        self,
        *,
        name: str,
        oci_key_id: int,
        oci_user_ocid: str,
        oci_tenancy_ocid: str,
        oci_region: str,
        oci_private_ip_ocid: str,
        slug: Optional[str] = None,
        sort_order: int = 0,
        oci_compartment_ocid: Optional[str] = None,
        quota_limit_gb: Optional[float] = None,
        panel_id: Optional[int] = None,
        panel_bindings: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("Node name must be 1–80 characters")
        clean_slug = normalize_slug(slug if slug else clean_name)
        if not SLUG_RE.match(clean_slug):
            raise ValueError("Node key/slug must use lowercase letters, digits, hyphens, or underscores")
        for label, val in (
            ("OCI User OCID", oci_user_ocid),
            ("OCI Tenancy OCID", oci_tenancy_ocid),
            ("OCI Region", oci_region),
            ("OCI Private IP OCID", oci_private_ip_ocid),
        ):
            if not str(val or "").strip():
                raise ValueError(f"{label} is required")

        eff_quota = float(quota_limit_gb) if quota_limit_gb is not None else float(self.get_setting("default_quota_gb", "10000"))
        if eff_quota <= 0:
            raise ValueError("Monthly quota limit must be greater than 0 GB")

        clean_bindings = self._clean_bindings(panel_bindings) if panel_id is not None else []
        now = int(time.time())
        with self._lock, self._connect() as conn:
            if not conn.execute("SELECT id FROM oci_keys WHERE id = ?", (int(oci_key_id),)).fetchone():
                raise ValueError("Selected OCI key does not exist")
            if panel_id is not None:
                if not conn.execute("SELECT id FROM panel_integrations WHERE id = ?", (int(panel_id),)).fetchone():
                    raise ValueError("Selected panel integration does not exist")
            # Auto-uniquify slug if caller left slug blank
            final_slug = clean_slug
            if not slug:
                suffix = 2
                while conn.execute("SELECT id FROM nodes WHERE slug = ?", (final_slug,)).fetchone():
                    final_slug = f"{clean_slug[:42]}-{suffix}"
                    suffix += 1
            try:
                cur = conn.execute(
                    """
                    INSERT INTO nodes (
                        slug, name, sort_order, oci_key_id, oci_user_ocid, oci_tenancy_ocid,
                        oci_region, oci_private_ip_ocid, oci_compartment_ocid, quota_limit_gb,
                        panel_id, panel_bindings_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        final_slug,
                        clean_name,
                        int(sort_order),
                        int(oci_key_id),
                        oci_user_ocid.strip(),
                        oci_tenancy_ocid.strip(),
                        oci_region.strip(),
                        oci_private_ip_ocid.strip(),
                        (oci_compartment_ocid or "").strip() or None,
                        eff_quota,
                        int(panel_id) if panel_id is not None else None,
                        json.dumps(clean_bindings),
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Node slug '{final_slug}' already exists") from exc
            conn.commit()
            return self.get_node_by_id(int(cur.lastrowid), include_secrets=False)  # type: ignore[return-value]

    def update_node(self, node_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_node_by_id(node_id, include_secrets=False)
        if not existing:
            raise KeyError("Node not found")

        name = str(fields.get("name", existing["name"])).strip()
        if not name or len(name) > 80:
            raise ValueError("Node name must be 1–80 characters")
        slug = normalize_slug(str(fields.get("slug", existing["slug"])))
        sort_order = int(fields.get("sort_order", existing["sort_order"]))
        oci_key_id = int(fields.get("oci_key_id", existing["oci_key_id"]))
        oci_user_ocid = str(fields.get("oci_user_ocid", existing["oci_user_ocid"])).strip()
        oci_tenancy_ocid = str(fields.get("oci_tenancy_ocid", existing["oci_tenancy_ocid"])).strip()
        oci_region = str(fields.get("oci_region", existing["oci_region"])).strip()
        oci_private_ip_ocid = str(fields.get("oci_private_ip_ocid", existing["oci_private_ip_ocid"])).strip()
        comp_raw = fields.get("oci_compartment_ocid", existing["oci_compartment_ocid"])
        oci_compartment_ocid = str(comp_raw).strip() if comp_raw else None
        quota_limit_gb = float(fields.get("quota_limit_gb", existing["quota_limit_gb"]))
        if quota_limit_gb <= 0:
            raise ValueError("Monthly quota limit must be greater than 0 GB")

        panel_id_raw = fields.get("panel_id", existing["panel_id"])
        panel_id = int(panel_id_raw) if panel_id_raw not in (None, "", 0) else None
        bindings_raw = fields.get("panel_bindings", existing["panel_bindings"])
        clean_bindings = self._clean_bindings(bindings_raw) if panel_id is not None else []

        for label, val in (
            ("OCI User OCID", oci_user_ocid),
            ("OCI Tenancy OCID", oci_tenancy_ocid),
            ("OCI Region", oci_region),
            ("OCI Private IP OCID", oci_private_ip_ocid),
        ):
            if not val:
                raise ValueError(f"{label} is required")

        now = int(time.time())
        with self._lock, self._connect() as conn:
            if not conn.execute("SELECT id FROM oci_keys WHERE id = ?", (oci_key_id,)).fetchone():
                raise ValueError("Selected OCI key does not exist")
            if panel_id is not None:
                if not conn.execute("SELECT id FROM panel_integrations WHERE id = ?", (panel_id,)).fetchone():
                    raise ValueError("Selected panel integration does not exist")
            try:
                conn.execute(
                    """
                    UPDATE nodes SET
                        slug = ?, name = ?, sort_order = ?, oci_key_id = ?,
                        oci_user_ocid = ?, oci_tenancy_ocid = ?, oci_region = ?,
                        oci_private_ip_ocid = ?, oci_compartment_ocid = ?,
                        quota_limit_gb = ?, panel_id = ?, panel_bindings_json = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        slug,
                        name,
                        sort_order,
                        oci_key_id,
                        oci_user_ocid,
                        oci_tenancy_ocid,
                        oci_region,
                        oci_private_ip_ocid,
                        oci_compartment_ocid,
                        quota_limit_gb,
                        panel_id,
                        json.dumps(clean_bindings),
                        now,
                        node_id,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Node slug '{slug}' already exists") from exc
            conn.commit()
        return self.get_node_by_id(node_id, include_secrets=False)  # type: ignore[return-value]

    def delete_node(self, node_id: int) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id, slug, name FROM nodes WHERE id = ?", (node_id,)).fetchone()
            if not row:
                raise KeyError("Node not found")
            conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
            conn.commit()
            return dict(row)

    # ---------- Audit Logs ----------

    def add_audit(
        self,
        *,
        action: str,
        status: str,
        actor_user_id: Optional[int] = None,
        actor_username: str = "system",
        client_ip: str = "",
        target_type: str = "node",
        node_id: Optional[int] = None,
        node_key: str = "",
        node_name: str = "",
        old_ip: Optional[str] = None,
        new_ip: Optional[str] = None,
        duration_ms: int = 0,
        message: str = "",
        created_at: Optional[int] = None,
    ) -> int:
        ts = int(created_at) if created_at is not None else int(time.time())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_logs (
                    created_at, actor_user_id, actor_username, client_ip,
                    target_type, node_id, node_key, node_name,
                    action, old_ip, new_ip, status, duration_ms, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    actor_user_id,
                    actor_username,
                    client_ip,
                    target_type,
                    node_id,
                    node_key,
                    node_name,
                    action,
                    old_ip,
                    new_ip,
                    status,
                    int(duration_ms),
                    message,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_audits(
        self,
        *,
        limit: int = 30,
        include_admin_events: bool = True,
        allowed_node_ids: Optional[set[int]] = None,
        action_filter: str = "all",
        status_filter: str = "all",
        node_id_filter: Optional[int] = None,
        search_query: str = "",
    ) -> tuple[list[dict[str, Any]], int]:
        with self._lock, self._connect() as conn:
            clauses: list[str] = []
            params: list[Any] = []
            if not include_admin_events:
                clauses.append("target_type = 'node' AND action IN ('rotate', 'sync')")
            if allowed_node_ids is not None:
                if not allowed_node_ids:
                    return [], 0
                placeholders = ",".join("?" for _ in allowed_node_ids)
                clauses.append(f"node_id IN ({placeholders})")
                params.extend(sorted(allowed_node_ids))

            act = (action_filter or "all").strip().lower()
            if act == "rotate":
                clauses.append("action = 'rotate'")
            elif act == "sync":
                clauses.append("action = 'sync'")
            elif act == "admin":
                if not include_admin_events:
                    return [], 0
                clauses.append("(target_type != 'node' OR action NOT IN ('rotate', 'sync'))")

            st = (status_filter or "all").strip().lower()
            if st in ("success", "warning", "error"):
                clauses.append("status = ?")
                params.append(st)

            if node_id_filter is not None:
                if allowed_node_ids is not None and int(node_id_filter) not in allowed_node_ids:
                    return [], 0
                clauses.append("node_id = ?")
                params.append(int(node_id_filter))

            q = (search_query or "").strip().lower()
            if q:
                like = f"%{q}%"
                clauses.append(
                    "(LOWER(actor_username) LIKE ? OR LOWER(node_name) LIKE ? OR LOWER(node_key) LIKE ? "
                    "OR LOWER(COALESCE(old_ip, '')) LIKE ? OR LOWER(COALESCE(new_ip, '')) LIKE ? "
                    "OR LOWER(message) LIKE ? OR LOWER(action) LIKE ?)"
                )
                params.extend([like] * 7)

            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            total = int(conn.execute(f"SELECT COUNT(*) FROM audit_logs {where}", params).fetchone()[0])
            rows = conn.execute(
                f"SELECT * FROM audit_logs {where} ORDER BY id DESC LIMIT ?",
                [*params, int(limit)],
            ).fetchall()
            return [dict(r) for r in rows], total
