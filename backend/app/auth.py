from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from typing import Annotated, Any
from urllib.parse import urlencode

import bcrypt
import httpx
import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1", tags=["auth"])
PROVIDERS = ("github", "google")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
RESERVED_TLDS = (".local", ".localhost", ".invalid", ".test", ".example")


class AuthError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


async def auth_error_handler(_request: Request, exc: AuthError):
    return JSONResponse({"error": exc.detail}, status_code=exc.status)


class EmailIn(BaseModel): email: str
class VerifyIn(EmailIn): code: str
class LoginIn(EmailIn): password: str
class RefreshIn(BaseModel): refresh_token: str
class ChangePasswordIn(BaseModel): old_password: str; new_password: str
class ResetPasswordIn(VerifyIn): new_password: str
class ProfileIn(BaseModel): nickname: str
class AdminLoginIn(BaseModel): username: str; password: str
class OAuthCallbackIn(BaseModel): code: str; state: str
class BindEmailIn(VerifyIn): pending_token: str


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


def user_out(user: dict, linked: list[str] | None = None) -> dict:
    return {"id": user["id"], "email": user["email"], "nickname": user["nickname"],
            "avatar_url": user["avatar_url"], "role": user["role"], "is_active": user["is_active"],
            "has_password": bool(user["password_hash"]), "must_change_password": user["must_change_password"],
            "linked_providers": linked or [], "created_at": user["created_at"]}


# Compatibility name used by the legacy state router.
user_public = user_out


def auth_response(user: dict) -> dict:
    return {"access_token": create_token(user), "refresh_token": create_token(user, True), "user": user_out(user)}


async def _next_id(conn) -> int:
    return await conn.fetchval("UPDATE meta SET next_id=next_id+1 WHERE id=1 RETURNING next_id-1")


async def upsert_user(conn, email: str, nickname: str | None = None, avatar: str | None = None) -> tuple[dict, bool]:
    row = await conn.fetchrow("SELECT * FROM users WHERE email=$1", email)
    if row: return dict(row), False
    uid = await _next_id(conn)
    row = await conn.fetchrow("INSERT INTO users(id,email,nickname,avatar_url) VALUES($1,$2,$3,$4) RETURNING *",
                              uid, email, (nickname or email.split('@')[0])[:80], avatar)
    return dict(row), True


async def _verify_code(request: Request, email: str, code: str) -> None:
    key = f"auth:code:{email}"
    stored = await request.app.state.redis.get(key)
    if not stored or not hmac.compare_digest(stored, code.strip()): raise AuthError(400, "验证码无效或已过期")
    await request.app.state.redis.delete(key)


