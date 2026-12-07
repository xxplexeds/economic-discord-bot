from __future__ import annotations

import asyncio
import base64
import io
import hashlib
import hmac
import json
import logging
import os
import secrets
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal, Optional
from time import monotonic
from urllib.parse import urlencode, urlparse
from uuid import UUID

import aiohttp
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from balance_access import (
    BALANCE_COMMAND_MANAGER_DISCORD_ID,
    can_manage_balance_command_roles,
    has_balance_command_access,
)
from bank_images import center_crop_bank_banner
from badges import BADGE_ASSET_FILES, BADGE_TYPES, badge_definitions, get_member_badge_state, set_member_hidden_badges
from banks import (
    DEFAULT_BANK_MAINTENANCE_MESSAGE,
    BankError,
    create_bank,
    disband_bank,
    get_bank_system_controls,
    ensure_bank_action_enabled,
    update_bank_profile,
)
from challenges import (
    get_challenge_banner,
    get_challenge_channel_id,
    list_recent_challenges,
    new_challenge,
)
from database import get_session, session_scope
from economy import (
    get_player_profile,
    get_shop_inventory,
    get_transaction_history_page,
    record_transaction,
    remove_shop_inventory_item as remove_shop_inventory_purchase,
    set_shop_role_revocation_status,
)
from models import (
    Account,
    AdminAuditLog,
    AdminRoleGrant,
    AdminUserGrant,
    BalanceCommandRoleGrant,
    Bank,
    BankInvite,
    BankSystemSettings,
    BankMembership,
    BankTransaction,
    BadgeAsset,
    BadgeAssignment,
    ChallengeChannelConfig,
    DashboardSession,
    EconomyTestAccessSettings,
    EconomyTestRoleGrant,
    EconomyTransaction,
    LogChannelConfig,
    Player,
    ShopInventoryItem,
    ShopItem,
)

logger = logging.getLogger("fihcoin.dashboard")
router = APIRouter()

DISCORD_API = "https://discord.com/api/v10"
SESSION_COOKIE = "fihcoin_dashboard_session"
STATE_COOKIE = "fihcoin_oauth_state"
SESSION_LIFETIME = timedelta(days=7)
OAUTH_STATE_LIFETIME = 600
ADMINISTRATOR_PERMISSION = 1 << 3
MAX_BALANCE = Decimal("999999999999999999.99")
MANAGE_ROLES_PERMISSION = 1 << 28
MAX_BANK_IMAGE_BYTES = 8 * 1024 * 1024
BANK_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def _environment(name: str) -> str:
    return os.getenv(name, "").strip()


def _guild_id() -> int:
    value = _environment("RELEASE_GUILD_ID") or _environment("DISCORD_GUILD_ID")
    try:
        guild_id = int(value)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dashboard guild is not configured.",
        )
    if guild_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dashboard guild is not configured.",
        )
    return guild_id


def _oauth_config() -> tuple[str, str, str, str, str]:
    client_id = _environment("DISCORD_CLIENT_ID")
    client_secret = _environment("DISCORD_CLIENT_SECRET")
    session_secret = _environment("DASHBOARD_SESSION_SECRET")
    api_url = _environment("DASHBOARD_API_URL").rstrip("/")
    frontend_url = _environment("DASHBOARD_FRONTEND_URL").rstrip("/")
    if not all((client_id, client_secret, session_secret, api_url, frontend_url)):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dashboard authentication is not configured.",
        )
    if len(session_secret) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dashboard session secret must be at least 32 characters.",
        )
    for configured_url in (api_url, frontend_url):
        parsed_url = urlparse(configured_url)
        if (
            parsed_url.scheme not in {"http", "https"}
            or not parsed_url.hostname
            or parsed_url.path not in {"", "/"}
            or parsed_url.query
            or parsed_url.fragment
        ):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dashboard URLs must be valid public origins.",
            )
        if parsed_url.scheme != "https" and parsed_url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dashboard URLs must use HTTPS outside local development.",
            )
    return client_id, client_secret, session_secret, api_url, frontend_url


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _signed_state(state: str, verifier: str, secret: str) -> str:
    payload = json.dumps(
        {"state": state, "verifier": verifier, "expires": int(datetime.now(timezone.utc).timestamp()) + OAUTH_STATE_LIFETIME},
        separators=(",", ":"),
    ).encode()
    encoded = _b64encode(payload)
    signature = _b64encode(hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest())
    return f"{encoded}.{signature}"


def _verify_state(cookie: Optional[str], supplied_state: str, secret: str) -> str:
    if not cookie or "." not in cookie:
        raise HTTPException(status_code=400, detail="Invalid or expired Discord login state.")
    encoded, signature = cookie.rsplit(".", 1)
    expected = _b64encode(hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=400, detail="Invalid or expired Discord login state.")
    try:
        payload = json.loads(_b64decode(encoded))
        if (
            not hmac.compare_digest(str(payload["state"]), supplied_state)
            or int(payload["expires"]) < int(datetime.now(timezone.utc).timestamp())
        ):
            raise ValueError
        verifier = str(payload["verifier"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid or expired Discord login state.")
    return verifier


def _session_cookie_options(api_url: str, frontend_url: str) -> dict[str, Any]:
    api_host = urlparse(api_url).hostname
    frontend_host = urlparse(frontend_url).hostname
    secure = urlparse(api_url).scheme == "https"
    cross_site = api_host != frontend_host
    return {
        "secure": secure,
        "samesite": "none" if secure and cross_site else "lax",
    }


def _require_balance_access_manager(context: MemberContext) -> None:
    if not can_manage_balance_command_roles(context.session.discord_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the designated balance access manager can assign command roles.",
        )


async def _require_shop_access(context: MemberContext) -> None:
    role_ids = [int(role_id) for role_id in context.member.get("roles", [])]
    if not await has_balance_command_access(
        context.session.guild_id,
        context.session.discord_user_id,
        role_ids,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to manage the shop.",
        )


async def _shop_role_options(
    request: Request,
    guild_id: int,
) -> tuple[list[dict[str, Any]], dict[int, str]]:
    client_id = _environment("DISCORD_CLIENT_ID")
    try:
        bot_id = int(client_id)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The Discord bot application ID is not configured.",
        )
    roles, bot_member = await asyncio.gather(
        _discord_request(request, f"/guilds/{guild_id}/roles"),
        _discord_request(request, f"/guilds/{guild_id}/members/{bot_id}"),
    )
    if bot_member is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The Fihcoin bot is not a member of the configured server.",
        )

    role_names: dict[int, str] = {}
    role_positions: dict[int, int] = {}
    bot_permissions = 0
    bot_role_ids = {int(role_id) for role_id in bot_member.get("roles", [])}
    for role in roles:
        role_id = int(role["id"])
        role_names[role_id] = str(role.get("name", "Unknown role"))
        role_positions[role_id] = int(role.get("position", 0))
        if role_id in bot_role_ids:
            bot_permissions |= int(role.get("permissions", 0))
    bot_top_position = max(
        (role_positions.get(role_id, 0) for role_id in bot_role_ids),
        default=0,
    )
    can_assign_roles = bool(
        bot_permissions & (MANAGE_ROLES_PERMISSION | ADMINISTRATOR_PERMISSION)
    )
    assignable_roles = [
        {
            "id": str(role["id"]),
            "name": role_names[int(role["id"])],
            "position": role_positions[int(role["id"])],
        }
        for role in roles
        if can_assign_roles
        and int(role["id"]) != guild_id
        and not role.get("managed", False)
        and role_positions[int(role["id"])] < bot_top_position
    ]
    assignable_roles.sort(key=lambda role: (role["position"], role["name"]))
    return assignable_roles, role_names


def _validate_shop_role(role_id: Optional[int], assignable_roles: list[dict[str, Any]]) -> None:
    if role_id is not None and role_id not in {int(role["id"]) for role in assignable_roles}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Choose a role the bot is permitted to assign, or leave the role unset.",
        )


def _csrf_token(session_token: str) -> str:
    return hmac.new(
        session_token.encode(),
        b"fihcoin-dashboard-csrf",
        hashlib.sha256,
    ).hexdigest()


