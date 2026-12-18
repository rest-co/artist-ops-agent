import base64
import hashlib
import hmac
import time

from fastapi import Cookie, Depends, HTTPException, Request
from fastapi.responses import Response

COOKIE_NAME = "admin_session"


def _signature(settings, value: str) -> str:
    return hmac.new(
        (settings.admin_password or "").encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_session(settings) -> str:
    payload = str(int(time.time()))
    raw = f"{payload}.{_signature(settings, payload)}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def is_valid_session(settings, token: str | None) -> bool:
    if not settings.admin_password or not token:
        return False
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        issued_at, signature = raw.split(".", 1)
        issued = int(issued_at)
    except (ValueError, TypeError, UnicodeError):
        return False
    if int(time.time()) - issued > settings.admin_session_ttl_seconds:
        return False
    return hmac.compare_digest(signature, _signature(settings, issued_at))


def require_admin(
    request: Request,
    admin_session: str | None = Cookie(default=None),
):
    from app.config import get_settings

    settings = get_settings()
    if not is_valid_session(settings, admin_session):
        raise HTTPException(401, "관리자 인증이 필요합니다.")
    return True


def login_response(settings) -> Response:
    response = Response(content='{"authenticated":true}', media_type="application/json")
    response.set_cookie(
        COOKIE_NAME,
        create_session(settings),
        httponly=True,
        samesite="strict",
        secure=False,
    )
    return response
