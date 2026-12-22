"""Local Xboard Docker adapter using Eloquent inside the container."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from services.adapters.base import PanelAdapter

_PHP_SCRIPT = r"""
<?php
require "/www/vendor/autoload.php";
$app = require "/www/bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

$input = json_decode(stream_get_contents(STDIN), true);
if (!is_array($input) || !isset($input['action'])) {
    fwrite(STDERR, "Invalid JSON input\n");
    exit(1);
}

$action = $input['action'];
$bindings = $input['bindings'] ?? [];
$result = [];

$normPort = function ($p) {
    if ($p === null || $p === '') return null;
    return is_numeric($p) ? (int)$p : (string)$p;
};

// Auto-detect modern unified Xboard (App\Models\Server / v2_server) vs legacy split tables
$useUnified = class_exists('App\\Models\\Server')
    && Illuminate\Support\Facades\Schema::hasTable('v2_server');

if ($useUnified) {
    $serverCls = 'App\\Models\\Server';
    $findUnified = function (string $type, int $id) use ($serverCls) {
        if ($type !== '') {
            $row = $serverCls::where('type', $type)->where('id', $id)->first();
            if ($row) return $row;
            $row = $serverCls::where('type', $type)->where('code', (string)$id)->first();
            if ($row) return $row;
        }
        return $serverCls::find($id);
    };

    if ($action === 'list_all') {
        $rows = $serverCls::orderBy('id', 'asc')->get();
        foreach ($rows as $row) {
            $result[] = [
                'type' => strtolower((string)$row->type),
                'id' => (int)$row->id,
                'code' => $row->code !== null ? (string)$row->code : null,
                'name' => (string)$row->name,
                'host' => (string)$row->host,
                'port' => $normPort($row->port),
                'show' => (int)$row->show,
            ];
        }
        echo json_encode(['ok' => true, 'schema' => 'unified', 'nodes' => $result], JSON_UNESCAPED_UNICODE);
        exit(0);
    }

    if ($action === 'fetch') {
        foreach ($bindings as $b) {
            $type = strtolower((string)($b['type'] ?? ''));
            $id = (int)($b['id'] ?? 0);
            if ($id <= 0) continue;
            $row = $findUnified($type, $id);
            if ($row) {
                $result[] = [
                    'type' => strtolower((string)$row->type),
                    'id' => (int)$row->id,
                    'code' => $row->code !== null ? (string)$row->code : null,
                    'name' => (string)$row->name,
                    'host' => (string)$row->host,
                    'port' => $normPort($row->port),
                    'show' => (int)$row->show,
                ];
            } else {
                $result[] = [
                    'type' => $type ?: 'server',
                    'id' => $id,
                    'name' => '(Not found)',
                    'host' => null,
                    'port' => null,
                    'show' => 0,
                    'missing' => true,
                ];
            }
        }
        echo json_encode(['ok' => true, 'schema' => 'unified', 'nodes' => $result], JSON_UNESCAPED_UNICODE);
        exit(0);
    }

    if ($action === 'update_host') {
        $newIp = trim((string)($input['new_ip'] ?? ''));
        if ($newIp === '') {
            fwrite(STDERR, "Empty new_ip\n");
            exit(1);
        }
        foreach ($bindings as $b) {
            $type = strtolower((string)($b['type'] ?? ''));
            $id = (int)($b['id'] ?? 0);
            if ($id <= 0) continue;
            $row = $findUnified($type, $id);
            if (!$row) {
                fwrite(STDERR, "Xboard node not found: {$type}#{$id}\n");
                exit(2);
            }
            $oldHost = (string)$row->host;
            $row->host = $newIp;
            $row->save();
            $row->refresh();
            $result[] = [
                'type' => strtolower((string)$row->type),
                'id' => (int)$row->id,
                'name' => (string)$row->name,
                'old_host' => $oldHost,
                'host' => (string)$row->host,
                'port' => $normPort($row->port),
                'show' => (int)$row->show,
            ];
        }
        echo json_encode(['ok' => true, 'schema' => 'unified', 'updated' => $result], JSON_UNESCAPED_UNICODE);
        exit(0);
    }

    fwrite(STDERR, "Unknown action\n");
    exit(1);
}

$models = [
    'vless' => 'App\\Models\\ServerVless',
    'vmess' => 'App\\Models\\ServerVmess',
    'trojan' => 'App\\Models\\ServerTrojan',
    'hysteria' => 'App\\Models\\ServerHysteria',
    'shadowsocks' => 'App\\Models\\ServerShadowsocks',
];