def _require_csrf(request: Request, csrf_header: Optional[str]) -> None:
    session_token = request.cookies.get(SESSION_COOKIE, "")
    expected = _csrf_token(session_token)
    if not csrf_header or not hmac.compare_digest(csrf_header, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")


def _discord_cache_ttl(path: str) -> int:
    """Cache frequently reused, read-only guild metadata to avoid duplicate API calls."""
    if path.endswith("/channels") or path.endswith("/roles"):
        return 60
    if "/members/" in path:
        return 15
    if path.startswith("/guilds/") and path.count("/") == 2:
        return 60
    return 0


def _can_use_stale_discord_cache(path: str, payload: Any) -> bool:
    """Only channel lists may fall back to stale data; they do not grant access."""
    return path.endswith("/channels") and payload is not None


def _discord_error_detail(
    path: str,
    status_code: int,
    discord_code: Optional[int] = None,
    retry_after: Optional[str] = None,
) -> str:
    if status_code == 401:
        return (
            "The dashboard's Discord bot token was rejected. Check that the API service's "
            "DISCORD_TOKEN matches the active Fihcoin bot token. A raw token or a single 'Bot ' prefix is accepted."
        )
    if status_code == 403:
        resource = (
            "server channels" if path.endswith("/channels")
            else "server roles" if path.endswith("/roles")
            else "server membership" if "/members/" in path
            else "the configured Discord server"
        )
        if discord_code == 50001:
            return (
                f"The Fihcoin bot cannot access {resource}. Confirm it is still in the configured "
                "server and can view the channels you want to use."
            )
        if discord_code == 50013:
            return (
                f"The Fihcoin bot is missing a Discord permission needed to access {resource}. "
                "Review its server and channel permissions."
            )
        return (
            f"Discord denied access to {resource}. Confirm the Fihcoin bot is in the configured "
            "server and has permission to view the relevant channels."
        )
    if status_code == 404:
        return (
            "Discord could not find the configured server or requested resource. "
            "Check RELEASE_GUILD_ID / DISCORD_GUILD_ID."
        )
    if status_code == 429:
        wait = f" Retry after {retry_after} seconds." if retry_after else " Please retry shortly."
        return "Discord is rate-limiting this dashboard request." + wait
    if status_code >= 500:
        return "Discord is temporarily unavailable. Please retry shortly."
    resource = (
        "server channels" if path.endswith("/channels")
        else "server roles" if path.endswith("/roles")
        else "server membership" if "/members/" in path
        else "Discord server data"
    )
    return f"Could not load {resource} from Discord (HTTP {status_code})."


async def _discord_request(
    request: Request,
    path: str,
    *,
    params: Optional[dict[str, str]] = None,
    not_found_ok: bool = False,
) -> Any:
    bot_token = _environment("DISCORD_TOKEN")
    if not bot_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The API service is missing the DISCORD_TOKEN environment variable.",
        )

    client: aiohttp.ClientSession = request.app.state.http_session
    ttl = _discord_cache_ttl(path) if request.method == "GET" else 0
    cache = getattr(request.app.state, "discord_get_cache", None)
    locks = getattr(request.app.state, "discord_get_cache_locks", None)
    cache_key = (path, tuple(sorted((params or {}).items())))

    async def fetch_from_discord() -> Any:
        try:
            async with client.get(
                f"{DISCORD_API}{path}",
                headers={"Authorization": f"Bot {bot_token.removeprefix('Bot ').strip()}"},
                params=params,
            ) as response:
                if response.status == 404 and not_found_ok:
                    return None
                if response.status >= 400:
                    payload: dict[str, Any] = {}
                    try:
                        response_payload = await response.json(content_type=None)
                        if isinstance(response_payload, dict):
                            payload = response_payload
                    except (aiohttp.ContentTypeError, json.JSONDecodeError, ValueError):
                        pass
                    discord_code = payload.get("code")
                    retry_after = response.headers.get("Retry-After")
                    logger.warning(
                        "Discord GET %s failed: HTTP %s, Discord code %s, message %s",
                        path,
                        response.status,
                        discord_code,
                        payload.get("message", "unavailable"),
                    )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail=_discord_error_detail(
                            path,
                            response.status,
                            discord_code if isinstance(discord_code, int) else None,
                            retry_after,
                        ),
                    )
                return await response.json()
        except HTTPException:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError):
            logger.exception("Could not reach Discord while requesting %s.", path)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Discord is temporarily unreachable. Please retry shortly.",
            )

    if ttl <= 0 or cache is None or locks is None:
        return await fetch_from_discord()

    lock = locks.setdefault(cache_key, asyncio.Lock())
    async with lock:
        stale_payload = None
        cached = cache.get(cache_key)
        if cached is not None:
            expires_at, cached_payload = cached
            if expires_at > monotonic():
                return cached_payload
            stale_payload = cached_payload
            cache.pop(cache_key, None)

        try:
            payload = await fetch_from_discord()
        except HTTPException:
            if request.method == "GET" and _can_use_stale_discord_cache(path, stale_payload):
                logger.warning("Serving the last successful channel list after a Discord API failure.")
                cache[cache_key] = (monotonic() + 15, stale_payload)
                return stale_payload
            raise
        cache[cache_key] = (monotonic() + ttl, payload)
        if len(cache) > 512:
            now = monotonic()
            expired_keys = [
                key for key, (expires_at, _) in cache.items()
                if expires_at <= now
            ]
            for key in expired_keys:
                cache.pop(key, None)
        return payload


async def _current_member(request: Request, guild_id: int, discord_user_id: int) -> Optional[dict[str, Any]]:
    return await _discord_request(
        request,
        f"/guilds/{guild_id}/members/{discord_user_id}",
        not_found_ok=True,
    )


def _has_discord_administrator_permission(
    discord_user_id: int,
    guild: dict[str, Any],
    member: dict[str, Any],
    roles: list[dict[str, Any]],
) -> bool:
    if int(guild.get("owner_id", 0)) == discord_user_id:
        return True

    member_role_ids = {int(role_id) for role_id in member.get("roles", [])}
    for role in roles:
        try:
            if int(role["id"]) in member_role_ids and int(role["permissions"]) & ADMINISTRATOR_PERMISSION:
                return True
        except (KeyError, TypeError, ValueError):
            continue
    return False


async def _has_admin_access(
    request: Request,
    db: AsyncSession,
    guild_id: int,
    discord_user_id: int,
    member: dict[str, Any],
) -> bool:
    user_grant = await db.scalar(
        select(AdminUserGrant.id).where(
            AdminUserGrant.guild_id == guild_id,
            AdminUserGrant.discord_user_id == discord_user_id,
            AdminUserGrant.is_active.is_(True),
        ).limit(1)
    )
    if user_grant is not None:
        return True

    guild, roles = await asyncio.gather(
        _discord_request(request, f"/guilds/{guild_id}"),
        _discord_request(request, f"/guilds/{guild_id}/roles"),
    )
    if _has_discord_administrator_permission(discord_user_id, guild, member, roles):
        return True

    role_ids = [int(role_id) for role_id in member.get("roles", [])]
    if not role_ids:
        return False
    role_grant = await db.scalar(
        select(AdminRoleGrant.id).where(
            AdminRoleGrant.guild_id == guild_id,
            AdminRoleGrant.discord_role_id.in_(role_ids),
            AdminRoleGrant.is_active.is_(True),
        ).limit(1)
    )
    return role_grant is not None


@dataclass
class MemberContext:
    session: DashboardSession
    member: dict[str, Any]


async def get_dashboard_session(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> DashboardSession:
    session_token = request.cookies.get(SESSION_COOKIE)
    if not session_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in with Discord.")

    token_hash = hashlib.sha256(session_token.encode()).hexdigest()
    dashboard_session = await db.scalar(
        select(DashboardSession).where(DashboardSession.token_hash == token_hash)
    )
    if (
        dashboard_session is None
        or dashboard_session.expires_at <= datetime.now(timezone.utc)
    ):
        if dashboard_session is not None:
            await db.delete(dashboard_session)
            await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your session has expired.")
    return dashboard_session


async def get_member_context(
    request: Request,
    dashboard_session: DashboardSession = Depends(get_dashboard_session),
    db: AsyncSession = Depends(get_session),
) -> MemberContext:
    member = await _current_member(
        request,
        dashboard_session.guild_id,
        dashboard_session.discord_user_id,
    )
    if member is None:
        await db.delete(dashboard_session)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are no longer a member of the configured Discord server.",
        )
    return MemberContext(session=dashboard_session, member=member)


async def require_admin(
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
) -> MemberContext:
    if not await _has_admin_access(
        request,
        db,
        context.session.guild_id,
        context.session.discord_user_id,
        context.member,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access is required.")
    return context


@router.get("/auth/login")
async def login() -> Response:
    client_id, _, session_secret, api_url, _ = _oauth_config()
    _guild_id()
    if not _environment("DISCORD_TOKEN"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Discord membership verification is not configured.",
        )
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = _b64encode(hashlib.sha256(verifier.encode()).digest())
    redirect_uri = f"{api_url}/auth/callback"
    params = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "identify",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    redirect = RedirectResponse(f"https://discord.com/oauth2/authorize?{params}")
    redirect.set_cookie(
        STATE_COOKIE,
        _signed_state(state, verifier, session_secret),
        max_age=OAUTH_STATE_LIFETIME,
        httponly=True,
        secure=api_url.startswith("https://"),
        samesite="lax",
        path="/auth",
    )
    return redirect


@router.get("/auth/callback")
async def oauth_callback(
    request: Request,
    code: str,
    state: str,
) -> Response:
    client_id, client_secret, session_secret, api_url, frontend_url = _oauth_config()
    verifier = _verify_state(request.cookies.get(STATE_COOKIE), state, session_secret)
    redirect_uri = f"{api_url}/auth/callback"
    client: aiohttp.ClientSession = request.app.state.http_session

    try:
        async with client.post(
            f"{DISCORD_API}/oauth2/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ) as token_response:
            if token_response.status >= 400:
                raise HTTPException(status_code=401, detail="Discord login could not be completed.")
            token_data = await token_response.json()
        async with client.get(
            f"{DISCORD_API}/users/@me",
            headers={"Authorization": f"Bearer {token_data['access_token']}"},
        ) as user_response:
            if user_response.status >= 400:
                raise HTTPException(status_code=401, detail="Discord login could not be completed.")
            discord_user = await user_response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError):
        logger.exception("Discord OAuth exchange failed.")
        raise HTTPException(status_code=502, detail="Discord login is temporarily unavailable.")

    try:
        discord_user_id = int(discord_user["id"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Discord did not return a valid user profile.")
    guild_id = _guild_id()
    member = await _current_member(request, guild_id, discord_user_id)
    if member is None:
        redirect = RedirectResponse(f"{frontend_url}/?login_error=not_member", status_code=303)
        redirect.delete_cookie(STATE_COOKIE, path="/auth")
        return redirect

    session_token = secrets.token_urlsafe(48)
    dashboard_session = DashboardSession(
        token_hash=hashlib.sha256(session_token.encode()).hexdigest(),
        discord_user_id=discord_user_id,
        guild_id=guild_id,
        expires_at=datetime.now(timezone.utc) + SESSION_LIFETIME,
    )
    async with session_scope() as db:
        async with db.begin():
            db.add(dashboard_session)

    redirect = RedirectResponse(frontend_url, status_code=303)
    cookie_options = _session_cookie_options(api_url, frontend_url)
    redirect.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        secure=cookie_options["secure"],
        samesite=cookie_options["samesite"],
        path="/",
    )
    redirect.delete_cookie(STATE_COOKIE, path="/auth")
    return redirect


@router.get("/auth/me")
async def auth_me(
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    session_token = request.cookies.get(SESSION_COOKIE, "")
    user = context.member.get("user", {})
    return {
        "user": {
            "id": str(context.session.discord_user_id),
            "username": user.get("username", "Discord member"),
            "global_name": user.get("global_name"),
            "avatar_url": _avatar_url(user),
        },
        "guild_id": str(context.session.guild_id),
        "is_admin": await _has_admin_access(
            request,
            db,
            context.session.guild_id,
            context.session.discord_user_id,
            context.member,
        ),
        "can_manage_balance_command_roles": can_manage_balance_command_roles(
            context.session.discord_user_id
        ),
        "can_manage_shop": await has_balance_command_access(
            context.session.guild_id,
            context.session.discord_user_id,
            [int(role_id) for role_id in context.member.get("roles", [])],
        ),
        "csrf_token": _csrf_token(session_token),
    }


@router.post("/auth/logout")
async def logout(
    request: Request,
    response: Response,
    dashboard_session: DashboardSession = Depends(get_dashboard_session),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, bool]:
    _require_csrf(request, csrf_token)
    await db.delete(dashboard_session)
    await db.commit()
    api_url = _environment("DASHBOARD_API_URL")
    frontend_url = _environment("DASHBOARD_FRONTEND_URL")
    options = _session_cookie_options(api_url, frontend_url) if api_url and frontend_url else {"secure": False, "samesite": "lax"}
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        secure=options["secure"],
        httponly=True,
        samesite=options["samesite"],
    )
    return {"ok": True}


def _avatar_url(user: dict[str, Any]) -> Optional[str]:
    user_id = str(user.get("id", ""))
    avatar = user.get("avatar")
    if not user_id or not avatar:
        return None
    extension = "gif" if str(avatar).startswith("a_") else "png"
    return f"https://cdn.discordapp.com/avatars/{user_id}/{avatar}.{extension}?size=128"


def _member_name(member: dict[str, Any]) -> str:
    user = member.get("user", {})
    return member.get("nick") or user.get("global_name") or user.get("username") or str(user.get("id", "Member"))


def _validate_bank_image(data: bytes, content_type: str) -> None:
    _validate_uploaded_image(data, content_type, "Bank images")


def _validate_uploaded_image(data: bytes, content_type: str, label: str) -> None:
    if len(data) > MAX_BANK_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"{label} must be 8 MB or smaller.",
        )
    signatures = {
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/gif": data.startswith((b"GIF87a", b"GIF89a")),
        "image/webp": len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    if content_type not in BANK_IMAGE_TYPES or not signatures.get(content_type, False):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{label} must be valid PNG, JPEG, GIF, or WebP files.",
        )


async def _read_bank_image(
    upload: Optional[UploadFile],
    *,
    slot: Literal["banner", "logo"],
) -> Optional[tuple[bytes, str]]:
    if upload is None:
        return None
    content_type = (upload.content_type or "").lower()
    if content_type not in BANK_IMAGE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Bank images must be PNG, JPEG, GIF, or WebP files.",
        )
    data = await upload.read(MAX_BANK_IMAGE_BYTES + 1)
    if len(data) > MAX_BANK_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Each bank image must be 8 MB or smaller.",
        )
    _validate_bank_image(data, content_type)
    if slot == "banner":
        try:
            data = center_crop_bank_banner(data, content_type)
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error
        if len(data) > MAX_BANK_IMAGE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="The cropped bank banner must be 8 MB or smaller.",
            )
    return data, content_type


