"""First-run /setup initialization wizard routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from core.auth import (
    SESSION_COOKIE,
    SESSION_TTL,
    AuthManager,
    get_client_ip,
    hash_password,
    is_https_request,
    require_csrf,
)
from core.db import Database


def build_setup_router(db: Database, auth: AuthManager, templates: Jinja2Templates) -> APIRouter:
    router = APIRouter()

    @router.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request):
        if db.is_initialized():
            return RedirectResponse(url="/login", status_code=302)
        settings = db.get_all_settings()
        return templates.TemplateResponse(
            request=request,
            name="setup.html",
            context={"title": settings["site_title"]},
        )

    @router.get("/api/setup/status")
    def api_setup_status():
        settings = db.get_all_settings()
        return {
            "ok": True,
            "initialized": db.is_initialized(),
            "site_title": settings["site_title"],
        }

    @router.post("/api/setup/initialize")
    async def api_setup_initialize(request: Request):
        require_csrf(request)
        if db.is_initialized():
            raise HTTPException(status_code=409, detail="System is already initialized")

        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Malformed request payload")

        site_title = str(body.get("site_title") or "Climb Ops · OCI IP Console").strip()
        username = str(body.get("username") or "").strip()
        display_name = str(body.get("display_name") or "Administrator").strip()
        password = str(body.get("password") or "")
        cooldown = body.get("cooldown_seconds", 30)
        default_quota = body.get("default_quota_gb", 10000)

        try:
            pw_hash = hash_password(password)
            db.update_settings(
                site_title=site_title,
                cooldown_seconds=int(cooldown),
                default_quota_gb=float(default_quota),
                initialized=True,
            )
            admin = db.create_user(
                username=username,
                display_name=display_name,
                password_hash=pw_hash,
                role="admin",
                all_nodes=True,
                is_active=True,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.touch_user_login(admin["id"])
        db.add_audit(
            actor_user_id=admin["id"],
            actor_username=admin["username"],
            client_ip=get_client_ip(request),
            target_type="system",
            action="system_setup",
            status="success",
            message=f"Initialized system '{site_title}' with administrator {admin['username']}",
        )

        token = auth.sign_session(admin)
        resp = JSONResponse({"ok": True, "user": admin})
        resp.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            max_age=SESSION_TTL,
            httponly=True,
            samesite="lax",
            secure=is_https_request(request),
            path="/",
        )
        return resp

    return router