if ($action === 'list_all') {
    foreach ($models as $type => $cls) {
        if (!class_exists($cls)) {
            continue;
        }
        try {
            $rows = $cls::orderBy('id', 'asc')->get();
        } catch (\Throwable $e) {
            continue;
        }
        foreach ($rows as $row) {
            $result[] = [
                'type' => $type,
                'id' => (int)$row->id,
                'name' => (string)$row->name,
                'host' => (string)$row->host,
                'port' => $normPort($row->port),
                'show' => (int)$row->show,
            ];
        }
    }
    echo json_encode(['ok' => true, 'schema' => 'legacy', 'nodes' => $result], JSON_UNESCAPED_UNICODE);
    exit(0);
}

if ($action === 'fetch') {
    foreach ($bindings as $b) {
        $type = strtolower((string)($b['type'] ?? ''));
        $id = (int)($b['id'] ?? 0);
        if (!isset($models[$type]) || $id <= 0 || !class_exists($models[$type])) {
            continue;
        }
        $cls = $models[$type];
        $row = $cls::find($id);
        if ($row) {
            $result[] = [
                'type' => $type,
                'id' => (int)$row->id,
                'name' => (string)$row->name,
                'host' => (string)$row->host,
                'port' => $normPort($row->port),
                'show' => (int)$row->show,
            ];
        } else {
            $result[] = [
                'type' => $type,
                'id' => $id,
                'name' => '(Not found)',
                'host' => null,
                'port' => null,
                'show' => 0,
                'missing' => true,
            ];
        }
    }
    echo json_encode(['ok' => true, 'schema' => 'legacy', 'nodes' => $result], JSON_UNESCAPED_UNICODE);
    exit(0);
}

if ($action === 'update_host') {
    $newIp = trim((string)($input['new_ip'] ?? ''));
    if ($newIp === '') {
        fwrite(STDERR, "Empty new_ip\n");
        exit(1);
    }
    foreach ($bindings as $b) {
        $type = strtolower((string)($b['type'] ?? ''));
        $id = (int)($b['id'] ?? 0);
        if (!isset($models[$type]) || $id <= 0 || !class_exists($models[$type])) {
            continue;
        }
        $cls = $models[$type];
        $row = $cls::find($id);
        if (!$row) {
            fwrite(STDERR, "Xboard node not found: {$type}#{$id}\n");
            exit(2);
        }
        $oldHost = (string)$row->host;
        $row->host = $newIp;
        $row->save();
        $row->refresh();
        $result[] = [
            'type' => $type,
            'id' => (int)$row->id,
            'name' => (string)$row->name,
            'old_host' => $oldHost,
            'host' => (string)$row->host,
            'port' => $normPort($row->port),
            'show' => (int)$row->show,
        ];
    }
    echo json_encode(['ok' => true, 'schema' => 'legacy', 'updated' => $result], JSON_UNESCAPED_UNICODE);
    exit(0);
}

fwrite(STDERR, "Unknown action\n");
exit(1);
"""


class XboardDockerAdapter(PanelAdapter):
    def __init__(self, container_name: str = "xboard-xboard-1", timeout: float = 20.0):
        self.container_name = container_name
        self.timeout = timeout

    def _run(self, payload: dict[str, Any]) -> dict[str, Any]:
        php_code = _PHP_SCRIPT.lstrip()
        if php_code.startswith("<?php"):
            php_code = php_code[len("<?php"):]
        proc = subprocess.run(
            ["docker", "exec", "-i", self.container_name, "php", "-r", php_code],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            timeout=self.timeout,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            raise RuntimeError(f"Xboard Docker error: {err}")
        out = proc.stdout.strip()
        if not out:
            raise RuntimeError("Xboard Docker returned an empty response")
        return json.loads(out)

    def test_connection(self) -> dict[str, Any]:
        nodes = self.list_all_nodes()
        return {"ok": True, "node_count": len(nodes), "nodes": nodes}

    def list_all_nodes(self) -> list[dict[str, Any]]:
        res = self._run({"action": "list_all"})
        return res.get("nodes", [])

    def fetch_nodes(self, bindings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not bindings:
            return []
        res = self._run({"action": "fetch", "bindings": bindings})
        return res.get("nodes", [])

    def update_host(self, bindings: list[dict[str, Any]], new_ip: str) -> list[dict[str, Any]]:
        if not bindings:
            return []
        res = self._run({"action": "update_host", "bindings": bindings, "new_ip": new_ip})
        return res.get("updated", [])
