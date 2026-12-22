"""Connectivity & GFW reachability prober: direct global TCP + Mainland China Globalping (TCP & ICMP)."""

from __future__ import annotations

import ipaddress
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

import httpx

GLOBALPING_URL = "https://api.globalping.io/v1/measurements"


def validate_public_ip(ip_str: str) -> str:
    clean = (ip_str or "").strip()
    try:
        addr = ipaddress.ip_address(clean)
    except ValueError as exc:
        raise ValueError(f"Invalid IP address: {clean}") from exc
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast:
        raise ValueError("Only public IP addresses can be probed")
    return str(addr)


def probe_global_tcp(ip: str, port: Optional[int], timeout: float = 3.5) -> dict[str, Any]:
    if not port or port <= 0 or port > 65535:
        return {"ok": None, "port": None, "latency_ms": None, "error": "No proxy port configured"}
    t0 = time.monotonic()
    try:
        with socket.create_connection((ip, int(port)), timeout=timeout):
            ms = round((time.monotonic() - t0) * 1000.0, 1)
            return {"ok": True, "port": int(port), "latency_ms": ms, "error": None}
    except Exception as exc:
        return {"ok": False, "port": int(port), "latency_ms": None, "error": str(exc)}


def _run_globalping_cn(
    ip: str,
    protocol: str,
    port: Optional[int] = None,
    limit: int = 4,
    packets: int = 3,
    max_wait: float = 10.0,
) -> dict[str, Any]:
    opts: dict[str, Any] = {"protocol": protocol, "packets": packets}
    if protocol == "TCP" and port:
        opts["port"] = int(port)

    payload = {
        "type": "ping",
        "target": ip,
        "locations": [{"country": "CN", "limit": limit}],
        "measurementOptions": opts,
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "ClimbOps/2.0 (+https://github.com)",
    }

    try:
        with httpx.Client(timeout=12.0) as client:
            post = client.post(GLOBALPING_URL, json=payload, headers=headers)
            if post.status_code == 429:
                return {"ok": False, "error": "Globalping rate limit reached; retry in a moment", "probes": [], "reachable": 0, "total": 0, "avg_ms": None}
            if post.status_code >= 400:
                return {"ok": False, "error": f"Globalping HTTP {post.status_code}", "probes": [], "reachable": 0, "total": 0, "avg_ms": None}
            mid = post.json().get("id")
            if not mid:
                return {"ok": False, "error": "Missing measurement ID", "probes": [], "reachable": 0, "total": 0, "avg_ms": None}

            deadline = time.monotonic() + max_wait
            data: dict[str, Any] = {}
            while time.monotonic() < deadline:
                time.sleep(0.45)
                gr = client.get(f"{GLOBALPING_URL}/{mid}", headers=headers)
                if gr.status_code >= 400:
                    continue
                data = gr.json()
                if data.get("status") == "finished":
                    break
    except Exception as exc:
        return {"ok": False, "error": str(exc), "probes": [], "reachable": 0, "total": 0, "avg_ms": None}

    raw_results = data.get("results") or []
    probes: list[dict[str, Any]] = []
    latencies: list[float] = []
    reachable = 0

    for item in raw_results:
        probe_meta = item.get("probe") or {}
        res = item.get("result") or {}
        stats = res.get("stats") or {}
        loss = stats.get("loss")
        avg = stats.get("avg")
        rcv = stats.get("rcv")
        status_str = str(res.get("status") or "")

        is_up = (
            status_str == "finished"
            and avg is not None
            and (loss is None or float(loss) < 100.0)
            and (rcv is None or int(rcv) > 0)
        )
        if is_up:
            reachable += 1
            latencies.append(float(avg))

        city = str(probe_meta.get("city") or "China").strip()
        net = str(probe_meta.get("network") or "CN ISP").strip()
        # Shorten verbose Chinese corporate ISP names cleanly
        for long_name, short_name in (
            ("Shenzhen Tencent Computer Systems Company", "Tencent Cloud"),
            ("Hangzhou Alibaba Advertising", "Alibaba Cloud"),
            ("China Mobile Communicaitons", "China Mobile"),
            ("China Mobile Communications", "China Mobile"),
            ("Henan Mobile Communications", "China Mobile"),
            ("China Unicom Shanghai network", "China Unicom"),
            ("China Telecom", "China Telecom"),
        ):
            if long_name.lower() in net.lower():
                net = short_name
                break

        probes.append(
            {
                "city": city,
                "network": net[:28],
                "ok": is_up,
                "avg_ms": round(float(avg), 1) if avg is not None else None,
                "loss": round(float(loss), 0) if loss is not None else (0.0 if is_up else 100.0),
            }
        )

    avg_ms = round(sum(latencies) / len(latencies), 1) if latencies else None
    return {
        "ok": True,
        "error": None,
        "probes": probes,
        "reachable": reachable,
        "total": len(probes),
        "avg_ms": avg_ms,
    }


