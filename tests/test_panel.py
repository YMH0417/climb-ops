"""Comprehensive end-to-end tests for Climb Ops v2 (setup, migration, RBAC, encryption, adapters, CJK=0)."""

from __future__ import annotations

import pathlib
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

from app import create_app
from core.auth import hash_password
from core.crypto import generate_rsa_keypair, parse_oci_config_preview

CSRF = {"X-Requested-With": "XMLHttpRequest"}


class PanelV2TestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.missing_cfg = self.root / "no_config.yaml"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _fresh_client(self) -> TestClient:
        app = create_app(
            data_dir=self.data_dir,
            legacy_config_path=self.missing_cfg,
            legacy_history_path=self.root / "no_history.db",
        )
        return TestClient(app)

    def test_01_setup_wizard_and_lock(self) -> None:
        client = self._fresh_client()
        r = client.get("/", follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "/setup")

        r_setup = client.get("/setup")
        self.assertEqual(r_setup.status_code, 200)
        self.assertIn("Initialize Console", r_setup.text)

        r_init = client.post(
            "/api/setup/initialize",
            headers=CSRF,
            json={
                "site_title": "Test Ops · Console",
                "username": "admin@test.local",
                "display_name": "Root Admin",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(r_init.status_code, 200)
        self.assertEqual(r_init.json()["user"]["role"], "admin")

        # Re-initializing must fail with 409
        r_again = client.post(
            "/api/setup/initialize",
            headers=CSRF,
            json={"username": "hacker", "password": "StrongPassword123!"},
        )
        self.assertEqual(r_again.status_code, 409)

        # Already authenticated via setup cookie
        r_dash = client.get("/")
        self.assertEqual(r_dash.status_code, 200)
        self.assertIn("Test Ops", r_dash.text)

    def test_02_legacy_migration_from_yaml_and_history(self) -> None:
        priv_pem, _, fp = generate_rsa_keypair()
        key_file = self.root / "shared.pem"
        key_file.write_text(priv_pem, encoding="utf-8")

        legacy_cfg = self.root / "config.yaml"
        legacy_cfg.write_text(
            yaml.safe_dump(
                {
                    "site": {"title": "Migrated Ops", "cooldown_seconds": 45},
                    "auth": {
                        "username": "owner@example.com",
                        "password_hash": hash_password("LegacyPass99!"),
                        "session_secret": "a" * 64,
                    },
                    "xboard": {"container": "xboard-xboard-1"},
                    "nodes": [
                        {
                            "key": "de",
                            "name": "DE-Frankfurt",
                            "oci": {
                                "user": "ocid1.user.oc1..u1",
                                "tenancy": "ocid1.tenancy.oc1..t1",
                                "fingerprint": fp,
                                "region": "eu-frankfurt-1",
                                "key_file": str(key_file),
                                "private_ip_id": "ocid1.privateip.oc1.eu-frankfurt-1.p1",
                            },
                            "xboard_nodes": [{"type": "vless", "id": 1}],
                        },
                        {
                            "key": "us",
                            "name": "US-Chicago",
                            "oci": {
                                "user": "ocid1.user.oc1..u2",
                                "tenancy": "ocid1.tenancy.oc1..t2",
                                "fingerprint": fp,
                                "region": "us-chicago-1",
                                "key_file": str(key_file),
                                "private_ip_id": "ocid1.privateip.oc1.us-chicago-1.p2",
                            },
                            "xboard_nodes": [{"type": "vless", "id": 11}],
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

        hist_db = self.root / "history.db"
        conn = sqlite3.connect(str(hist_db))
        conn.execute(
            """CREATE TABLE history (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at INTEGER,
                node_key TEXT, node_name TEXT, action TEXT, old_ip TEXT,
                new_ip TEXT, status TEXT, duration_ms INTEGER, message TEXT
            )"""
        )
        conn.execute(
            "INSERT INTO history VALUES (NULL, 1797900000, 'de', 'DE-Frankfurt', 'rotate', '1.1.1.1', '2.2.2.2', 'success', 3100, 'Updated DE')"
        )
        conn.commit()
        conn.close()

        app = create_app(data_dir=self.data_dir, legacy_config_path=legacy_cfg, legacy_history_path=hist_db)
        self.assertTrue(app.state.migration_info["migrated"])
        self.assertEqual(app.state.migration_info["keys"], 1)  # deduplicated
        self.assertEqual(app.state.migration_info["nodes"], 2)
        self.assertEqual(app.state.migration_info["logs"], 1)

        client = TestClient(app)
        r_login = client.post(
            "/api/login",
            headers=CSRF,
            json={"username": "owner@example.com", "password": "LegacyPass99!"},
        )
        self.assertEqual(r_login.status_code, 200)

        keys = client.get("/api/admin/keys").json()["items"]
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0]["fingerprint"], fp)
        self.assertNotIn("private_key_pem", keys[0])
        self.assertIn("BEGIN PUBLIC KEY", keys[0]["public_key_pem"])

        # Raw DB must NOT contain plaintext private key
        raw_db_bytes = (self.data_dir / "panel.db").read_bytes()
        self.assertNotIn(b"BEGIN PRIVATE KEY", raw_db_bytes)

        # Idempotency check on second startup
        app2 = create_app(data_dir=self.data_dir, legacy_config_path=legacy_cfg, legacy_history_path=hist_db)
        self.assertFalse(app2.state.migration_info["migrated"])
        self.assertEqual(len(app2.state.db.list_nodes()), 2)

    def test_03_crud_rbac_scopes_and_session_invalidation(self) -> None:
        client = self._fresh_client()
        client.post(
            "/api/setup/initialize",
            headers=CSRF,
            json={"username": "admin", "password": "AdminPassword1!"},
        )

        # Generate keypair
        r_key = client.post("/api/admin/keys", headers=CSRF, json={"name": "Shared Key", "mode": "generate"})
        self.assertEqual(r_key.status_code, 200)
        key_item = r_key.json()["item"]
        key_id = key_item["id"]

        # Parse OCI config preview matches fingerprint automatically
        preview = (
            "[DEFAULT]\n"
            "user=ocid1.user.oc1..aaaa1\n"
            f"fingerprint={key_item['fingerprint']}\n"
            "tenancy=ocid1.tenancy.oc1..aaaa2\n"
            "region=eu-frankfurt-1\n"
            "key_file=<path> # ocid1.privateip.oc1.eu-frankfurt-1.aaaa3"
        )
        r_parse = client.post("/api/admin/oci/parse-config", headers=CSRF, json={"text": preview})
        self.assertEqual(r_parse.status_code, 200)
        self.assertEqual(r_parse.json()["parsed"]["matched_key_id"], key_id)
        self.assertEqual(r_parse.json()["parsed"]["private_ip_id"], "ocid1.privateip.oc1.eu-frankfurt-1.aaaa3")

        # Create remote API panel and verify secret masking + secret preservation on update
        r_panel = client.post(
            "/api/admin/panels",
            headers=CSRF,
            json={
                "name": "Remote Xboard",
                "type": "xboard_api",
                "config": {
                    "base_url": "https://airport.example.com",
                    "admin_path": "secret99",
                    "api_version": "v1",
                    "auth_mode": "login",
                    "email": "boss@example.com",
                    "password": "SuperSecretPanelPassword",
                },
            },
        )
        self.assertEqual(r_panel.status_code, 200)
        panel_item = r_panel.json()["item"]
        self.assertTrue(panel_item["config"]["has_password"])
        self.assertNotIn("password", panel_item["config"])

        # Update panel with blank password preserves stored password
        r_upd_p = client.put(
            f"/api/admin/panels/{panel_item['id']}",
            headers=CSRF,
            json={
                "name": "Remote Xboard Renamed",
                "type": "xboard_api",
                "config": {
                    "base_url": "https://airport.example.com",
                    "admin_path": "secret99",
                    "auth_mode": "login",
                    "email": "boss@example.com",
                    "password": "",
                },
            },
        )
        self.assertEqual(r_upd_p.status_code, 200)
        full_p = client.app.state.db.get_panel(panel_item["id"], include_secrets=True)
        self.assertEqual(full_p["config"]["password"], "SuperSecretPanelPassword")

        # Create 2 nodes: Node A (bound to panel) and Node B (OCI-only)
        n1 = client.post(
            "/api/admin/nodes",
            headers=CSRF,
            json={
                "name": "DE-Node",
                "oci_key_id": key_id,
                "oci_user_ocid": "ocid1.user.1",
                "oci_tenancy_ocid": "ocid1.tenancy.1",
                "oci_region": "eu-frankfurt-1",
                "oci_private_ip_ocid": "ocid1.privateip.1",
                "panel_id": panel_item["id"],
                "panel_bindings": [{"type": "vless", "id": 1}],
            },
        ).json()["item"]

        n2 = client.post(
            "/api/admin/nodes",
            headers=CSRF,
            json={
                "name": "SG-Standalone",
                "oci_key_id": key_id,
                "oci_user_ocid": "ocid1.user.2",
                "oci_tenancy_ocid": "ocid1.tenancy.2",
                "oci_region": "ap-singapore-2",
                "oci_private_ip_ocid": "ocid1.privateip.2",
                "panel_id": None,
            },
        ).json()["item"]

        # Cannot delete OCI key while nodes reference it
        self.assertEqual(client.delete(f"/api/admin/keys/{key_id}", headers=CSRF).status_code, 400)

        # Anti-lockout: cannot disable or delete last admin
        admin_id = client.get("/api/me").json()["user"]["id"]
        self.assertEqual(client.put(f"/api/admin/users/{admin_id}", headers=CSRF, json={"is_active": False}).status_code, 400)
        self.assertEqual(client.put(f"/api/admin/users/{admin_id}", headers=CSRF, json={"role": "operator"}).status_code, 400)
        self.assertEqual(client.delete(f"/api/admin/users/{admin_id}", headers=CSRF).status_code, 400)

        # Create scoped Operator (only n1) and scoped Viewer (only n1)
        op = client.post(
            "/api/admin/users",
            headers=CSRF,
            json={
                "username": "op1",
                "password": "OpPassword123!",
                "role": "operator",
                "all_nodes": False,
                "node_ids": [n1["id"]],
            },
        ).json()["item"]

        vw = client.post(
            "/api/admin/users",
            headers=CSRF,
            json={
                "username": "viewer1",
                "password": "VwPassword123!",
                "role": "viewer",
                "all_nodes": False,
                "node_ids": [n1["id"]],
            },
        ).json()["item"]

        # Mock runtime.inspect_node so tests don't hit live OCI network
        fake_inspect = lambda rec, force_quota=False: {
            "id": rec["id"],
            "key": rec["slug"],
            "name": rec["name"],
            "region": rec["oci_region"],
            "oci": {"ip": "1.2.3.4", "lifetime": "RESERVED", "state": "ASSIGNED", "private_ip": "10.0.0.1", "error": None},
            "quota": {"month": "2026-12", "used_gb": 10.0, "limit_gb": 10000.0, "remaining_gb": 9990.0, "overage_gb": 0.0, "percent": 0.1, "skus": [], "fetched_at": 0, "error": None, "error_code": None, "cached": False},
            "has_panel": bool(rec.get("panel_id")),
            "xboard_nodes": [],
            "xboard_error": None,
            "in_sync": True,
            "busy": False,
            "active_job_id": None,
            "cooldown_left": 0,
        }

        with patch.object(client.app.state.runtime, "inspect_node", side_effect=fake_inspect):
            # Test Operator access
            op_client = TestClient(client.app)
            self.assertEqual(op_client.post("/api/login", headers=CSRF, json={"username": "op1", "password": "OpPassword123!"}).status_code, 200)
            op_nodes = op_client.get("/api/nodes").json()["nodes"]
            self.assertEqual([x["id"] for x in op_nodes], [n1["id"]])
            self.assertTrue(op_nodes[0]["can_operate"])
            # Operator blocked on out-of-scope node n2 and all admin endpoints
            self.assertEqual(op_client.post(f"/api/nodes/{n2['id']}/rotate", headers=CSRF).status_code, 403)
            self.assertEqual(op_client.get("/api/admin/users").status_code, 403)
            self.assertEqual(op_client.get("/api/admin/keys").status_code, 403)

            # Test Viewer access
            vw_client = TestClient(client.app)
            self.assertEqual(vw_client.post("/api/login", headers=CSRF, json={"username": "viewer1", "password": "VwPassword123!"}).status_code, 200)
            vw_nodes = vw_client.get("/api/nodes").json()["nodes"]
            self.assertEqual([x["id"] for x in vw_nodes], [n1["id"]])
            self.assertFalse(vw_nodes[0]["can_operate"])
            self.assertEqual(vw_client.post(f"/api/nodes/{n1['id']}/rotate", headers=CSRF).status_code, 403)
            self.assertEqual(vw_client.post(f"/api/nodes/{n1['id']}/sync", headers=CSRF).status_code, 403)
            self.assertEqual(vw_client.get("/api/admin/panels").status_code, 403)

            # Admin disables op1 -> op1's existing cookie is IMMEDIATELY invalidated!
            self.assertEqual(client.put(f"/api/admin/users/{op['id']}", headers=CSRF, json={"is_active": False}).status_code, 200)
            self.assertEqual(op_client.get("/api/nodes").status_code, 401)

            # Self-service password change invalidates old cookie on viewer1
            old_cookie = dict(vw_client.cookies)
            self.assertEqual(
                vw_client.post(
                    "/api/me/password",
                    headers=CSRF,
                    json={"current_password": "VwPassword123!", "new_password": "NewVwPassword99!"},
                ).status_code,
                200,
            )
            # New session in vw_client still works
            self.assertEqual(vw_client.get("/api/me").status_code, 200)
            # Replaying old cookie fails with 401
            stale_client = TestClient(client.app, cookies=old_cookie)
            self.assertEqual(stale_client.get("/api/me").status_code, 401)

        # Clean up unused nodes & delete key
        self.assertEqual(client.delete(f"/api/admin/nodes/{n1['id']}", headers=CSRF).status_code, 200)
        self.assertEqual(client.delete(f"/api/admin/nodes/{n2['id']}", headers=CSRF).status_code, 200)
        self.assertEqual(client.delete(f"/api/admin/keys/{key_id}", headers=CSRF).status_code, 200)

    def test_04_history_filtering_and_rbac_isolation(self) -> None:
        client = self._fresh_client()
        client.post(
            "/api/setup/initialize",
            headers=CSRF,
            json={"username": "admin", "password": "AdminPassword1!"},
        )
        key_id = client.post("/api/admin/keys", headers=CSRF, json={"name": "K1", "mode": "generate"}).json()["item"]["id"]
        n1 = client.post(
            "/api/admin/nodes",
            headers=CSRF,
            json={"name": "DE-Node", "oci_key_id": key_id, "oci_user_ocid": "u1", "oci_tenancy_ocid": "t1", "oci_region": "eu-frankfurt-1", "oci_private_ip_ocid": "p1"},
        ).json()["item"]
        n2 = client.post(
            "/api/admin/nodes",
            headers=CSRF,
            json={"name": "SG-Node", "oci_key_id": key_id, "oci_user_ocid": "u2", "oci_tenancy_ocid": "t2", "oci_region": "ap-singapore-2", "oci_private_ip_ocid": "p2"},
        ).json()["item"]

        db = client.app.state.db
        db.add_audit(actor_username="admin", target_type="node", node_id=n1["id"], node_key=n1["slug"], node_name="DE-Node", action="rotate", old_ip="1.1.1.1", new_ip="2.2.2.2", status="success", duration_ms=3000, message="Updated DE")
        db.add_audit(actor_username="op1", target_type="node", node_id=n1["id"], node_key=n1["slug"], node_name="DE-Node", action="sync", old_ip="2.2.2.2", new_ip="2.2.2.2", status="error", duration_ms=900, message="Timeout syncing DE")
        db.add_audit(actor_username="admin", target_type="node", node_id=n2["id"], node_key=n2["slug"], node_name="SG-Node", action="rotate", old_ip="3.3.3.3", new_ip="4.4.4.4", status="warning", duration_ms=4200, message="Old IP cleanup warning")

        # Admin filters: action, status, node_id, search query
        r_rot = client.get("/api/history?action=rotate").json()
        self.assertEqual(r_rot["total"], 2)
        r_err = client.get("/api/history?status=error").json()
        self.assertEqual(r_err["total"], 1)
        self.assertEqual(r_err["items"][0]["action"], "sync")
        r_q = client.get("/api/history?q=4.4.4.4").json()
        self.assertEqual(r_q["total"], 1)
        self.assertEqual(r_q["items"][0]["node_name"], "SG-Node")
        r_adm = client.get("/api/history?action=admin").json()
        self.assertGreaterEqual(r_adm["total"], 3)  # setup + key + 2 node_create

        # Scoped Operator cannot see admin events or out-of-scope node n2 even via explicit filters
        client.post(
            "/api/admin/users",
            headers=CSRF,
            json={"username": "op1", "password": "OpPassword123!", "role": "operator", "all_nodes": False, "node_ids": [n1["id"]]},
        )
        op_client = TestClient(client.app)
        op_client.post("/api/login", headers=CSRF, json={"username": "op1", "password": "OpPassword123!"})
        op_all = op_client.get("/api/history").json()
        self.assertEqual(op_all["total"], 2)
        self.assertTrue(all(it["node_id"] == n1["id"] for it in op_all["items"]))
        self.assertEqual(op_client.get(f"/api/history?node_id={n2['id']}").json()["total"], 0)
        self.assertEqual(op_client.get("/api/history?action=admin").json()["total"], 0)

    def test_05_ping_endpoint_validation_and_rbac(self) -> None:
        from services.probe import validate_public_ip

        self.assertEqual(validate_public_ip("8.8.8.8"), "8.8.8.8")
        with self.assertRaises(ValueError):
            validate_public_ip("10.0.0.5")
        with self.assertRaises(ValueError):
            validate_public_ip("127.0.0.1")

        client = self._fresh_client()
        client.post("/api/setup/initialize", headers=CSRF, json={"username": "admin", "password": "AdminPassword1!"})
        key_id = client.post("/api/admin/keys", headers=CSRF, json={"name": "K1", "mode": "generate"}).json()["item"]["id"]
        n1 = client.post("/api/admin/nodes", headers=CSRF, json={"name": "N1", "oci_key_id": key_id, "oci_user_ocid": "u1", "oci_tenancy_ocid": "t1", "oci_region": "eu-frankfurt-1", "oci_private_ip_ocid": "p1"}).json()["item"]
        n2 = client.post("/api/admin/nodes", headers=CSRF, json={"name": "N2", "oci_key_id": key_id, "oci_user_ocid": "u2", "oci_tenancy_ocid": "t2", "oci_region": "ap-singapore-2", "oci_private_ip_ocid": "p2"}).json()["item"]

        client.post("/api/admin/users", headers=CSRF, json={"username": "vw", "password": "VwPassword123!", "role": "viewer", "all_nodes": False, "node_ids": [n1["id"]]})
        vw_client = TestClient(client.app)
        vw_client.post("/api/login", headers=CSRF, json={"username": "vw", "password": "VwPassword123!"})
        # Viewer cannot ping out-of-scope node n2
        self.assertEqual(vw_client.post(f"/api/nodes/{n2['id']}/ping", headers=CSRF).status_code, 403)

    def test_06_zero_cjk_in_application_code(self) -> None:
        base = pathlib.Path(__file__).resolve().parent.parent
        cjk = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")
        targets = (
            list(base.glob("*.py"))
            + list((base / "core").glob("*.py"))
            + list((base / "services").rglob("*.py"))
            + list((base / "routes").glob("*.py"))
            + list((base / "templates").glob("*.html"))
            + list((base / "static").glob("*.css"))
            + list((base / "static").glob("*.js"))
        )
        hits = []
        for p in targets:
            txt = p.read_text(encoding="utf-8")
            if cjk.search(txt):
                hits.append(str(p.relative_to(base)))
        self.assertEqual(hits, [], f"Found stray CJK in: {hits}")


if __name__ == "__main__":
    unittest.main()
