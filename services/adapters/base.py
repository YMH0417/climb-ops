"""Abstract interface for proxy panel sync adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class PanelAdapter(ABC):
    @abstractmethod
    def test_connection(self) -> dict[str, Any]:
        """Verify connectivity and return summary including node_count & nodes."""

    @abstractmethod
    def list_all_nodes(self) -> list[dict[str, Any]]:
        """List all nodes available on the target panel for UI binding selection."""

    @abstractmethod
    def fetch_nodes(self, bindings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Fetch current status/host for the specified panel node bindings."""

    @abstractmethod
    def update_host(self, bindings: list[dict[str, Any]], new_ip: str) -> list[dict[str, Any]]:
        """Update host IP for each bound node and return updated node summaries."""