def probe_node_reachability(ip: str, port: Optional[int] = None) -> dict[str, Any]:
    """Run direct global TCP + Mainland China TCP & ICMP probes in parallel."""
    clean_ip = validate_public_ip(ip)
    eff_port = int(port) if port and 0 < int(port) <= 65535 else None
    started = time.monotonic()

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_global = pool.submit(probe_global_tcp, clean_ip, eff_port)
        f_cn_tcp = pool.submit(_run_globalping_cn, clean_ip, "TCP", eff_port or 443, 4, 3)
        f_cn_icmp = pool.submit(_run_globalping_cn, clean_ip, "ICMP", None, 4, 3)

        global_tcp = f_global.result()
        cn_tcp = f_cn_tcp.result()
        cn_icmp = f_cn_icmp.result()

    # Determine clear GFW / reachability verdict
    tcp_total = cn_tcp["total"]
    tcp_up = cn_tcp["reachable"]
    icmp_total = cn_icmp["total"]
    icmp_up = cn_icmp["reachable"]

    if not cn_tcp["ok"] and not cn_icmp["ok"]:
        verdict = "error"
        summary = cn_tcp.get("error") or cn_icmp.get("error") or "China probe unavailable"
    elif eff_port and global_tcp["ok"] is False and icmp_up == 0 and tcp_up == 0:
        verdict = "port_closed"
        summary = f"Port {eff_port} unreachable globally"
    elif eff_port and global_tcp["ok"] is True and tcp_total > 0 and tcp_up == 0:
        verdict = "blocked"
        summary = f"Blocked in CN (TCP 0/{tcp_total}, ICMP {icmp_up}/{icmp_total} · Global OK)"
    elif not eff_port and icmp_total > 0 and icmp_up == 0 and tcp_up == 0:
        verdict = "blocked"
        summary = f"Blocked in CN (ICMP 0/{icmp_total})"
    elif (tcp_total > 0 and tcp_up >= max(1, (tcp_total + 1) // 2)) or (not eff_port and icmp_total > 0 and icmp_up >= max(1, (icmp_total + 1) // 2)):
        best_ms = cn_tcp["avg_ms"] if cn_tcp["avg_ms"] is not None else cn_icmp["avg_ms"]
        verdict = "clean"
        if eff_port:
            summary = f"CN Clean · TCP {best_ms:.0f}ms ({tcp_up}/{tcp_total})" if best_ms is not None else f"CN Clean ({tcp_up}/{tcp_total})"
        else:
            summary = f"CN Clean · ICMP {best_ms:.0f}ms ({icmp_up}/{icmp_total})" if best_ms is not None else f"CN Clean ({icmp_up}/{icmp_total})"
    else:
        verdict = "partial"
        summary = f"CN Partial · TCP {tcp_up}/{tcp_total} · ICMP {icmp_up}/{icmp_total}"

    return {
        "ok": True,
        "ip": clean_ip,
        "port": eff_port,
        "verdict": verdict,
        "summary": summary,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "checked_at": int(time.time()),
        "global_tcp": global_tcp,
        "cn_tcp": cn_tcp,
        "cn_icmp": cn_icmp,
    }
