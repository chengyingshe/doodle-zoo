"""Authentication dependencies shared by HTTP routes."""
from typing import Annotated

from fastapi import Depends, Request

from ..domain.accounts import AuthError, decode_token


async def _bearer_user(request: Request, required: bool) -> dict | None:
    value = request.headers.get("authorization", "")
    if not value.lower().startswith("bearer "):
        if required: raise AuthError(401, "请先登录")
        return None
    payload = decode_token(value[7:].strip())
    row = await request.app.state.pool.fetchrow("SELECT * FROM users WHERE id=$1", int(payload["sub"]))
    if not row:
        if required: raise AuthError(401, "用户不存在")
        return None
    user = dict(row)
    if payload.get("ver") != user.get("token_version", 0):
        raise AuthError(401, "登录已过期，请重新登录")
    if not user["is_active"]: raise AuthError(403, "账号已被封禁，无法登录")
    return user


async def get_current_user(request: Request) -> dict:
    return await _bearer_user(request, True)


async def get_current_user_optional(request: Request) -> dict | None:
    return await _bearer_user(request, False)


async def get_current_admin(user: Annotated[dict, Depends(get_current_user)]) -> dict:
    if user["role"] != "admin": raise AuthError(403, "需要管理员权限")
    return user