async def _read_shop_image(upload: UploadFile) -> tuple[bytes, str]:
    content_type = (upload.content_type or "").lower()
    if content_type not in BANK_IMAGE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Shop item images must be PNG, JPEG, GIF, or WebP files.",
        )
    data = await upload.read(MAX_BANK_IMAGE_BYTES + 1)
    if len(data) > MAX_BANK_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Shop item images must be 8 MB or smaller.",
        )
    _validate_uploaded_image(data, content_type, "Shop item images")
    return data, content_type


async def _read_challenge_banner(
    upload: Optional[UploadFile],
) -> Optional[tuple[bytes, str]]:
    if upload is None:
        return None
    content_type = (upload.content_type or "").lower()
    if content_type not in BANK_IMAGE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Challenge banners must be PNG, JPEG, GIF, or WebP images.",
        )
    data = await upload.read(MAX_BANK_IMAGE_BYTES + 1)
    if len(data) > MAX_BANK_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Challenge banners must be 8 MB or smaller.",
        )
    _validate_uploaded_image(data, content_type, "Challenge banners")
    try:
        cropped = center_crop_bank_banner(data, content_type)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    if len(cropped) > MAX_BANK_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="The cropped challenge banner must be 8 MB or smaller.",
        )
    return cropped, content_type


def _bank_image_url(bank: Bank, slot: str) -> Optional[str]:
    if getattr(bank, f"{slot}_data") is not None:
        return f"/api/banks/{bank.id}/images/{slot}"
    return getattr(bank, f"{slot}_url")


def _bank_payload(bank: Bank, discord_user_id: int) -> dict[str, Any]:
    return {
        "id": str(bank.id),
        "name": bank.name,
        "description": bank.description,
        "banner_url": _bank_image_url(bank, "banner"),
        "logo_url": _bank_image_url(bank, "logo"),
        "is_owner": bank.owner_discord_id == discord_user_id,
        "owner_id": str(bank.owner_discord_id),
        "balance": str(bank.balance),
    }


async def _notify_bank_reassignment(
    request: Request,
    discord_user_id: int,
    old_bank_name: Optional[str],
    new_bank_name: str,
) -> bool:
    bot_token = _environment("DISCORD_TOKEN")
    if not bot_token:
        return False
    client: aiohttp.ClientSession = request.app.state.http_session
    headers = {"Authorization": f"Bot {bot_token}"}
    old_bank = old_bank_name or "no bank"
    try:
        async with client.post(
            f"{DISCORD_API}/users/@me/channels",
            headers=headers,
            json={"recipient_id": str(discord_user_id)},
        ) as response:
            if response.status >= 400:
                logger.warning("Discord could not open a bank reassignment DM (HTTP %s).", response.status)
                return False
            channel = await response.json()
        channel_id = channel.get("id")
        if not channel_id:
            logger.warning("Discord returned no DM channel for bank reassignment notification.")
            return False
        async with client.post(
            f"{DISCORD_API}/channels/{channel_id}/messages",
            headers=headers,
            json={
                "content": (
                    f"An administrator moved your bank membership from **{old_bank}** "
                    f"to **{new_bank_name}**. Your wallet balance and both bank vaults "
                    "were unchanged."
                ),
                "allowed_mentions": {"parse": []},
            },
        ) as response:
            if response.status >= 400:
                logger.warning("Discord could not send a bank reassignment DM (HTTP %s).", response.status)
                return False
        return True
    except (aiohttp.ClientError, asyncio.TimeoutError):
        logger.exception("Could not send bank reassignment notification to Discord user %s.", discord_user_id)
        return False


@router.get("/api/me")
async def member_dashboard(
    context: MemberContext = Depends(get_member_context),
) -> dict[str, Any]:
    user = context.member.get("user", {})
    wallet, rank, created_at, transaction_count = await get_player_profile(
        context.session.guild_id,
        context.session.discord_user_id,
    )
    return {
        "user": {
            "id": str(context.session.discord_user_id),
            "name": _member_name(context.member),
            "username": user.get("username", "Discord member"),
            "avatar_url": _avatar_url(user),
        },
        "wallet": str(wallet),
        "rank": rank,
        "account_created_at": created_at.isoformat(),
        "transaction_count": transaction_count,
    }


