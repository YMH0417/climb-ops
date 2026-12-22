# Climb Ops v2 — General-Purpose OCI IP & Panel Console Design Spec

## Overview
Upgrade the single-user YAML-based OCI Reserved IP rotation tool into a portable, self-hosted, general-purpose operations console with:
- First-run `/setup` initialization wizard and automatic zero-downtime migration from legacy `config.yaml` + `history.db`.
- Single SQLite database (`data/panel.db`, WAL mode) with Fernet-encrypted storage for OCI private keys and remote panel credentials.
- Pluggable sync adapters: Local Xboard Docker (`xboard_docker`), Remote Xboard/V2Board Admin API (`xboard_api`), and OCI-only standalone mode.
- 3-tier RBAC (`admin`, `operator`, `viewer`) with explicit per-node authorization scopes, instant session invalidation (`token_version`), and actor-attributed audit logs.
- Pure-English Samsung Obsidian UI (`SamsungSharpSans` + `SamsungOne`), zero external CDNs, zero Node build pipeline, ~65 MB RSS.

## Constraints
- Python 3.10+, FastAPI, httpx, cryptography, bcrypt, Jinja2, PyYAML (migration only).
- Zero hardcoded paths, domains, or credentials; configurable via `PANEL_DATA_DIR`, `PANEL_MASTER_KEY`, `PANEL_PORT`, `OCI_PANEL_CONFIG`.
- Zero CJK characters anywhere in UI, templates, or API responses.
- Never return decrypted private keys or panel passwords from any HTTP GET endpoint.
- Prevent lockout: forbid deleting/demoting the last active admin or disabling the signed-in user.

## Module Map
- `core/crypto.py`: Fernet master key management, RSA-2048 keypair generation, MD5 fingerprint calculation, PEM validation, OCI config preview parser.
- `core/db.py`: SQLite schema, WAL connection management, encrypted credential persistence, repositories for settings, users, scopes, OCI keys, panels, nodes, and audit logs.
- `core/auth.py`: HMAC-SHA256 session cookies with `token_version` verification, bcrypt password checks, IP login rate-limiting, CSRF enforcement, RBAC & node-scope authorization helpers.
- `core/migration.py`: Idempotent first-boot import from legacy `config.yaml` + `data/history.db`.
- `services/oci_client.py`: Native lightweight OCI REST client supporting PEM content in memory (no temp key files required) for Virtual Network and Usage API (`B88327` / `B93455` / `B93456`).
- `services/probe.py`: SSRF-validated dual reachability probe service running global origin TCP checks and Mainland China TCP/ICMP probes via Globalping in parallel.
- `services/adapters/`:
  - `base.py`: `PanelAdapter` abstract interface (`test_connection`, `list_all_nodes`, `fetch_nodes`, `update_host`).
  - `oci_only.py`: No-op adapter for standalone OCI nodes.
  - `xboard_docker.py`: Local Docker container Eloquent adapter.
  - `xboard_api.py`: Remote Xboard/V2Board HTTP Admin API adapter (`v1` and `v2`, auto JWT refresh, full-payload host update preserving TLS/Reality settings).
- `services/rotator.py`: Per-node mutexes, cooldown tracking, background job runner, 15-minute UTC-month quota cache with force-refresh and invalidation on node edit/delete.
- `routes/`: `setup.py`, `auth.py`, `nodes.py`, `admin.py`.
- `templates/` & `static/`: `setup.html`, `login.html`, `dashboard.html`, `static/app.css`, `static/app.js`, `static/fonts/*.woff`.
