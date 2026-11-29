import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Header, HTTPException, Request


def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600_000)
    return salt + ":" + digest.hex()


def verify_password(password, encoded):
    try:
        salt, expected = encoded.split(":")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600_000)
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def issue_token(staff, settings):
    return jwt.encode(
        {"sub": staff["id"], "role": staff["role"], "iss": "support-staff",
         "iat": datetime.now(UTC),
         "exp": datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)},
        settings.jwt_secret, algorithm="HS256",
    )


async def internal(request: Request, x_internal_key: str = Header(default="")):
    if not hmac.compare_digest(x_internal_key, request.app.state.settings.internal_api_key):
        raise HTTPException(401, "Internal API key required")
    return {"id": "internal", "role": "internal"}


async def actor(request: Request, authorization: str = Header(default=""),
                x_internal_key: str = Header(default="")):
    settings = request.app.state.settings
    if settings.service_name == "equipment" and not x_internal_key:
        x_internal_key = request.headers.get("x-equipment-key", "")
    if hmac.compare_digest(x_internal_key, settings.internal_api_key):
        return {"id": "internal", "role": "internal"}
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Bearer token required")
    try:
        claims = jwt.decode(
            authorization.removeprefix("Bearer "), settings.jwt_secret,
            algorithms=["HS256"], issuer="support-staff",
            options={"require": ["exp", "sub", "iat"]},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Invalid or expired token") from exc
    if settings.service_name == "staff":
        async with request.app.state.db.transaction() as tx:
            user = await tx.require("staff", claims["sub"])
    else:
        user = await request.app.state.http.request("staff", "GET", f"/staff/{claims['sub']}")
    if not user["is_active"]:
        raise HTTPException(403, "Account disabled")
    return user


async def admin(request: Request, authorization: str = Header(default=""),
                x_internal_key: str = Header(default="")):
    user = await actor(request, authorization, x_internal_key)
    if user["role"] not in ("admin", "internal"):
        raise HTTPException(403, "Administrator required")
    return user