@router.get("/api/me/transactions")
async def member_transactions(
    context: MemberContext = Depends(get_member_context),
    limit: int = Query(default=10, ge=1, le=25),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    transactions, total = await get_transaction_history_page(
        context.session.guild_id,
        context.session.discord_user_id,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [
            {
                "id": str(transaction.id),
                "type": transaction.transaction_type,
                "amount": str(transaction.amount),
                "fee": str(transaction.fee),
                "note": transaction.note,
                "sender_id": str(transaction.sender_discord_id) if transaction.sender_discord_id else None,
                "recipient_id": str(transaction.recipient_discord_id) if transaction.recipient_discord_id else None,
                "created_at": transaction.created_at.isoformat(),
            }
            for transaction in transactions
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/api/me/bank")
async def member_bank(
    context: MemberContext = Depends(get_member_context),
) -> dict[str, Any]:
    async with session_scope() as db:
        bank = await db.scalar(
            select(Bank)
            .join(BankMembership, BankMembership.bank_id == Bank.id)
            .where(
                Bank.guild_id == context.session.guild_id,
                BankMembership.guild_id == context.session.guild_id,
                BankMembership.discord_user_id == context.session.discord_user_id,
            )
        )
    return {
        "bank": (
            _bank_payload(bank, context.session.discord_user_id)
            if bank is not None
            else None
        )
    }


@router.get("/api/banks/{bank_id}/images/{slot}")
async def bank_image(bank_id: UUID, slot: Literal["banner", "logo"]) -> Response:
    async with session_scope() as db:
        bank = await db.scalar(select(Bank).where(Bank.id == bank_id))
        if bank is None:
            raise HTTPException(status_code=404, detail="Bank image not found.")
        data = getattr(bank, f"{slot}_data")
        content_type = getattr(bank, f"{slot}_content_type")
    if data is None or content_type not in BANK_IMAGE_TYPES:
        raise HTTPException(status_code=404, detail="Bank image not found.")
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=60",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/api/me/bank")
async def create_member_bank(
    request: Request,
    name: str = Form(min_length=2, max_length=32),
    description: Optional[str] = Form(default=None, max_length=500),
    banner: Optional[UploadFile] = File(default=None),
    logo: Optional[UploadFile] = File(default=None),
    context: MemberContext = Depends(get_member_context),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    banner_image, logo_image = await asyncio.gather(
        _read_bank_image(banner, slot="banner"),
        _read_bank_image(logo, slot="logo"),
    )
    try:
        bank = await create_bank(
            context.session.guild_id,
            context.session.discord_user_id,
            name,
            description=description,
            banner_data=banner_image[0] if banner_image else None,
            banner_content_type=banner_image[1] if banner_image else None,
            logo_data=logo_image[0] if logo_image else None,
            logo_content_type=logo_image[1] if logo_image else None,
        )
    except BankError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return {"bank": _bank_payload(bank, context.session.discord_user_id)}


@router.put("/api/me/bank")
async def edit_member_bank(
    request: Request,
    name: str = Form(min_length=2, max_length=32),
    description: Optional[str] = Form(default=None, max_length=500),
    banner: Optional[UploadFile] = File(default=None),
    logo: Optional[UploadFile] = File(default=None),
    context: MemberContext = Depends(get_member_context),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    banner_image, logo_image = await asyncio.gather(
        _read_bank_image(banner, slot="banner"),
        _read_bank_image(logo, slot="logo"),
    )
    try:
        bank = await update_bank_profile(
            context.session.guild_id,
            context.session.discord_user_id,
            name,
            description=description,
            banner_data=banner_image[0] if banner_image else None,
            banner_content_type=banner_image[1] if banner_image else None,
            logo_data=logo_image[0] if logo_image else None,
            logo_content_type=logo_image[1] if logo_image else None,
        )
    except BankError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return {"bank": _bank_payload(bank, context.session.discord_user_id)}


class BankDisbandRequest(BaseModel):
    confirmation_name: str = Field(min_length=2, max_length=32)


@router.delete("/api/me/bank")
async def disband_member_bank(
    payload: BankDisbandRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, str]:
    _require_csrf(request, csrf_token)
    try:
        name = await disband_bank(
            context.session.guild_id,
            context.session.discord_user_id,
            payload.confirmation_name,
        )
    except BankError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return {"name": name}


@router.get("/api/admin/overview")
async def admin_overview(
    context: MemberContext = Depends(require_admin),
) -> dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    async with session_scope() as db:
        player_count = await db.scalar(
            select(func.count(Player.id)).where(Player.guild_id == context.session.guild_id)
        )
        wallet_total = await db.scalar(
            select(func.coalesce(func.sum(Account.balance), 0))
            .join(Player, Account.player_id == Player.id)
            .where(
                Player.guild_id == context.session.guild_id,
                Account.account_type == "wallet",
            )
        )
        shared_bank_total = await db.scalar(
            select(func.coalesce(func.sum(Bank.balance), 0)).where(
                Bank.guild_id == context.session.guild_id
            )
        )
        recent_count, recent_volume = (
            await db.execute(
                select(
                    func.count(EconomyTransaction.id),
                    func.coalesce(func.sum(EconomyTransaction.amount), 0),
                ).where(
                    EconomyTransaction.guild_id == context.session.guild_id,
                    EconomyTransaction.created_at >= since,
                )
            )
        ).one()
        recent = await db.scalars(
            select(EconomyTransaction)
            .where(EconomyTransaction.guild_id == context.session.guild_id)
            .order_by(EconomyTransaction.created_at.desc(), EconomyTransaction.id.desc())
            .limit(8)
        )

    recent_items = [
        {
            "id": str(item.id),
            "type": item.transaction_type,
            "amount": str(item.amount),
            "created_at": item.created_at.isoformat(),
            "actor_id": str(item.actor_discord_id) if item.actor_discord_id else None,
        }
        for item in recent
    ]
    return {
        "members": int(player_count or 0),
        "wallet_total": str(wallet_total),
        "shared_bank_total": str(shared_bank_total or 0),
        "circulation": str(wallet_total + (shared_bank_total or 0)),
        "transactions_24h": int(recent_count or 0),
        "volume_24h": str(recent_volume),
        "recent_transactions": recent_items,
    }


@router.get("/api/admin/banks")
async def list_guild_banks(
    context: MemberContext = Depends(require_admin),
) -> dict[str, Any]:
    async with session_scope() as db:
        rows = await db.execute(
            select(Bank, func.count(BankMembership.id))
            .outerjoin(BankMembership, BankMembership.bank_id == Bank.id)
            .where(Bank.guild_id == context.session.guild_id)
            .group_by(Bank.id)
            .order_by(Bank.name)
        )
        items = [
            {
                "id": str(bank.id),
                "name": bank.name,
                "owner_id": str(bank.owner_discord_id),
                "member_count": member_count,
                "admin_status": bank.admin_status,
            }
            for bank, member_count in rows.all()
        ]
    return {"items": items}




class BankAdminStatusRequest(BaseModel):
    status: Literal["verified", "verified_plus", "suspended"]


@router.put("/api/admin/banks/{bank_id}/status")
async def update_admin_bank_status(
    bank_id: UUID,
    payload: BankAdminStatusRequest,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    bank = await db.scalar(
        select(Bank).where(Bank.id == bank_id, Bank.guild_id == context.session.guild_id).with_for_update()
    )
    if bank is None:
        raise HTTPException(status_code=404, detail="That bank was not found in this server.")
    previous_status = bank.admin_status
    bank.admin_status = payload.status
    db.add(AdminAuditLog(
        guild_id=context.session.guild_id,
        actor_discord_id=context.session.discord_user_id,
        action="bank_status_updated",
        target_type="bank",
        target_id=str(bank.id),
        details={"bank_name": bank.name, "previous_status": previous_status, "new_status": payload.status},
    ))
    await db.commit()
    return {"id": str(bank.id), "name": bank.name, "admin_status": bank.admin_status}


class BadgeAssetsArchiveRequest(BaseModel):
    archive_base64: str = Field(min_length=16, max_length=3_000_000)


class BadgeAssignmentRequest(BaseModel):
    target_type: Literal["user", "role"]
    target_id: int = Field(gt=0)
    badge_types: list[str] = Field(min_length=1, max_length=7)

    @field_validator("badge_types")
    @classmethod
    def validate_badge_types(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("Choose each badge type only once.")
        unknown = sorted(set(values) - set(BADGE_TYPES))
        if unknown:
            raise ValueError(f"Unknown badge type: {', '.join(unknown)}")
        return values


class MemberBadgePreferencesRequest(BaseModel):
    hidden_badge_types: list[str] = Field(default_factory=list, max_length=7)


async def _admin_badge_payload(
    request: Request,
    context: MemberContext,
    db: AsyncSession,
) -> dict[str, Any]:
    guild_id = context.session.guild_id
    roles = await _discord_request(request, f"/guilds/{guild_id}/roles")
    role_names = {int(role["id"]): str(role.get("name", "Unknown role")) for role in roles}
    assignments = await db.scalars(
        select(BadgeAssignment)
        .where(BadgeAssignment.guild_id == guild_id)
        .order_by(BadgeAssignment.created_at.desc(), BadgeAssignment.id.desc())
    )
    assets = await db.scalars(
        select(BadgeAsset).where(BadgeAsset.guild_id == guild_id)
    )
    asset_status = {
        item.badge_type: {
            "file_name": item.file_name,
            "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        }
        for item in assets
    }
    return {
        "types": badge_definitions(),
        "assets": asset_status,
        "roles": [
            {"id": str(role["id"]), "name": str(role.get("name", "Unknown role"))}
            for role in roles
            if int(role["id"]) != guild_id
        ],
        "assignments": [
            {
                "id": str(item.id),
                "target_type": item.target_type,
                "target_id": str(item.target_id),
                "target_name": (
                    role_names.get(item.target_id, f"Role {item.target_id}")
                    if item.target_type == "role"
                    else f"User {item.target_id}"
                ),
                "badge_type": item.badge_type,
                "badge_label": BADGE_TYPES[item.badge_type]["label"],
                "badge_emoji": BADGE_TYPES[item.badge_type]["emoji"],
                "assigned_by": str(item.assigned_by),
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in assignments
            if item.badge_type in BADGE_TYPES
        ],
    }


@router.get("/api/me/badges")
async def member_badge_preferences(
    context: MemberContext = Depends(get_member_context),
) -> dict[str, Any]:
    role_ids = [int(role_id) for role_id in context.member.get("roles", [])]
    return await get_member_badge_state(
        context.session.guild_id,
        context.session.discord_user_id,
        role_ids,
    )


@router.put("/api/me/badges")
async def update_member_badge_preferences(
    payload: MemberBadgePreferencesRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    role_ids = [int(role_id) for role_id in context.member.get("roles", [])]
    try:
        return await set_member_hidden_badges(
            context.session.guild_id,
            context.session.discord_user_id,
            role_ids,
            payload.hidden_badge_types,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/api/admin/badges")
async def list_admin_badges(
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _admin_badge_payload(request, context, db)



@router.put("/api/admin/badges/assets")
async def upload_admin_badge_assets(
    payload: BadgeAssetsArchiveRequest,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    try:
        archive_bytes = base64.b64decode(payload.archive_base64, validate=True)
    except (ValueError, base64.binascii.Error) as error:
        raise HTTPException(status_code=400, detail="The badge archive is not valid base64.") from error
    if len(archive_bytes) > 2_000_000:
        raise HTTPException(status_code=413, detail="The badge archive must be 2 MB or smaller.")

    supported_files: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            entries = archive.infolist()
            if len(entries) > 100:
                raise HTTPException(status_code=400, detail="The badge archive contains too many files.")
            for info in entries:
                if info.is_dir():
                    continue
                file_name = info.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
                if file_name not in set(BADGE_ASSET_FILES.values()):
                    continue
                if info.file_size > 512_000:
                    raise HTTPException(status_code=413, detail=f"{file_name} is too large.")
                image_data = archive.read(info)
                if not image_data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise HTTPException(status_code=400, detail=f"{file_name} must be a PNG image.")
                supported_files[file_name] = image_data
    except zipfile.BadZipFile as error:
        raise HTTPException(status_code=400, detail="Upload a valid ZIP file containing the badge PNGs.") from error

    if not supported_files:
        raise HTTPException(
            status_code=400,
            detail="No supported badge PNGs were found. Expected administrator.png, moderator.png, tester.png, verified.png, and verifiedplus.png.",
        )

    guild_id = context.session.guild_id
    saved_types: list[str] = []
    for badge_type, file_name in BADGE_ASSET_FILES.items():
        image_data = supported_files.get(file_name)
        if image_data is None:
            continue
        asset = await db.scalar(
            select(BadgeAsset)
            .where(
                BadgeAsset.guild_id == guild_id,
                BadgeAsset.badge_type == badge_type,
            )
            .with_for_update()
        )
        if asset is None:
            asset = BadgeAsset(
                guild_id=guild_id,
                badge_type=badge_type,
                file_name=file_name,
                content_type="image/png",
                image_data=image_data,
                updated_by=context.session.discord_user_id,
            )
            db.add(asset)
        else:
            asset.file_name = file_name
            asset.content_type = "image/png"
            asset.image_data = image_data
            asset.updated_by = context.session.discord_user_id
        saved_types.append(badge_type)

    db.add(
        AdminAuditLog(
            guild_id=guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="badge_assets_uploaded",
            target_type="badge_assets",
            target_id=str(guild_id),
            details={"badge_types": saved_types},
        )
    )
    await db.commit()
    return await _admin_badge_payload(request, context, db)


@router.post("/api/admin/badges")
async def create_admin_badge_assignments(
    payload: BadgeAssignmentRequest,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    guild_id = context.session.guild_id
    if payload.target_type == "user" and len(payload.badge_types) != 1:
        raise HTTPException(status_code=400, detail="Set exactly one badge for an individual member.")

    roles = await _discord_request(request, f"/guilds/{guild_id}/roles")
    if payload.target_type == "role":
        valid_role_ids = {
            int(role["id"])
            for role in roles
            if int(role["id"]) != guild_id
        }
        if payload.target_id not in valid_role_ids:
            raise HTTPException(status_code=400, detail="Choose a role from this server.")
    else:
        target_member = await _current_member(request, guild_id, payload.target_id)
        if target_member is None:
            raise HTTPException(
                status_code=404,
                detail="The selected user is not a member of this Discord server.",
            )

    created_badges: list[str] = []
    replaced_badges: list[str] = []
    if payload.target_type == "user":
        existing_badges = await db.scalars(
            select(BadgeAssignment.badge_type).where(
                BadgeAssignment.guild_id == guild_id,
                BadgeAssignment.target_type == "user",
                BadgeAssignment.target_id == payload.target_id,
            )
        )
        replaced_badges = list(existing_badges.all())
        await db.execute(
            delete(BadgeAssignment).where(
                BadgeAssignment.guild_id == guild_id,
                BadgeAssignment.target_type == "user",
                BadgeAssignment.target_id == payload.target_id,
            )
        )

    for badge_type in payload.badge_types:
        existing = await db.scalar(
            select(BadgeAssignment.id).where(
                BadgeAssignment.guild_id == guild_id,
                BadgeAssignment.target_type == payload.target_type,
                BadgeAssignment.target_id == payload.target_id,
                BadgeAssignment.badge_type == badge_type,
            )
        )
        if existing is not None:
            continue
        db.add(
            BadgeAssignment(
                guild_id=guild_id,
                target_type=payload.target_type,
                target_id=payload.target_id,
                badge_type=badge_type,
                assigned_by=context.session.discord_user_id,
            )
        )
        created_badges.append(badge_type)

    if created_badges or replaced_badges:
        db.add(
            AdminAuditLog(
                guild_id=guild_id,
                actor_discord_id=context.session.discord_user_id,
                action="badge_set" if payload.target_type == "user" else "badges_assigned",
                target_type=payload.target_type,
                target_id=str(payload.target_id),
                details={
                    "badge_types": created_badges,
                    "replaced_badge_types": replaced_badges,
                },
            )
        )
    await db.commit()
    return await _admin_badge_payload(request, context, db)


@router.delete("/api/admin/badges/{assignment_id}")
async def revoke_admin_badge_assignment(
    assignment_id: UUID,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    assignment = await db.scalar(
        select(BadgeAssignment)
        .where(
            BadgeAssignment.guild_id == context.session.guild_id,
            BadgeAssignment.id == assignment_id,
        )
        .with_for_update()
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="Badge assignment not found.")
    details = {
        "badge_type": assignment.badge_type,
        "target_type": assignment.target_type,
        "target_id": str(assignment.target_id),
    }
    await db.delete(assignment)
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="badge_revoked",
            target_type=assignment.target_type,
            target_id=str(assignment.target_id),
            details=details,
        )
    )
    await db.commit()
    return await _admin_badge_payload(request, context, db)


class BankSystemSettingsRequest(BaseModel):
    bank_enabled: bool
    maintenance_enabled: bool
    allow_creation: bool
    allow_transfers: bool
    allow_invitations: bool
    maintenance_message: str = Field(default=DEFAULT_BANK_MAINTENANCE_MESSAGE, max_length=500)


@router.get("/api/admin/bank/settings")
async def get_admin_bank_settings(
    context: MemberContext = Depends(require_admin),
) -> dict[str, Any]:
    return await get_bank_system_controls(context.session.guild_id)


@router.put("/api/admin/bank/settings")
async def update_admin_bank_settings(
    payload: BankSystemSettingsRequest,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    guild_id = context.session.guild_id
    settings = await db.scalar(
        select(BankSystemSettings)
        .where(BankSystemSettings.guild_id == guild_id)
        .with_for_update()
    )
    if settings is None:
        settings = BankSystemSettings(guild_id=guild_id)
        db.add(settings)

    settings.bank_enabled = payload.bank_enabled
    settings.maintenance_enabled = payload.maintenance_enabled
    settings.allow_creation = payload.allow_creation
    settings.allow_transfers = payload.allow_transfers
    settings.allow_invitations = payload.allow_invitations
    settings.maintenance_message = (
        payload.maintenance_message.strip() or DEFAULT_BANK_MAINTENANCE_MESSAGE
    )
    settings.updated_by = context.session.discord_user_id
    db.add(
        AdminAuditLog(
            guild_id=guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="bank_settings_updated",
            target_type="bank_system",
            target_id=str(guild_id),
            details={
                "bank_enabled": settings.bank_enabled,
                "maintenance_enabled": settings.maintenance_enabled,
                "allow_creation": settings.allow_creation,
                "allow_transfers": settings.allow_transfers,
                "allow_invitations": settings.allow_invitations,
            },
        )
    )
    await db.commit()
    return await get_bank_system_controls(guild_id)


def _command_access_role_options(
    guild_id: int,
    roles: list[dict[str, Any]],
    granted_role_ids: set[int],
) -> list[dict[str, Any]]:
    return [
        {
            "id": str(role["id"]),
            "name": role.get("name", "Unknown role"),
            "position": int(role.get("position", 0)),
            "assigned": int(role["id"]) in granted_role_ids,
        }
        for role in roles
        if int(role["id"]) != guild_id
    ]


def _find_command_access_role(
    roles: list[dict[str, Any]],
    guild_id: int,
    role_id: int,
) -> Optional[dict[str, Any]]:
    if role_id == guild_id:
        return None
    return next(
        (role for role in roles if int(role.get("id", 0)) == role_id),
        None,
    )


@router.get("/api/admin/balance-command-roles")
async def list_balance_command_roles(
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    roles = await _discord_request(
        request,
        f"/guilds/{context.session.guild_id}/roles",
    )
    grants = await db.scalars(
        select(BalanceCommandRoleGrant.discord_role_id).where(
            BalanceCommandRoleGrant.guild_id == context.session.guild_id,
            BalanceCommandRoleGrant.is_active.is_(True),
        )
    )
    granted_role_ids = set(grants.all())
    return {
        "manager_id": str(BALANCE_COMMAND_MANAGER_DISCORD_ID),
        "roles": _command_access_role_options(
            context.session.guild_id,
            roles,
            granted_role_ids,
        ),
    }


class BalanceCommandRoleRequest(BaseModel):
    role_id: int = Field(gt=0)


@router.get("/api/admin/economy-test-access")
async def get_economy_test_access(
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    guild_id = context.session.guild_id
    roles = await _discord_request(request, f"/guilds/{guild_id}/roles")
    settings = await db.get(EconomyTestAccessSettings, guild_id)
    grants = await db.scalars(
        select(EconomyTestRoleGrant.discord_role_id).where(
            EconomyTestRoleGrant.guild_id == guild_id,
            EconomyTestRoleGrant.is_active.is_(True),
        )
    )
    granted_role_ids = set(grants.all())
    return {
        "enabled": settings.enabled if settings is not None else True,
        "roles": _command_access_role_options(guild_id, roles, granted_role_ids),
    }


class EconomyTestAccessRequest(BaseModel):
    enabled: bool


class EconomyLoggingRequest(BaseModel):
    channel_id: Optional[int] = Field(default=None, gt=0)
    delivery_method: Literal["bot", "webhook"] = "bot"


class ChallengeChannelRequest(BaseModel):
    channel_id: Optional[int] = Field(default=None, gt=0)


class EconomyTestRoleRequest(BaseModel):
    role_id: int = Field(gt=0)


def _economy_log_channel_options(channels: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {"id": str(channel["id"]), "name": str(channel.get("name", "unnamed channel"))}
        for channel in channels
        if channel.get("type") in {0, 5}
    ]


async def _ensure_economy_log_webhook(
    request: Request,
    guild_id: int,
    channel_id: int,
) -> int:
    bot_id_value = _environment("DISCORD_CLIENT_ID")
    try:
        bot_id = int(bot_id_value)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The Discord bot application ID is not configured.",
        )

    bot_token = _environment("DISCORD_TOKEN")
    if not bot_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Discord bot logging is not configured.",
        )
    client: aiohttp.ClientSession = request.app.state.http_session
    try:
        async with client.get(
            f"{DISCORD_API}/channels/{channel_id}/webhooks",
            headers={"Authorization": f"Bot {bot_token}"},
        ) as response:
            if response.status == 403:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="The bot needs Manage Webhooks permission in the selected channel.",
                )
            if response.status >= 400:
                logger.warning(
                    "Could not list economy log webhooks (HTTP %s) for guild %s",
                    response.status,
                    guild_id,
                )
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Discord could not read webhooks in the selected channel.",
                )
            webhooks = await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        logger.exception("Could not list economy log webhooks for guild %s", guild_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Discord is temporarily unavailable while configuring the logging webhook.",
        ) from error

    for webhook in webhooks:
        if (
            webhook.get("name") == "Fihcoin Economy Logs"
            and str(webhook.get("user", {}).get("id", "")) == str(bot_id)
        ):
            return int(webhook["id"])

    try:
        async with client.post(
            f"{DISCORD_API}/channels/{channel_id}/webhooks",
            headers={"Authorization": f"Bot {bot_token}"},
            json={"name": "Fihcoin Economy Logs"},
        ) as response:
            if response.status == 403:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="The bot needs Manage Webhooks permission in the selected channel.",
                )
            if response.status >= 400:
                logger.warning(
                    "Could not create economy log webhook (HTTP %s) for guild %s",
                    response.status,
                    guild_id,
                )
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Discord could not create the economy logging webhook.",
                )
            created = await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        logger.exception("Could not create economy log webhook for guild %s", guild_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Discord is temporarily unavailable while creating the logging webhook.",
        ) from error
    return int(created["id"])


@router.get("/api/admin/economy-logging")
async def get_economy_logging_settings(
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    guild_id = context.session.guild_id
    channels = _economy_log_channel_options(
        await _discord_request(request, f"/guilds/{guild_id}/channels")
    )
    config = await db.scalar(
        select(LogChannelConfig).where(
            LogChannelConfig.guild_id == guild_id,
            LogChannelConfig.event_type == "economy",
        )
    )
    return {
        "channel_id": str(config.channel_id) if config and config.channel_id else None,
        "delivery_method": config.delivery_method if config else "bot",
        "channels": channels,
    }


@router.put("/api/admin/economy-logging")
async def set_economy_logging_settings(
    payload: EconomyLoggingRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    guild_id = context.session.guild_id

    channel_options = _economy_log_channel_options(
        await _discord_request(request, f"/guilds/{guild_id}/channels")
    )
    valid_channel_ids = {int(channel["id"]) for channel in channel_options}
    if payload.channel_id is not None and payload.channel_id not in valid_channel_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose a text or announcement channel in this server.",
        )

    webhook_id = None
    if payload.channel_id is not None and payload.delivery_method == "webhook":
        webhook_id = await _ensure_economy_log_webhook(
            request,
            guild_id,
            payload.channel_id,
        )

    config = await db.scalar(
        select(LogChannelConfig)
        .where(
            LogChannelConfig.guild_id == guild_id,
            LogChannelConfig.event_type == "economy",
        )
        .with_for_update()
    )
    was_enabled = bool(config and config.enabled and config.channel_id is not None)
    is_enabled = payload.channel_id is not None
    if not is_enabled or (is_enabled and not was_enabled):
        for log_model in (EconomyTransaction, BankTransaction, AdminAuditLog):
            await db.execute(
                update(log_model)
                .where(
                    log_model.guild_id == guild_id,
                    log_model.logged_at.is_(None),
                )
                .values(logged_at=func.now())
            )

    if config is None:
        config = LogChannelConfig(
            guild_id=guild_id,
            event_type="economy",
        )
        db.add(config)
    config.channel_id = payload.channel_id
    config.enabled = is_enabled
    config.delivery_method = payload.delivery_method
    config.webhook_id = webhook_id
    config.updated_by = context.session.discord_user_id
    db.add(
        AdminAuditLog(
            guild_id=guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="economy_logging_updated",
            target_type="discord_channel",
            target_id=str(payload.channel_id) if payload.channel_id else None,
            details={
                "enabled": is_enabled,
                "delivery_method": payload.delivery_method,
            },
        )
    )
    await db.commit()
    return {
        "channel_id": str(payload.channel_id) if payload.channel_id else None,
        "delivery_method": payload.delivery_method,
        "enabled": is_enabled,
    }


@router.get("/api/admin/challenges/settings")
async def get_challenge_settings(
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    guild_id = context.session.guild_id
    channels = _economy_log_channel_options(
        await _discord_request(request, f"/guilds/{guild_id}/channels")
    )
    config = await db.get(ChallengeChannelConfig, guild_id)
    return {
        "channel_id": str(config.channel_id) if config and config.channel_id else None,
        "channels": channels,
    }


@router.put("/api/admin/challenges/settings")
async def set_challenge_settings(
    payload: ChallengeChannelRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    guild_id = context.session.guild_id
    channels = _economy_log_channel_options(
        await _discord_request(request, f"/guilds/{guild_id}/channels")
    )
    valid_channel_ids = {int(channel["id"]) for channel in channels}
    if payload.channel_id is not None and payload.channel_id not in valid_channel_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose a text or announcement channel in this server.",
        )

    config = await db.scalar(
        select(ChallengeChannelConfig)
        .where(ChallengeChannelConfig.guild_id == guild_id)
        .with_for_update()
    )
    if config is None:
        config = ChallengeChannelConfig(guild_id=guild_id)
        db.add(config)
    config.channel_id = payload.channel_id
    config.updated_by = context.session.discord_user_id
    db.add(
        AdminAuditLog(
            guild_id=guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="challenge_channel_updated",
            target_type="discord_channel",
            target_id=str(payload.channel_id) if payload.channel_id else None,
            details={"enabled": payload.channel_id is not None},
        )
    )
    await db.commit()
    return {"channel_id": str(payload.channel_id) if payload.channel_id else None}


def _challenge_payload(challenge: Any) -> dict[str, Any]:
    return {
        "id": str(challenge.id),
        "title": challenge.title,
        "location": challenge.location,
        "description": challenge.description,
        "banner_url": (
            f"/api/challenges/{challenge.id}/banner"
            if challenge.banner_content_type
            else None
        ),
        "created_by": str(challenge.created_by),
        "created_at": challenge.created_at.isoformat() if challenge.created_at else None,
        "discord_channel_id": (
            str(challenge.discord_channel_id) if challenge.discord_channel_id else None
        ),
        "discord_message_id": (
            str(challenge.discord_message_id) if challenge.discord_message_id else None
        ),
        "published_at": challenge.published_at.isoformat() if challenge.published_at else None,
        "completed_at": challenge.completed_at.isoformat() if challenge.completed_at else None,
        "publish_error": challenge.last_publish_error,
    }


@router.get("/api/admin/challenges")
async def get_challenges(
    context: MemberContext = Depends(get_member_context),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    challenges = await list_recent_challenges(context.session.guild_id)
    return {"items": [_challenge_payload(challenge) for challenge in challenges]}


@router.post("/api/admin/challenges")
async def create_dashboard_challenge(
    request: Request,
    title: str = Form(min_length=1, max_length=100),
    location: str = Form(min_length=1, max_length=150),
    description: str = Form(default="", max_length=1000),
    banner: Optional[UploadFile] = File(default=None),
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    title = " ".join(title.split())
    location = " ".join(location.split())
    if not title or not location:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Challenge title and in-game location are required.",
        )
    if await get_challenge_channel_id(context.session.guild_id) is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Configure a challenge channel in Access control before creating a challenge.",
        )
    banner_image = await _read_challenge_banner(banner)
    banner_data, banner_content_type = banner_image if banner_image else (None, None)
    description = description.strip() or None

    challenge = new_challenge(
        guild_id=context.session.guild_id,
        created_by=context.session.discord_user_id,
        title=title,
        location=location,
        description=description,
        banner_data=banner_data,
        banner_content_type=banner_content_type,
    )
    db.add(challenge)
    await db.flush()
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="challenge_created",
            target_type="challenge",
            target_id=str(challenge.id),
            details={"title": title, "location": location},
        )
    )
    await db.commit()
    return _challenge_payload(challenge)


@router.get("/api/challenges/{challenge_id}/banner")
async def challenge_banner(challenge_id: UUID) -> Response:
    data, content_type = await get_challenge_banner(challenge_id)
    if data is None or content_type not in BANK_IMAGE_TYPES:
        raise HTTPException(status_code=404, detail="Challenge banner not found.")
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=3600"},
    )


class ShopItemRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    emoji: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=500)
    price: Decimal = Field(gt=0, max_digits=20, decimal_places=2)
    stock: Optional[int] = Field(default=None, ge=0, le=2_147_483_647)
    role_id: Optional[int] = Field(default=None, gt=0)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("This field cannot be blank.")
        return value

    @field_validator("emoji")
    @classmethod
    def validate_emoji(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        if "\n" in value or "\r" in value:
            raise ValueError("Emoji must be a single line.")
        return value

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str) -> str:
        return value.strip()


class ShopItemStatusRequest(BaseModel):
    is_active: bool


def _shop_item_payload(item: ShopItem, role_names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "name": item.name,
        "emoji": item.emoji,
        "description": item.description,
        "price": str(item.price),
        "stock": item.stock,
        "role_id": str(item.discord_role_id) if item.discord_role_id else None,
        "role_name": role_names.get(item.discord_role_id) if item.discord_role_id else None,
        "image_url": (
            f"/api/shop/items/{item.id}/image"
            if item.image_content_type is not None
            else None
        ),
        "is_active": item.is_active,
    }


@router.get("/api/admin/shop")
async def list_shop_management_data(
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _require_shop_access(context)
    assignable_roles, role_names = await _shop_role_options(
        request,
        context.session.guild_id,
    )
    items = await db.scalars(
        select(ShopItem)
        .options(
            load_only(
                ShopItem.id,
                ShopItem.guild_id,
                ShopItem.name,
                ShopItem.emoji,
                ShopItem.description,
                ShopItem.price,
                ShopItem.stock,
                ShopItem.discord_role_id,
                ShopItem.image_content_type,
                ShopItem.is_active,
            )
        )
        .where(ShopItem.guild_id == context.session.guild_id)
        .order_by(ShopItem.is_active.desc(), ShopItem.name, ShopItem.id)
    )
    return {
        "items": [_shop_item_payload(item, role_names) for item in items.all()],
        "roles": assignable_roles,
    }


@router.get("/api/shop/items/{item_id}/image")
async def shop_item_image(item_id: UUID) -> Response:
    async with session_scope() as db:
        image = await db.execute(
            select(ShopItem.image_data, ShopItem.image_content_type).where(
                ShopItem.id == item_id
            )
        )
        row = image.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Shop item image not found.")
    data, content_type = row
    if data is None or content_type not in BANK_IMAGE_TYPES:
        raise HTTPException(status_code=404, detail="Shop item image not found.")
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=60",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/api/admin/shop/items")
async def create_shop_item(
    payload: ShopItemRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, str]:
    await _require_shop_access(context)
    _require_csrf(request, csrf_token)
    assignable_roles, _ = await _shop_role_options(
        request,
        context.session.guild_id,
    )
    _validate_shop_role(payload.role_id, assignable_roles)

    item = ShopItem(
        guild_id=context.session.guild_id,
        name=payload.name,
        emoji=payload.emoji,
        description=payload.description,
        price=payload.price,
        stock=payload.stock,
        discord_role_id=payload.role_id,
        created_by=context.session.discord_user_id,
        updated_by=context.session.discord_user_id,
    )
    db.add(item)
    await db.flush()
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="shop_item_created",
            target_type="shop_item",
            target_id=str(item.id),
            details={
                "name": payload.name,
                "price": str(payload.price),
                "stock": payload.stock,
                "discord_role_id": payload.role_id,
            },
        )
    )
    await db.commit()
    return {"id": str(item.id)}


@router.post("/api/admin/shop/items/{item_id}/image")
async def upload_shop_item_image(
    item_id: UUID,
    request: Request,
    image: UploadFile = File(...),
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, str]:
    await _require_shop_access(context)
    _require_csrf(request, csrf_token)
    data, content_type = await _read_shop_image(image)
    item = await db.scalar(
        select(ShopItem)
        .where(
            ShopItem.guild_id == context.session.guild_id,
            ShopItem.id == item_id,
        )
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Shop item not found.")
    item.image_data = data
    item.image_content_type = content_type
    item.updated_by = context.session.discord_user_id
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="shop_item_image_updated",
            target_type="shop_item",
            target_id=str(item.id),
        )
    )
    await db.commit()
    return {"image_url": f"/api/shop/items/{item.id}/image"}


@router.delete("/api/admin/shop/items/{item_id}/image")
async def delete_shop_item_image(
    item_id: UUID,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, bool]:
    await _require_shop_access(context)
    _require_csrf(request, csrf_token)
    item = await db.scalar(
        select(ShopItem)
        .where(
            ShopItem.guild_id == context.session.guild_id,
            ShopItem.id == item_id,
        )
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Shop item not found.")
    changed = item.image_data is not None
    item.image_data = None
    item.image_content_type = None
    item.updated_by = context.session.discord_user_id
    if changed:
        db.add(
            AdminAuditLog(
                guild_id=context.session.guild_id,
                actor_discord_id=context.session.discord_user_id,
                action="shop_item_image_removed",
                target_type="shop_item",
                target_id=str(item.id),
            )
        )
    await db.commit()
    return {"removed": changed}


@router.put("/api/admin/shop/items/{item_id}")
async def update_shop_item(
    item_id: UUID,
    payload: ShopItemRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, str]:
    await _require_shop_access(context)
    _require_csrf(request, csrf_token)
    assignable_roles, _ = await _shop_role_options(
        request,
        context.session.guild_id,
    )
    _validate_shop_role(payload.role_id, assignable_roles)

    item = await db.scalar(
        select(ShopItem)
        .where(
            ShopItem.guild_id == context.session.guild_id,
            ShopItem.id == item_id,
        )
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Shop item not found.")
    previous_name = item.name
    item.name = payload.name
    item.emoji = payload.emoji
    item.description = payload.description
    item.price = payload.price
    item.stock = payload.stock
    item.discord_role_id = payload.role_id
    item.updated_by = context.session.discord_user_id
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="shop_item_updated",
            target_type="shop_item",
            target_id=str(item.id),
            details={
                "previous_name": previous_name,
                "name": payload.name,
                "price": str(payload.price),
                "stock": payload.stock,
                "discord_role_id": payload.role_id,
            },
        )
    )
    await db.commit()
    return {"id": str(item.id)}


@router.patch("/api/admin/shop/items/{item_id}/status")
async def set_shop_item_status(
    item_id: UUID,
    payload: ShopItemStatusRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    await _require_shop_access(context)
    _require_csrf(request, csrf_token)
    item = await db.scalar(
        select(ShopItem)
        .where(
            ShopItem.guild_id == context.session.guild_id,
            ShopItem.id == item_id,
        )
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Shop item not found.")
    if item.is_active != payload.is_active:
        item.is_active = payload.is_active
        item.updated_by = context.session.discord_user_id
        db.add(
            AdminAuditLog(
                guild_id=context.session.guild_id,
                actor_discord_id=context.session.discord_user_id,
                action="shop_item_activated" if payload.is_active else "shop_item_deactivated",
                target_type="shop_item",
                target_id=str(item.id),
                details={"name": item.name},
            )
        )
        await db.commit()
    return {"id": str(item.id), "is_active": item.is_active}


@router.post("/api/admin/balance-command-roles")
async def grant_balance_command_role(
    payload: BalanceCommandRoleRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    roles = await _discord_request(
        request,
        f"/guilds/{context.session.guild_id}/roles",
    )
    role = _find_command_access_role(
        roles,
        context.session.guild_id,
        payload.role_id,
    )
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That assignable role does not exist in this server.",
        )

    await db.execute(
        pg_insert(BalanceCommandRoleGrant)
        .values(
            guild_id=context.session.guild_id,
            discord_role_id=payload.role_id,
            granted_by=context.session.discord_user_id,
            is_active=True,
        )
        .on_conflict_do_update(
            constraint="uq_balance_command_role_grant",
            set_={
                "granted_by": context.session.discord_user_id,
                "is_active": True,
            },
        )
    )
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="balance_command_role_granted",
            target_type="discord_role",
            target_id=str(payload.role_id),
            details={"role_name": role.get("name", "")},
        )
    )
    await db.commit()
    return {"role_id": str(payload.role_id), "role_name": role.get("name", "")}


@router.delete("/api/admin/balance-command-roles/{role_id}")
async def revoke_balance_command_role(
    role_id: int,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    grant = await db.scalar(
        select(BalanceCommandRoleGrant)
        .where(
            BalanceCommandRoleGrant.guild_id == context.session.guild_id,
            BalanceCommandRoleGrant.discord_role_id == role_id,
            BalanceCommandRoleGrant.is_active.is_(True),
        )
        .with_for_update()
    )
    if grant is None:
        raise HTTPException(status_code=404, detail="That role is not currently assigned.")
    grant.is_active = False
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="balance_command_role_revoked",
            target_type="discord_role",
            target_id=str(role_id),
        )
    )
    await db.commit()
    return {"role_id": str(role_id), "revoked": True}


@router.put("/api/admin/economy-test-access")
async def set_economy_test_access(
    payload: EconomyTestAccessRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, bool]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    await db.execute(
        pg_insert(EconomyTestAccessSettings)
        .values(
            guild_id=context.session.guild_id,
            enabled=payload.enabled,
            updated_by=context.session.discord_user_id,
        )
        .on_conflict_do_update(
            index_elements=[EconomyTestAccessSettings.guild_id],
            set_={
                "enabled": payload.enabled,
                "updated_by": context.session.discord_user_id,
                "updated_at": func.now(),
            },
        )
    )
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="economy_test_access_enabled" if payload.enabled else "economy_test_access_disabled",
            target_type="guild",
            target_id=str(context.session.guild_id),
        )
    )
    await db.commit()
    return {"enabled": payload.enabled}


@router.post("/api/admin/economy-test-access/roles")
async def grant_economy_test_role(
    payload: EconomyTestRoleRequest,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, str]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    roles = await _discord_request(
        request,
        f"/guilds/{context.session.guild_id}/roles",
    )
    role = _find_command_access_role(
        roles,
        context.session.guild_id,
        payload.role_id,
    )
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That assignable role does not exist in this server.",
        )

    await db.execute(
        pg_insert(EconomyTestRoleGrant)
        .values(
            guild_id=context.session.guild_id,
            discord_role_id=payload.role_id,
            granted_by=context.session.discord_user_id,
            is_active=True,
        )
        .on_conflict_do_update(
            constraint="uq_economy_test_role_grant",
            set_={
                "granted_by": context.session.discord_user_id,
                "is_active": True,
            },
        )
    )
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="economy_test_role_granted",
            target_type="discord_role",
            target_id=str(payload.role_id),
            details={"role_name": role.get("name", "")},
        )
    )
    await db.commit()
    return {"role_id": str(payload.role_id), "role_name": role.get("name", "")}


