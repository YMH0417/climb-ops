"""Authentication, page entry, and self-service account routes."""

from __future__ import annotations

import json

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
    verify_password,
)
from core.db import Database


def build_auth_router(db: Database, auth: AuthManager, templates: Jinja2Templates) -> APIRouter:
    router = APIRouter()

    @router.get("/healthz")
    def healthz():
        return {"ok": True, "initialized": db.is_initialized()}

    @router.get("/login", response_class=HTMLResponse)
    def login_page(request: Request):
        if not db.is_initialized():
            return RedirectResponse(url="/setup", status_code=302)
        if auth.get_current_user(request):
            return RedirectResponse(url="/", status_code=302)
        settings = db.get_all_settings()
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"title": settings["site_title"]},
        )

    @router.get("/", response_class=HTMLResponse)
    def dashboard_page(request: Request):
        if not db.is_initialized():
            return RedirectResponse(url="/setup", status_code=302)
        user = auth.get_current_user(request)
        if not user:
            return RedirectResponse(url="/login", status_code=302)
        settings = db.get_all_settings()
        visible_nodes = [n for n in db.list_nodes(include_secrets=False) if auth.can_view_node(user, n["id"])]
        skeleton_count = max(1, min(6, len(visible_nodes))) if visible_nodes else 1
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={
                "title": settings["site_title"],
                "username": user["username"],
                "user_json": json.dumps(user).replace("</", "<\\/"),
                "site_json": json.dumps(settings).replace("</", "<\\/"),
                "skeleton_count": skeleton_count,
            },
        )

    @router.post("/api/login")
    async def api_login(request: Request):
        require_csrf(request)
        if not db.is_initialized():
            raise HTTPException(status_code=409, detail="System setup has not been completed")

        ip = get_client_ip(request)
        auth.check_rate_limit(ip)

        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Malformed request payload")

        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")

        user = db.get_user_by_username(username, include_hash=True) if username else None
        if not user or not user["is_active"] or not verify_password(password, user.get("password_hash", "")):
            remaining = auth.record_login_failure(ip)
            detail = "Invalid account or password" if remaining > 0 else "Locked for 15 minutes after 5 failed attempts"
            raise HTTPException(status_code=401, detail=detail)

        auth.clear_login_failures(ip)
        db.touch_user_login(user["id"])
        safe_user = {k: v for k, v in user.items() if k != "password_hash"}
        token = auth.sign_session(safe_user)
        resp = JSONResponse({"ok": True, "user": safe_user})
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

    @router.post("/api/logout")
    def api_logout(request: Request):
        require_csrf(request)
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(SESSION_COOKIE, path="/")
        return resp

    @router.get("/api/me")
    def api_me(request: Request):
        user = auth.require_user(request)
        return {"ok": True, "user": user, "site": db.get_all_settings()}

    @router.post("/api/me/password")
    async def api_change_own_password(request: Request):
        user = auth.require_user(request)
        require_csrf(request)
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Malformed request payload")

        current_pw = str(body.get("current_password") or "")
        new_pw = str(body.get("new_password") or "")

        full_user = db.get_user_by_id(user["id"], include_hash=True)
        if not full_user or not verify_password(current_pw, full_user.get("password_hash", "")):
            raise HTTPException(status_code=400, detail="Current password is incorrect")

        try:
            new_hash = hash_password(new_pw)
            updated = db.update_user(user["id"], password_hash=new_hash, acting_user_id=user["id"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.add_audit(
            actor_user_id=user["id"],
            actor_username=user["username"],
            client_ip=get_client_ip(request),
            target_type="user",
            action="change_password",
            status="success",
            message=f"User {user['username']} updated their own password",
        )

        # Re-sign cookie for this browser while invalidating all other sessions
        fresh_token = auth.sign_session(updated)
        resp = JSONResponse({"ok": True, "user": updated})
        resp.set_cookie(
            key=SESSION_COOKIE,
            value=fresh_token,
            max_age=SESSION_TTL,
            httponly=True,
            samesite="lax",
            secure=is_https_request(request),
            path="/",
        )
        return resp

    return router
