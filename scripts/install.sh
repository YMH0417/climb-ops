#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/oci-ip-panel}"
PORT="${PANEL_PORT:-8088}"

echo "[1/4] Preparing Python virtual environment in ${APP_DIR}..."
mkdir -p "${APP_DIR}/data"
if [ ! -d "${APP_DIR}/venv" ]; then
    python3 -m venv "${APP_DIR}/venv"
fi
"${APP_DIR}/venv/bin/pip" install --upgrade pip >/dev/null
"${APP_DIR}/venv/bin/pip" install -r "${APP_DIR}/requirements.txt"

echo "[2/4] Writing systemd unit /etc/systemd/system/oci-ip-panel.service..."
cat >/etc/systemd/system/oci-ip-panel.service <<EOF
[Unit]
Description=Climb Ops OCI IP & Panel Operations Console
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
Environment=PANEL_DATA_DIR=${APP_DIR}/data
ExecStart=${APP_DIR}/venv/bin/uvicorn app:app --host 127.0.0.1 --port ${PORT} --workers 1 --no-server-header
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "[3/4] Enabling and starting service..."
systemctl daemon-reload
systemctl enable --now oci-ip-panel

echo "[4/4] Verifying health endpoint..."
for i in $(seq 1 25); do
    if curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1; then
        echo "OK: Console running on http://127.0.0.1:${PORT}"
        echo "Open your reverse-proxied URL to complete /setup on first launch."
        exit 0
    fi
    sleep 0.3
done

echo "ERROR: Service failed health check; inspect 'journalctl -u oci-ip-panel -n 50'" >&2
exit 1