@router.delete("/api/admin/economy-test-access/roles/{role_id}")
async def revoke_economy_test_role(
    role_id: int,
    request: Request,
    context: MemberContext = Depends(get_member_context),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_balance_access_manager(context)
    _require_csrf(request, csrf_token)
    grant = await db.scalar(
        select(EconomyTestRoleGrant)
        .where(
            EconomyTestRoleGrant.guild_id == context.session.guild_id,
            EconomyTestRoleGrant.discord_role_id == role_id,
            EconomyTestRoleGrant.is_active.is_(True),
        )
        .with_for_update()
    )
    if grant is None:
        raise HTTPException(status_code=404, detail="That tester role is not currently assigned.")
    grant.is_active = False
    db.add(
        AdminAuditLog(
            guild_id=context.session.guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="economy_test_role_revoked",
            target_type="discord_role",
            target_id=str(role_id),
        )
    )
    await db.commit()
    return {"role_id": str(role_id), "revoked": True}


@router.get("/api/admin/members")
async def search_guild_members(
    request: Request,
    context: MemberContext = Depends(require_admin),
    query: str = Query(min_length=2, max_length=64),
) -> dict[str, Any]:
    normalized_query = query.strip()
    if not normalized_query:
        return {"items": []}

    if normalized_query.isdecimal() and len(normalized_query) <= 20:
        member = await _discord_request(
            request,
            f"/guilds/{context.session.guild_id}/members/{normalized_query}",
            not_found_ok=True,
        )
        members = [member] if member else []
    else:
        members = await _discord_request(
            request,
            f"/guilds/{context.session.guild_id}/members/search",
            params={"query": normalized_query, "limit": "25"},
        )

    user_ids: list[int] = []
    for member in members:
        try:
            user_ids.append(int(member["user"]["id"]))
        except (KeyError, TypeError, ValueError):
            continue
    if not user_ids:
        return {"items": []}

    async with session_scope() as db:
        players = await db.scalars(
            select(Player).where(
                Player.guild_id == context.session.guild_id,
                Player.discord_user_id.in_(user_ids),
            )
        )
        player_by_user = {player.discord_user_id: player for player in players}
        account_rows = await db.execute(
            select(Player.discord_user_id, Account.account_type, Account.balance)
            .join(Account, Account.player_id == Player.id)
            .where(
                Player.guild_id == context.session.guild_id,
                Player.discord_user_id.in_(user_ids),
            )
        )
        balances: dict[int, dict[str, Decimal]] = {}
        for discord_user_id, account_type, balance in account_rows.all():
            balances.setdefault(discord_user_id, {})[account_type] = balance
        memberships = await db.execute(
            select(BankMembership.discord_user_id, Bank.id, Bank.name)
            .join(Bank, Bank.id == BankMembership.bank_id)
            .where(
                BankMembership.guild_id == context.session.guild_id,
                BankMembership.discord_user_id.in_(user_ids),
            )
        )
        member_banks = {
            discord_user_id: {"id": str(bank_id), "name": bank_name}
            for discord_user_id, bank_id, bank_name in memberships.all()
        }

    items = []
    for member in members:
        user = member.get("user", {})
        try:
            discord_user_id = int(user["id"])
        except (KeyError, TypeError, ValueError):
            continue
        account_balances = balances.get(discord_user_id, {})
        wallet = account_balances.get("wallet", Decimal("0.00"))
        items.append(
            {
                "id": str(discord_user_id),
                "name": _member_name(member),
                "username": user.get("username", ""),
                "avatar_url": _avatar_url(user),
                "wallet": str(wallet),
                "has_profile": discord_user_id in player_by_user,
                "bank_id": member_banks.get(discord_user_id, {}).get("id"),
                "bank_name": member_banks.get(discord_user_id, {}).get("name"),
            }
        )
    return {"items": items}


def _shop_inventory_item_payload(item: ShopInventoryItem) -> dict[str, Any]:
    return {
        "receipt_id": str(item.id),
        "item_name": item.item_name,
        "item_emoji": item.item_emoji,
        "price_paid": str(item.price_paid),
        "discord_role_id": str(item.discord_role_id) if item.discord_role_id else None,
        "role_fulfillment_status": item.role_fulfillment_status,
        "role_revocation_status": item.role_revocation_status,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "is_removed": item.is_removed,
        "removed_at": item.removed_at.isoformat() if item.removed_at else None,
        "removed_by": str(item.removed_by) if item.removed_by else None,
        "removal_refunded": item.removal_refunded,
        "removal_reason": item.removal_reason,
    }


@router.get("/api/admin/members/{discord_user_id}/shop-inventory")
async def list_member_shop_inventory(
    request: Request,
    discord_user_id: int,
    context: MemberContext = Depends(require_admin),
) -> dict[str, Any]:
    target_member = await _current_member(
        request,
        context.session.guild_id,
        discord_user_id,
    )
    if target_member is None:
        raise HTTPException(status_code=404, detail="The selected user is not a member of this Discord server.")
    items = await get_shop_inventory(
        context.session.guild_id,
        discord_user_id,
        limit=100,
    )
    return {"items": [_shop_inventory_item_payload(item) for item in items]}


class ShopInventoryRemovalRequest(BaseModel):
    refund: bool
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A reason is required.")
        return value


async def _remove_shop_reward_role(
    request: Request,
    guild_id: int,
    discord_user_id: int,
    role_id: int,
) -> str:
    bot_token = _environment("DISCORD_TOKEN")
    if not bot_token:
        logger.error("DISCORD_TOKEN is not configured; cannot revoke a shop reward role.")
        return "failed"
    client: aiohttp.ClientSession = request.app.state.http_session
    try:
        async with client.delete(
            f"{DISCORD_API}/guilds/{guild_id}/members/{discord_user_id}/roles/{role_id}",
            headers={"Authorization": f"Bot {bot_token}"},
        ) as response:
            if response.status == 404:
                return "not_present"
            if response.status >= 400:
                logger.warning(
                    "Discord role revocation failed with HTTP %s for user %s role %s",
                    response.status,
                    discord_user_id,
                    role_id,
                )
                return "failed"
            return "revoked"
    except (aiohttp.ClientError, asyncio.TimeoutError):
        logger.exception(
            "Could not reach Discord to revoke shop role %s from user %s",
            role_id,
            discord_user_id,
        )
        return "failed"


@router.post("/api/admin/members/{discord_user_id}/shop-inventory/{inventory_item_id}/remove")
async def remove_member_shop_inventory_item(
    discord_user_id: int,
    inventory_item_id: UUID,
    payload: ShopInventoryRemovalRequest,
    request: Request,
    context: MemberContext = Depends(require_admin),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    target_member = await _current_member(
        request,
        context.session.guild_id,
        discord_user_id,
    )
    if target_member is None:
        raise HTTPException(status_code=404, detail="The selected user is not a member of this Discord server.")
    try:
        result = await remove_shop_inventory_purchase(
            context.session.guild_id,
            discord_user_id,
            inventory_item_id,
            admin_discord_id=context.session.discord_user_id,
            refund=payload.refund,
            reason=payload.reason,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except Exception as error:
        logger.exception(
            "Could not remove shop purchase %s for member %s",
            inventory_item_id,
            discord_user_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Could not remove this shop purchase.",
        ) from error

    role_status = result.role_revocation_status
    if result.discord_role_id is not None:
        member_role_ids = {
            int(role_id) for role_id in target_member.get("roles", [])
        }
        role_status = (
            await _remove_shop_reward_role(
                request,
                context.session.guild_id,
                discord_user_id,
                result.discord_role_id,
            )
            if result.discord_role_id in member_role_ids
            else "not_present"
        )
        await set_shop_role_revocation_status(
            context.session.guild_id,
            inventory_item_id,
            role_status,
        )

    return {
        "receipt_id": str(result.inventory_item_id),
        "item_name": result.item_name,
        "refunded": payload.refund,
        "refund_amount": str(result.price_paid) if payload.refund else "0.00",
        "wallet_balance": str(result.wallet_balance) if result.wallet_balance is not None else None,
        "role_revocation_status": role_status,
    }


@router.post("/api/admin/members/{discord_user_id}/shop-inventory/{inventory_item_id}/retry-role-revocation")
async def retry_member_shop_role_revocation(
    discord_user_id: int,
    inventory_item_id: UUID,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, str]:
    _require_csrf(request, csrf_token)
    target_member = await _current_member(
        request,
        context.session.guild_id,
        discord_user_id,
    )
    if target_member is None:
        raise HTTPException(status_code=404, detail="The selected user is not a member of this Discord server.")
    purchase = await db.scalar(
        select(ShopInventoryItem).where(
            ShopInventoryItem.guild_id == context.session.guild_id,
            ShopInventoryItem.owner_discord_id == discord_user_id,
            ShopInventoryItem.id == inventory_item_id,
            ShopInventoryItem.is_removed.is_(True),
            ShopInventoryItem.discord_role_id.is_not(None),
            ShopInventoryItem.role_revocation_status.in_(("failed", "pending")),
        )
    )
    if purchase is None:
        raise HTTPException(status_code=404, detail="No pending role revocation exists for that receipt.")
    role_id = int(purchase.discord_role_id)
    member_role_ids = {int(role_id) for role_id in target_member.get("roles", [])}
    role_status = (
        await _remove_shop_reward_role(
            request,
            context.session.guild_id,
            discord_user_id,
            role_id,
        )
        if role_id in member_role_ids
        else "not_present"
    )
    await set_shop_role_revocation_status(
        context.session.guild_id,
        inventory_item_id,
        role_status,
    )
    return {"role_revocation_status": role_status}


class BalanceSetRequest(BaseModel):
    account_type: Literal["wallet"] = "wallet"
    balance: Decimal = Field(ge=0, max_digits=20, decimal_places=2)
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A reason is required.")
        return value

    @field_validator("balance")
    @classmethod
    def validate_balance_range(cls, value: Decimal) -> Decimal:
        if value > MAX_BALANCE:
            raise ValueError("Balance exceeds the supported account limit.")
        return value


@router.post("/api/admin/members/{discord_user_id}/balance")
async def set_member_balance(
    discord_user_id: int,
    payload: BalanceSetRequest,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    if discord_user_id <= 0:
        raise HTTPException(status_code=422, detail="Invalid Discord user ID.")

    guild_id = context.session.guild_id
    try:
        await ensure_bank_action_enabled(db, guild_id, "management")
    except BankError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    target_member = await _current_member(request, guild_id, discord_user_id)
    if target_member is None:
        raise HTTPException(status_code=404, detail="The selected user is not a member of this Discord server.")
    await db.execute(
        pg_insert(Player)
        .values(guild_id=guild_id, discord_user_id=discord_user_id)
        .on_conflict_do_nothing(constraint="uq_player_guild_user")
    )
    player = await db.scalar(
        select(Player).where(
            Player.guild_id == guild_id,
            Player.discord_user_id == discord_user_id,
        ).with_for_update()
    )
    if player is None:
        raise HTTPException(status_code=500, detail="Could not load the member's economy profile.")

    await db.execute(
        pg_insert(Account)
        .values(player_id=player.id, account_type=payload.account_type)
        .on_conflict_do_nothing(constraint="uq_account_player_type")
    )
    account = await db.scalar(
        select(Account).where(
            Account.player_id == player.id,
            Account.account_type == payload.account_type,
        ).with_for_update()
    )
    if account is None:
        raise HTTPException(status_code=500, detail="Could not load the selected account.")

    previous_balance = Decimal(account.balance)
    new_balance = payload.balance.quantize(Decimal("0.01"))
    change = new_balance - previous_balance
    transaction: Optional[EconomyTransaction] = None
    if change != 0:
        account.balance = new_balance
        transaction = await record_transaction(
            db,
            guild_id=guild_id,
            transaction_type="admin_balance_set",
            amount=abs(change),
            actor_discord_id=context.session.discord_user_id,
            sender_discord_id=discord_user_id if change < 0 else None,
            recipient_discord_id=discord_user_id if change > 0 else None,
            note=f"Set {payload.account_type} balance: {payload.reason}",
        )
        await db.flush()

    audit = AdminAuditLog(
        guild_id=guild_id,
        actor_discord_id=context.session.discord_user_id,
        action="balance_set",
        target_type="discord_user",
        target_id=str(discord_user_id),
        details={
            "account_type": payload.account_type,
            "previous_balance": str(previous_balance),
            "new_balance": str(new_balance),
            "reason": payload.reason,
            "changed": change != 0,
            "transaction_id": str(transaction.id) if transaction else None,
        },
    )
    db.add(audit)
    await db.commit()

    return {
        "member_id": str(discord_user_id),
        "account_type": payload.account_type,
        "previous_balance": str(previous_balance),
        "balance": str(new_balance),
        "changed": change != 0,
    }


class BankReassignmentRequest(BaseModel):
    bank_id: UUID


@router.post("/api/admin/members/{discord_user_id}/bank")
async def reassign_member_bank(
    discord_user_id: int,
    payload: BankReassignmentRequest,
    request: Request,
    context: MemberContext = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
    csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict[str, Any]:
    _require_csrf(request, csrf_token)
    if discord_user_id <= 0:
        raise HTTPException(status_code=422, detail="Invalid Discord user ID.")

    guild_id = context.session.guild_id
    target_member = await _current_member(request, guild_id, discord_user_id)
    if target_member is None:
        raise HTTPException(status_code=404, detail="The selected user is not a member of this Discord server.")

    target_bank = await db.scalar(
        select(Bank)
        .where(Bank.guild_id == guild_id, Bank.id == payload.bank_id)
        .with_for_update()
    )
    if target_bank is None:
        raise HTTPException(status_code=404, detail="The selected bank does not exist in this server.")
    if target_bank.admin_status == "suspended":
        raise HTTPException(status_code=409, detail="Members cannot be assigned to a suspended bank.")
    owned_bank = await db.scalar(
        select(Bank.id).where(
            Bank.guild_id == guild_id,
            Bank.owner_discord_id == discord_user_id,
        )
    )
    if owned_bank is not None:
        raise HTTPException(
            status_code=409,
            detail="Bank owners cannot be reassigned. Transfer ownership or disband their bank first.",
        )

    membership = await db.scalar(
        select(BankMembership)
        .where(
            BankMembership.guild_id == guild_id,
            BankMembership.discord_user_id == discord_user_id,
        )
        .with_for_update()
    )
    old_bank_name: Optional[str] = None
    old_bank_id: Optional[str] = None
    if membership is not None:
        old_bank = await db.scalar(select(Bank).where(Bank.id == membership.bank_id))
        old_bank_name = old_bank.name if old_bank else None
        old_bank_id = str(old_bank.id) if old_bank else None
        if membership.bank_id == target_bank.id:
            return {
                "member_id": str(discord_user_id),
                "bank_id": str(target_bank.id),
                "bank_name": target_bank.name,
                "changed": False,
                "notified": False,
            }
        membership.bank_id = target_bank.id
        membership.joined_at = datetime.now(timezone.utc)
    else:
        db.add(
            BankMembership(
                guild_id=guild_id,
                bank_id=target_bank.id,
                discord_user_id=discord_user_id,
            )
        )

    await db.execute(
        update(BankInvite)
        .where(
            BankInvite.guild_id == guild_id,
            BankInvite.invitee_discord_id == discord_user_id,
            BankInvite.status == "pending",
        )
        .values(status="cancelled")
    )
    db.add(
        AdminAuditLog(
            guild_id=guild_id,
            actor_discord_id=context.session.discord_user_id,
            action="bank_member_reassigned",
            target_type="discord_user",
            target_id=str(discord_user_id),
            details={
                "previous_bank_id": old_bank_id,
                "previous_bank": old_bank_name,
                "new_bank": target_bank.name,
                "new_bank_id": str(target_bank.id),
            },
        )
    )
    await db.commit()
    notified = await _notify_bank_reassignment(
        request,
        discord_user_id,
        old_bank_name,
        target_bank.name,
    )
    return {
        "member_id": str(discord_user_id),
        "bank_id": str(target_bank.id),
        "bank_name": target_bank.name,
        "changed": True,
        "notified": notified,
    }
