"""Account credentials, tokens and database helpers."""
import os
import re
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
RESERVED_TLDS = (".local", ".localhost", ".invalid", ".test", ".example")


class AuthError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL_RE.fullmatch(email) or email.endswith(RESERVED_TLDS):
        raise AuthError(400, "邮箱格式不正确")
    return email


def password_ok(value: str) -> str:
    if len(value) < 8 or len(value) > 128:
        raise AuthError(400, "密码长度须为 8 到 128 个字符")
    return value


def hash_password(value: str) -> str:
    return bcrypt.hashpw(value.encode(), bcrypt.gensalt()).decode()


def verify_password(value: str, hashed: str) -> bool:
    try: return bcrypt.checkpw(value.encode(), hashed.encode())
    except (ValueError, TypeError): return False


def jwt_secret() -> str:
    value = os.getenv("JWT_SECRET")
    if not value: raise RuntimeError("JWT_SECRET is required")
    return value


def create_token(user: dict, refresh: bool = False) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user["id"]), "role": user["role"], "type": "refresh" if refresh else "access",
               "ver": user.get("token_version", 0), "iat": now, "exp": now + (timedelta(days=30) if refresh else timedelta(hours=24))}
    return jwt.encode(payload, jwt_secret(), algorithm="HS256")


def decode_token(token: str, token_type: str = "access") -> dict:
    try:
        payload = jwt.decode(token, jwt_secret(), algorithms=["HS256"])
        if payload.get("type") != token_type: raise ValueError
        int(payload["sub"])
        return payload
    except Exception: raise AuthError(401, "登录已过期，请重新登录")


async def _next_id(conn) -> int:
    return await conn.fetchval("UPDATE meta SET next_id=next_id+1 WHERE id=1 RETURNING next_id-1")


async def upsert_user(conn, email: str, nickname: str | None = None, avatar: str | None = None) -> tuple[dict, bool]:
    row = await conn.fetchrow("SELECT * FROM users WHERE email=$1", email)
    if row: return dict(row), False
    uid = await _next_id(conn)
    row = await conn.fetchrow("INSERT INTO users(id,email,nickname,avatar_url) VALUES($1,$2,$3,$4) RETURNING *",
                              uid, email, (nickname or email.split('@')[0])[:80], avatar)
    return dict(row), True


async def seed_admin(pool) -> None:
    email=normalize_email(os.environ["ADMIN_EMAIL"]); password=os.environ["ADMIN_PASSWORD"]; default=password=="123456789"
    async with pool.acquire() as conn:
        async with conn.transaction():
            row=await conn.fetchrow("SELECT * FROM users WHERE email=$1",email)
            if not row:
                uid=await _next_id(conn); await conn.execute("INSERT INTO users(id,email,nickname,password_hash,role,is_active,must_change_password) VALUES($1,$2,$3,$4,'admin',true,$5)",uid,email,os.getenv("ADMIN_USERNAME","admin"),hash_password(password),default)
            elif not row["password_hash"]:
                await conn.execute("UPDATE users SET role='admin',is_active=true,password_hash=$2,must_change_password=$3,updated_at=now() WHERE id=$1",row["id"],hash_password(password),default)
            elif row["must_change_password"] and not default:
                await conn.execute("UPDATE users SET role='admin',is_active=true,password_hash=$2,must_change_password=false,updated_at=now() WHERE id=$1",row["id"],hash_password(password))
            else: await conn.execute("UPDATE users SET role='admin',is_active=true,updated_at=now() WHERE id=$1",row["id"])
