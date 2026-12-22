"""Standalone OCI-only adapter (no proxy panel sync)."""

from __future__ import annotations

from typing import Any

from services.adapters.base import PanelAdapter


class OciOnlyAdapter(PanelAdapter):
    def test_connection(self) -> dict[str, Any]:
        return {"ok": True, "node_count": 0, "nodes": []}

    def list_all_nodes(self) -> list[dict[str, Any]]:
        return []

    def fetch_nodes(self, bindings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return []

    def update_host(self, bindings: list[dict[str, Any]], new_ip: str) -> list[dict[str, Any]]:
        return []
