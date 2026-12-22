"""Session signing, bcrypt password hashing, IP rate-limiting, CSRF & RBAC helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Any, Optional

import bcrypt
from fastapi import HTTPException, Request

from core.db import Database

SESSION_COOKIE = "oci_ops_session"
SESSION_TTL = 24 * 3600
MAX_LOGIN_FAILURES = 5
LOCKOUT_SECONDS = 15 * 60


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def get_client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    return proto == "https"


def require_csrf(request: Request) -> None:
    if request.headers.get("x-requested-with") != "XMLHttpRequest":
        raise HTTPException(status_code=403, detail="Missing security header")
    origin = request.headers.get("origin")
    host = request.headers.get("host")
    if origin and host:
        origin_host = origin.split("://", 1)[-1].split("/", 1)[0]
        if origin_host.lower() != host.lower():
            raise HTTPException(status_code=403, detail="Invalid request origin")


class AuthManager:
    def __init__(self, db: Database):
        self.db = db
        self._login_attempts: dict[str, list[float]] = {}
        self._login_lock = threading.Lock()

    def _session_secret(self) -> bytes:
        return self.db.get_setting("session_secret").encode("utf-8")

    def sign_session(self, user: dict[str, Any]) -> str:
        payload = {
            "uid": int(user["id"]),
            "u": user["username"],
            "tv": int(user["token_version"]),
            "exp": int(time.time()) + SESSION_TTL,
            "n": secrets.token_hex(8),
        }
        raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
        sig = hmac.new(self._session_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{raw}.{sig}"

    def verify_session(self, token: Optional[str]) -> Optional[dict[str, Any]]:
        if not token or "." not in token:
            return None
        raw, sig = token.rsplit(".", 1)
        expected = hmac.new(self._session_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        try:
            payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
            if int(payload.get("exp", 0)) < int(time.time()):
                return None
            uid = int(payload["uid"])
            tv = int(payload["tv"])
        except Exception:
            return None

        user = self.db.get_user_by_id(uid, include_hash=False)
        if not user or not user["is_active"]:
            return None
        if int(user["token_version"]) != tv:
            return None
        return user

    def get_current_user(self, request: Request) -> Optional[dict[str, Any]]:
        return self.verify_session(request.cookies.get(SESSION_COOKIE))

    def require_user(self, request: Request) -> dict[str, Any]:
        user = self.get_current_user(request)
        if not user:
            raise HTTPException(status_code=401, detail="Not signed in or session expired")
        return user

    def require_admin(self, request: Request) -> dict[str, Any]:
        user = self.require_user(request)
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Administrator role required")
        return user

    def check_rate_limit(self, ip: str) -> None:
        now = time.time()
        with self._login_lock:
            recent = [t for t in self._login_attempts.get(ip, []) if now - t < LOCKOUT_SECONDS]
            self._login_attempts[ip] = recent
            if len(recent) >= MAX_LOGIN_FAILURES:
                wait_sec = int(LOCKOUT_SECONDS - (now - recent[0]))
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many failed attempts. Try again in {max(wait_sec, 1)}s",
                )

    def record_login_failure(self, ip: str) -> int:
        now = time.time()
        with self._login_lock:
            self._login_attempts.setdefault(ip, []).append(now)
            return max(0, MAX_LOGIN_FAILURES - len(self._login_attempts[ip]))

    def clear_login_failures(self, ip: str) -> None:
        with self._login_lock:
            self._login_attempts.pop(ip, None)

    @staticmethod
    def can_view_node(user: dict[str, Any], node_id: int) -> bool:
        if user["role"] == "admin" or user.get("all_nodes"):
            return True
        return int(node_id) in set(user.get("node_ids") or [])

    @staticmethod
    def can_operate_node(user: dict[str, Any], node_id: int) -> bool:
        if user["role"] == "viewer":
            return False
        return AuthManager.can_view_node(user, node_id)

    @staticmethod
    def allowed_node_ids(user: dict[str, Any]) -> Optional[set[int]]:
        """Return None if user can see all nodes, else the explicit set of allowed node IDs."""
        if user["role"] == "admin" or user.get("all_nodes"):
            return None
        return set(int(x) for x in (user.get("node_ids") or []))
