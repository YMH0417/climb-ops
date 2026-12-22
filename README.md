# Climb Ops — OCI IP & Panel Operations Console

A lightweight (~57 MB RAM), self-hosted web operations console for rotating **Oracle Cloud Infrastructure (OCI)** Reserved Public IPs across multiple accounts/regions, monitoring each tenancy's **10 TB monthly free outbound egress quota**, testing **client-side + Mainland China reachability**, and automatically syncing updated node hosts to **Xboard / V2Board** proxy panels.

## Key Features
- **One-Click OCI Reserved IP Rotation**: Hot-swaps a new Reserved Public IP onto the target VNIC, releases the old IP cleanly, and streams live step-by-step progress.
- **Dual Reachability Ping (Client + Mainland China)**:
  - Directly probes the node's IP/port from the user's own phone/browser (`Local`) in parallel with a panel-server origin TCP check (`Global`) and 4 Mainland China ISP probes (`TCP` + `ICMP` via Globalping).
  - Compact 2×2 probe breakdown modal with a direct **Rotate IP Now** shortcut when blocked or partially reachable.
- **Monthly 10 TB Free Egress Tracking**: Queries OCI Usage API (`B88327` / `B93455` / `B93456`) per UTC calendar month with a 15-minute cache and per-node progress bars.
- **Web-Based Administration & Encrypted Vault**:
  - Manage Oracle nodes (including OCI config preview quick-paste), reusable Fernet-encrypted RSA-2048 API keys (generate on server or import PEM), multiple proxy panels, users, and console settings without editing YAML files.
- **Pluggable Panel Sync Adapters**:
  - `Local Xboard Docker`: Direct Eloquent updates inside a local Xboard container.
  - `Remote Xboard / V2Board Admin API`: Supports `v1` and `v2` APIs with automatic JWT refresh while preserving TLS / Reality settings.
  - `Standalone OCI-only`: Rotate IPs and track egress without attaching any proxy panel.
- **3-Tier RBAC & Filterable Activity Log**:
  - `Admin`, `Operator` (scoped to all or selected nodes), and `Viewer` (read-only), with instant session invalidation (`token_version`), CSRF & login rate-limiting, and SQL-filtered audit history.
- **Mobile-First Dark Console UI**:
  - Pure-English dark interface with self-hosted typography (zero external CDNs, zero Node build step), responsive Card horizontal carousel & Compact List views, always-visible touch scroll rails, and scroll-position preservation across refreshes and re-tests.
- **First-Run Setup & Legacy Migration**:
  - Fresh deployments open `/setup` automatically; upgrades from v1 automatically migrate `config.yaml` and `data/history.db` into `data/panel.db`.

## Quick Start (Docker)
```bash
git clone https://github.com/YMH0417/climb-ops.git
cd climb-ops
docker compose up -d --build
```
Open `http://127.0.0.1:8088` (recommended behind an HTTPS reverse proxy such as Nginx, Caddy, or Cloudflare Tunnel) to complete the `/setup` wizard.

## Quick Start (Bare-Metal systemd)
```bash
git clone https://github.com/YMH0417/climb-ops.git /opt/oci-ip-panel
cd /opt/oci-ip-panel
sudo bash scripts/install.sh
```

## Configuration (Environment Variables)
| Variable | Default | Description |
| --- | --- | --- |
| `PANEL_DATA_DIR` | `./data` | Directory for SQLite `panel.db` and `.master.key` |
| `PANEL_PORT` | `8088` | HTTP listen port |
| `PANEL_MASTER_KEY` | *(auto-generated)* | Optional Fernet master key for encrypting stored OCI/panel credentials |
| `OCI_PANEL_CONFIG` | `./config.yaml` | Optional legacy v1 config path for one-time migration |

## Required OCI IAM Policy
Add the following policy in the root compartment of each managed OCI tenancy:
```text
Allow group ip-rotator to read vnics in tenancy
Allow group ip-rotator to read private-ips in tenancy
Allow group ip-rotator to use private-ips in tenancy
Allow group ip-rotator to manage public-ips in tenancy
Allow group ip-rotator to read usage-report in tenancy
```

## Development & Tests
```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python -m unittest tests/test_panel.py -v
```

## Emergency Password Reset
```bash
/opt/oci-ip-panel/venv/bin/python set_password.py <username>
```

## License
[MIT](LICENSE)
