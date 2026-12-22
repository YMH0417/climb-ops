"""Panel adapter factory."""

from __future__ import annotations

from typing import Any, Optional

from services.adapters.base import PanelAdapter
from services.adapters.oci_only import OciOnlyAdapter
from services.adapters.xboard_api import XboardApiAdapter
from services.adapters.xboard_docker import XboardDockerAdapter


def build_adapter(panel_type: Optional[str], panel_config: Optional[dict[str, Any]]) -> PanelAdapter:
    if not panel_type or not panel_config:
        return OciOnlyAdapter()
    if panel_type == "xboard_docker":
        return XboardDockerAdapter(container_name=str(panel_config.get("container") or "xboard-xboard-1"))
    if panel_type == "xboard_api":
        return XboardApiAdapter(panel_config)
    raise ValueError(f"Unsupported panel adapter type: {panel_type}")