def _smtp_send(to: str, code: str) -> None:
    message = MIMEText(f"您的验证码是：{code}\n\n验证码 5 分钟内有效，请勿泄露。", "plain", "utf-8")
    message["Subject"] = "涂鸦动物园验证码"
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = to
    port = int(os.getenv("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], port, context=ssl.create_default_context(), timeout=20) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)


@router.post("/auth/send-code")
async def send_code(body: EmailIn, request: Request):
    email = normalize_email(body.email); r = request.app.state.redis
    if await r.exists(f"auth:cooldown:{email}"): raise AuthError(429, "发送过于频繁，请稍后再试")
    hour = f"auth:hour:{email}:{datetime.now(timezone.utc).strftime('%Y%m%d%H')}"
    count = await r.incr(hour)
    if count == 1: await r.expire(hour, 3600)
    if count > 10: raise AuthError(429, "本小时验证码发送次数已达上限")
    code = f"{secrets.randbelow(1_000_000):06d}"
    await r.setex(f"auth:code:{email}", 300, code); await r.setex(f"auth:cooldown:{email}", 60, "1")
    try: await asyncio.to_thread(_smtp_send, email, code)
    except Exception:
        await r.delete(f"auth:code:{email}", f"auth:cooldown:{email}")
        raise AuthError(502, "验证码邮件发送失败")
    return {"message": "验证码已发送"}


@router.post("/auth/verify-code")
async def verify_code(body: VerifyIn, request: Request):
    email = normalize_email(body.email); await _verify_code(request, email, body.code)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction(): user, _ = await upsert_user(conn, email)
    if not user["is_active"]: raise AuthError(403, "账号已被封禁，无法登录")
    return auth_response(user)


@router.post("/auth/email-login")
async def email_login(body: LoginIn, request: Request):
    email = normalize_email(body.email); row = await request.app.state.pool.fetchrow("SELECT * FROM users WHERE email=$1", email)
    if row and not row["is_active"]: raise AuthError(403, "账号已被封禁，无法登录")
    if row and not row["password_hash"]: raise AuthError(400, "该账号尚未设置密码，请使用验证码登录或先重置密码")
    if not row or not verify_password(body.password, row["password_hash"]): raise AuthError(401, "邮箱或密码错误")
    return auth_response(dict(row))


@router.post("/auth/refresh")
async def refresh(body: RefreshIn, request: Request):
    payload = decode_token(body.refresh_token, "refresh")
    row = await request.app.state.pool.fetchrow("SELECT * FROM users WHERE id=$1", int(payload["sub"]))
    if not row or not row["is_active"] or payload.get("ver") != row["token_version"]: raise AuthError(401, "刷新令牌无效")
    return auth_response(dict(row))


@router.post("/auth/change-password")
async def change_password(body: ChangePasswordIn, request: Request, user: Annotated[dict, Depends(get_current_user)]):
    password_ok(body.new_password)
    if not user["password_hash"] or not verify_password(body.old_password, user["password_hash"]): raise AuthError(400, "原密码不正确")
    await request.app.state.pool.execute("UPDATE users SET password_hash=$2,token_version=token_version+1,must_change_password=false,updated_at=now() WHERE id=$1", user["id"], hash_password(body.new_password))
    return {"message": "密码已修改"}


@router.post("/auth/reset-password")
async def reset_password(body: ResetPasswordIn, request: Request):
    email = normalize_email(body.email); password_ok(body.new_password); await _verify_code(request, email, body.code)
    result = await request.app.state.pool.execute("UPDATE users SET password_hash=$2,token_version=token_version+1,must_change_password=false,updated_at=now() WHERE email=$1", email, hash_password(body.new_password))
    if result.endswith("0"): raise AuthError(404, "用户不存在")
    return {"message": "密码已重置"}


@router.get("/auth/me")
async def me(request: Request, user: Annotated[dict, Depends(get_current_user)]):
    linked = await request.app.state.pool.fetch("SELECT provider FROM oauth_accounts WHERE user_id=$1 ORDER BY provider", user["id"])
    return user_out(user, [x["provider"] for x in linked])


@router.put("/auth/profile")
async def profile(body: ProfileIn, request: Request, user: Annotated[dict, Depends(get_current_user)]):
    nickname = body.nickname.strip()
    if not nickname or len(nickname) > 80: raise AuthError(400, "昵称须为 1 到 80 个字符")
    row = await request.app.state.pool.fetchrow("UPDATE users SET nickname=$2,updated_at=now() WHERE id=$1 RETURNING *", user["id"], nickname)
    return user_out(dict(row))


@router.post("/auth/admin-login")
async def admin_login(body: AdminLoginIn, request: Request):
    allowed = {os.getenv("ADMIN_USERNAME", ""), os.getenv("ADMIN_EMAIL", "")}
    row = await request.app.state.pool.fetchrow("SELECT * FROM users WHERE email=$1 AND role='admin'", os.getenv("ADMIN_EMAIL", ""))
    if body.username not in allowed or not row or not row["is_active"] or not row["password_hash"] or not verify_password(body.password, row["password_hash"]):
        raise AuthError(401, "用户名或密码错误")
    return auth_response(dict(row))


def _provider_config(provider: str) -> dict:
    if provider not in PROVIDERS: raise AuthError(404, "不支持的登录方式")
    prefix = provider.upper(); client_id = os.getenv(f"{prefix}_CLIENT_ID", ""); secret = os.getenv(f"{prefix}_CLIENT_SECRET", "")
    if not client_id or not secret: raise AuthError(503, "第三方登录尚未配置")
    base = os.getenv("FRONTEND_URL", "").rstrip("/")
    if provider == "github": return {"client_id": client_id, "secret": secret, "authorize": "https://github.com/login/oauth/authorize", "token": "https://github.com/login/oauth/access_token", "redirect": f"{base}/auth/github/callback", "scope": "read:user user:email"}
    return {"client_id": client_id, "secret": secret, "authorize": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token", "redirect": f"{base}/auth/google/callback", "scope": "openid email profile"}


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48); digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@router.get("/auth/oauth/{provider}/authorize")
async def oauth_authorize(provider: str, request: Request, mode: str = "login", redirect: bool = False):
    cfg = _provider_config(provider)
    if mode not in ("login", "link"): raise AuthError(400, "mode 须为 login 或 link")
    user = await _bearer_user(request, mode == "link")
    state = secrets.token_urlsafe(32); verifier, challenge = _pkce()
    await request.app.state.redis.setex(f"auth:oauth:state:{state}", 600, json.dumps({"provider": provider, "verifier": verifier, "mode": mode, "user_id": user["id"] if user else None}))
    params = {"client_id": cfg["client_id"], "redirect_uri": cfg["redirect"], "scope": cfg["scope"], "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    if provider == "google": params["response_type"] = "code"
    url = cfg["authorize"] + "?" + urlencode(params)
    return RedirectResponse(url, 302) if redirect else {"url": url}


_RELAY_TARGETS = {"https://github.com/login/oauth/access_token":"github-token", "https://api.github.com/user":"github-user", "https://api.github.com/user/emails":"github-emails", "https://oauth2.googleapis.com/token":"google-token", "https://openidconnect.googleapis.com/v1/userinfo":"google-userinfo"}


async def _provider_request(client: httpx.AsyncClient, method: str, url: str, **kwargs) -> httpx.Response:
    relay, key = os.getenv("OAUTH_RELAY_URL"), os.getenv("OAUTH_RELAY_KEY")
    if not relay or not key: raise ValueError("OAuth relay is required")
    payload: dict[str, Any] = {"target": _RELAY_TARGETS[url], "method": method, "headers": kwargs.get("headers") or {}}
    if kwargs.get("json") is not None: payload["json"] = kwargs["json"]
    if kwargs.get("data") is not None: payload["data"] = kwargs["data"]
    logger = logging.getLogger(__name__)
    for attempt in range(2):
        try:
            response = await client.post(relay.rstrip("/"), headers={"X-Relay-Key": key}, json=payload, timeout=45)
            break
        except httpx.RequestError as exc:
            # Never log exception text/URLs, request bodies or credentials.
            logger.warning("OAuth relay target=%s status=unavailable error=%s attempt=%d", payload["target"], type(exc).__name__, attempt + 1)
            if attempt: raise
            await asyncio.sleep(1)
    try:
        response.raise_for_status()
        envelope = response.json()
        upstream = httpx.Response(int(envelope.get("status", 502)), text=str(envelope.get("body", "")), request=httpx.Request(method, url))
        upstream.raise_for_status()
        return upstream
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else response.status_code
        logger.warning("OAuth relay target=%s status=%s error=%s", payload["target"], status, type(exc).__name__)
        raise


async def _identity(provider: str, code: str, verifier: str) -> dict:
    cfg = _provider_config(provider)
    async with httpx.AsyncClient(trust_env=False) as client:
        if provider == "github":
            token = await _provider_request(client, "POST", cfg["token"], headers={"Accept":"application/json"}, json={"client_id":cfg["client_id"],"client_secret":cfg["secret"],"code":code,"redirect_uri":cfg["redirect"],"code_verifier":verifier})
            token.raise_for_status(); access = token.json().get("access_token")
            if not access: raise ValueError
            headers={"Authorization":f"Bearer {access}"}; profile=await _provider_request(client,"GET","https://api.github.com/user",headers=headers); emails=await _provider_request(client,"GET","https://api.github.com/user/emails",headers=headers)
            profile.raise_for_status(); emails.raise_for_status(); p=profile.json(); verified=next((x.get("email") for x in emails.json() if x.get("primary") and x.get("verified")), None) or next((x.get("email") for x in emails.json() if x.get("verified")), None)
            return {"provider_user_id":str(p["id"]),"email":verified,"verified":bool(verified),"nickname":p.get("name") or p.get("login"),"avatar":p.get("avatar_url"),"suggested":p.get("email")}
        token=await _provider_request(client,"POST",cfg["token"],data={"code":code,"client_id":cfg["client_id"],"client_secret":cfg["secret"],"redirect_uri":cfg["redirect"],"grant_type":"authorization_code","code_verifier":verifier}); token.raise_for_status(); access=token.json().get("access_token")
        if not access: raise ValueError
        info=await _provider_request(client,"GET","https://openidconnect.googleapis.com/v1/userinfo",headers={"Authorization":f"Bearer {access}"}); info.raise_for_status(); p=info.json()
        return {"provider_user_id":str(p["sub"]),"email":p.get("email"),"verified":p.get("email_verified") is True,"nickname":p.get("name"),"avatar":p.get("picture"),"suggested":p.get("email")}


@router.post("/auth/oauth/{provider}/callback")
async def oauth_callback(provider: str, body: OAuthCallbackIn, request: Request):
    raw = await request.app.state.redis.getdel(f"auth:oauth:state:{body.state}")
    if not raw: raise AuthError(400, "登录状态已过期或无效")
    state = json.loads(raw)
    if state["provider"] != provider: raise AuthError(400, "登录状态校验失败")
    try: identity = await _identity(provider, body.code, state["verifier"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "unavailable"
        logging.getLogger(__name__).warning("OAuth callback provider=%s status=%s error=%s", provider, status, type(exc).__name__)
        raise AuthError(400, "第三方授权失败，请重试") from None
    existing = await request.app.state.pool.fetchrow("SELECT * FROM oauth_accounts WHERE provider=$1 AND provider_user_id=$2", provider, identity["provider_user_id"])
    if state["mode"] == "link":
        uid = state.get("user_id")
        if existing and existing["user_id"] != uid: raise AuthError(409, "该第三方账号已绑定到其他用户")
        if not existing: await request.app.state.pool.execute("INSERT INTO oauth_accounts(user_id,provider,provider_user_id,provider_email) VALUES($1,$2,$3,$4)",uid,provider,identity["provider_user_id"],identity["email"])
        await request.app.state.pool.execute("UPDATE users SET avatar_url=COALESCE(avatar_url,$2),updated_at=now() WHERE id=$1",uid,identity["avatar"])
        row=await request.app.state.pool.fetchrow("SELECT * FROM users WHERE id=$1",uid); return auth_response(dict(row))
    if existing:
        row=await request.app.state.pool.fetchrow("SELECT * FROM users WHERE id=$1",existing["user_id"])
        if not row or not row["is_active"]: raise AuthError(403,"账号已被封禁，无法登录")
        return auth_response(dict(row))
    if identity["verified"] and identity["email"]:
        email=normalize_email(identity["email"])
        async with request.app.state.pool.acquire() as conn:
            async with conn.transaction():
                user,_=await upsert_user(conn,email,identity["nickname"],identity["avatar"])
                if not user["is_active"]: raise AuthError(403,"账号已被封禁，无法登录")
                await conn.execute("INSERT INTO oauth_accounts(user_id,provider,provider_user_id,provider_email) VALUES($1,$2,$3,$4)",user["id"],provider,identity["provider_user_id"],email)
        return auth_response(user)
    pending=secrets.token_urlsafe(32); await request.app.state.redis.setex(f"auth:oauth:pending:{pending}",900,json.dumps({"provider":provider,**identity}))
    return {"needs_email_binding":True,"pending_token":pending,"suggested_email":identity.get("suggested")}


@router.post("/auth/oauth/bind-email")
async def bind_email(body: BindEmailIn, request: Request):
    email=normalize_email(body.email); raw=await request.app.state.redis.get(f"auth:oauth:pending:{body.pending_token}")
    if not raw: raise AuthError(400,"绑定信息已过期")
    await _verify_code(request,email,body.code); identity=json.loads(raw)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            existing=await conn.fetchrow("SELECT user_id FROM oauth_accounts WHERE provider=$1 AND provider_user_id=$2",identity["provider"],identity["provider_user_id"])
            if existing: raise AuthError(409,"该第三方账号已绑定")
            user,_=await upsert_user(conn,email,identity.get("nickname"),identity.get("avatar"))
            if not user["is_active"]: raise AuthError(403,"账号已被封禁，无法登录")
            await conn.execute("INSERT INTO oauth_accounts(user_id,provider,provider_user_id,provider_email) VALUES($1,$2,$3,$4)",user["id"],identity["provider"],identity["provider_user_id"],email)
    await request.app.state.redis.delete(f"auth:oauth:pending:{body.pending_token}"); return auth_response(user)


@router.get("/auth/oauth/linked")
async def linked(request: Request, user: Annotated[dict, Depends(get_current_user)]):
    rows=await request.app.state.pool.fetch("SELECT provider,provider_email FROM oauth_accounts WHERE user_id=$1 ORDER BY provider",user["id"])
    return [dict(x) for x in rows]


@router.delete("/auth/oauth/linked/{provider}")
async def unlink(provider: str, request: Request, user: Annotated[dict, Depends(get_current_user)]):
    accounts=await request.app.state.pool.fetch("SELECT * FROM oauth_accounts WHERE user_id=$1",user["id"]); target=next((x for x in accounts if x["provider"]==provider),None)
    if not target: raise AuthError(404,"未绑定该账号")
    if len(accounts)==1 and not user["password_hash"]: raise AuthError(400,"这是唯一登录方式，请先设置密码或绑定其他账号")
    await request.app.state.pool.execute("DELETE FROM oauth_accounts WHERE id=$1",target["id"]); return {"message":"已解绑"}


@router.get("/admin/overview")
async def admin_overview(request: Request, _admin: Annotated[dict, Depends(get_current_admin)]):
    from .domain.npc.director import usage_today

    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT (SELECT count(*) FROM users) users_total,(SELECT count(*) FROM animals) animals_total,(SELECT count(*) FROM users WHERE created_at>=date_trunc('day',now())) today_new_users,(SELECT count(*) FROM animals WHERE guest_created AND owner_user_id IS NULL) unclaimed_guest_animals")
    return {**dict(row), "director_usage": await usage_today(pool)}


@router.get("/admin/users")
async def admin_users(request: Request, _admin: Annotated[dict, Depends(get_current_admin)], q: str="", page: int=1, page_size: int=20):
    page=max(1,page); page_size=min(100,max(1,page_size)); pattern=f"%{q.strip()}%"
    total=await request.app.state.pool.fetchval("SELECT count(*) FROM users WHERE email ILIKE $1 OR nickname ILIKE $1",pattern)
    rows=await request.app.state.pool.fetch("""SELECT u.id,u.email,u.nickname,u.avatar_url,u.role,u.is_active,u.created_at,
      COALESCE(array_agg(DISTINCT o.provider) FILTER (WHERE o.provider IS NOT NULL),'{}') linked_providers,count(DISTINCT a.id) animal_count
      FROM users u LEFT JOIN oauth_accounts o ON o.user_id=u.id LEFT JOIN animals a ON a.owner_user_id=u.id
      WHERE u.email ILIKE $1 OR u.nickname ILIKE $1 GROUP BY u.id ORDER BY u.created_at DESC LIMIT $2 OFFSET $3""",pattern,page_size,(page-1)*page_size)
    return {"items":[dict(x) for x in rows],"total":total,"page":page,"page_size":page_size}


@router.post("/admin/users/{user_id}/toggle-active")
async def toggle_user(user_id: int, request: Request, admin: Annotated[dict, Depends(get_current_admin)]):
    if user_id==admin["id"]: raise AuthError(400,"不能停用自己的账号")
    row=await request.app.state.pool.fetchrow("UPDATE users SET is_active=NOT is_active,updated_at=now() WHERE id=$1 RETURNING id,is_active",user_id)
    if not row: raise AuthError(404,"用户不存在")
    return dict(row)


@router.get("/admin/animals")
async def admin_animals(request: Request, _admin: Annotated[dict, Depends(get_current_admin)], page: int=1, page_size: int=20):
    page=max(1,page); page_size=min(100,max(1,page_size)); total=await request.app.state.pool.fetchval("SELECT count(*) FROM animals")
    rows=await request.app.state.pool.fetch("SELECT a.id,a.name,a.species_label,a.image_url,a.artist_name,a.guest_created,a.guest_released,a.owner_user_id,a.created_at,u.email owner_email FROM animals a LEFT JOIN users u ON u.id=a.owner_user_id ORDER BY a.created_at DESC LIMIT $1 OFFSET $2",page_size,(page-1)*page_size)
    return {"items":[dict(x) for x in rows],"total":total,"page":page,"page_size":page_size}


@router.delete("/admin/animals/{animal_id}")
async def admin_delete_animal(animal_id: int, request: Request, _admin: Annotated[dict, Depends(get_current_admin)]):
    if not await request.app.state.delete_animal(animal_id): raise AuthError(404,"动物不存在")
    return {"deleted":True,"animal_id":animal_id}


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
