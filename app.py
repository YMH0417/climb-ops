"""Climb Ops v2 — General-Purpose OCI IP & Panel Operations Console."""

from __future__ import annotations

import mimetypes
import os
import pathlib
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.auth import AuthManager
from core.crypto import MasterKeyManager
from core.db import Database
from core.migration import maybe_migrate_legacy
from routes.admin import build_admin_router
from routes.auth import build_auth_router
from routes.nodes import build_nodes_router
from routes.setup import build_setup_router
from services.rotator import NodeRuntimeService

BASE_DIR = pathlib.Path(__file__).resolve().parent


def create_app(
    *,
    data_dir: Optional[pathlib.Path] = None,
    legacy_config_path: Optional[pathlib.Path] = None,
    legacy_history_path: Optional[pathlib.Path] = None,
) -> FastAPI:
    eff_data_dir = pathlib.Path(data_dir or os.environ.get("PANEL_DATA_DIR") or (BASE_DIR / "data"))
    eff_data_dir.mkdir(parents=True, exist_ok=True)

    crypto = MasterKeyManager(eff_data_dir)
    db = Database(eff_data_dir / "panel.db", crypto=crypto)

    cfg_env = os.environ.get("OCI_PANEL_CONFIG")
    eff_legacy_cfg = legacy_config_path if legacy_config_path is not None else (
        pathlib.Path(cfg_env) if cfg_env else (BASE_DIR / "config.yaml")
    )
    eff_legacy_hist = legacy_history_path if legacy_history_path is not None else (eff_data_dir / "history.db")
    migration_info = maybe_migrate_legacy(
        db=db,
        base_dir=BASE_DIR,
        legacy_config_path=eff_legacy_cfg,
        legacy_history_path=eff_legacy_hist,
    )

    auth = AuthManager(db)
    runtime = NodeRuntimeService(db)
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

    mimetypes.add_type("font/woff", ".woff")
    mimetypes.add_type("font/woff2", ".woff2")

    application = FastAPI(
        title=db.get_setting("site_title", "Climb Ops · OCI IP Console"),
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.state.db = db
    application.state.auth = auth
    application.state.runtime = runtime
    application.state.crypto = crypto
    application.state.migration_info = migration_info

    static_dir = BASE_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    application.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        path = request.url.path
        if path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        elif path.startswith("/static/fonts/"):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp

    application.include_router(build_setup_router(db, auth, templates))
    application.include_router(build_auth_router(db, auth, templates))
    application.include_router(build_nodes_router(db, auth, runtime))
    application.include_router(build_admin_router(db, auth, runtime))
    return application


app = create_app()
