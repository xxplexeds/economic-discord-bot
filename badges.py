from __future__ import annotations

from typing import Any
import logging

from sqlalchemy import and_, or_, select

from database import session_scope
from models import BadgeAsset, BadgeAssignment, MemberBadgePreference


logger = logging.getLogger(__name__)


BADGE_TYPES: dict[str, dict[str, str]] = {
    "administrator": {"label": "Administrator", "emoji": "<:administrator:1579321613323862036>"},
    "moderator": {"label": "Moderator", "emoji": "<:moderator:1579321614871306390>"},
    "tester": {"label": "Tester", "emoji": "<:tester:1579321616003764274>"},
    "verified": {"label": "Verified", "emoji": "<:verified:1579321617274900640>"},
    "verified-plus": {"label": "Verified Plus", "emoji": "<:verifiedplus:1579321618457567344>"},
    "bank-verified": {"label": "Bank Verified", "emoji": "<:verified:1579321617274900640>"},
    "bank-verified-plus": {"label": "Bank Verified+", "emoji": "<:verifiedplus:1579321618457567344>"},
}


BADGE_ASSET_FILES: dict[str, str] = {
    "administrator": "administrator.png",
    "moderator": "moderator.png",
    "tester": "tester.png",
    "verified": "verified.png",
    "verified-plus": "verifiedplus.png",
    "bank-verified": "verified.png",
    "bank-verified-plus": "verifiedplus.png",
}


async def get_badge_assets(guild_id: int) -> dict[str, bytes]:
    async with session_scope() as session:
        rows = await session.scalars(
            select(BadgeAsset).where(BadgeAsset.guild_id == guild_id)
        )
        return {row.badge_type: row.image_data for row in rows}


async def sync_badge_emojis(guild: Any) -> dict[str, Any]:
    """Create missing server emojis for uploaded badge art, returning what is available."""
    assets = await get_badge_assets(guild.id)
    available: dict[str, Any] = {}
    for badge_type, image_data in assets.items():
        if badge_type not in BADGE_TYPES or not image_data:
            continue
        emoji_source = {
            "bank-verified": "verified",
            "bank-verified-plus": "verified-plus",
        }.get(badge_type, badge_type)
        emoji_name = f"fih_badge_{emoji_source.replace('-', '_')}"
        emoji = next((item for item in guild.emojis if item.name == emoji_name), None)
        if emoji is None:
            try:
                emoji = await guild.create_custom_emoji(
                    name=emoji_name,
                    image=image_data,
                    reason="Register Fihcoin profile badge artwork",
                )
            except Exception:
                logger.exception("Could not register badge emoji %s in guild %s", badge_type, guild.id)
                continue
        available[badge_type] = emoji
    return available


def build_badge_display_suffix(
    badges: list[dict[str, str]],
    emoji_map: dict[str, Any] | None = None,
) -> str:
    """Render each visible badge beside a name, with a readable fallback label."""
    available_emojis = emoji_map or {}
    rendered: list[str] = []
    for badge in badges:
        badge_type = badge.get("type", "")
        label = badge.get("label", "Badge")
        # Prefer the explicitly configured server emoji. Uploaded artwork
        # emojis are only a fallback for badge types without configured markup.
        emoji = badge.get("emoji") or available_emojis.get(badge_type) or "🏷️"
        rendered.append(f"{emoji} {label}")
    return f"  {' · '.join(rendered)}" if rendered else ""


def badge_definitions() -> list[dict[str, str]]:
    return [
        {"type": badge_type, **definition}
        for badge_type, definition in BADGE_TYPES.items()
    ]


def build_visible_badges(
    assigned_badge_types: list[str] | set[str],
    hidden_badge_types: list[str] | set[str] | None = None,
) -> list[dict[str, str]]:
    hidden = set(hidden_badge_types or [])
    assigned = set(assigned_badge_types)
    return [
        {"type": badge_type, **definition}
        for badge_type, definition in BADGE_TYPES.items()
        if badge_type in assigned and badge_type not in hidden
    ]


async def get_member_badge_state(
    guild_id: int,
    discord_user_id: int,
    role_ids: list[int] | set[int] | None = None,
) -> dict[str, Any]:
    safe_roles = sorted({int(role_id) for role_id in (role_ids or []) if int(role_id) > 0})
    target_conditions = [
        and_(
            BadgeAssignment.target_type == "user",
            BadgeAssignment.target_id == discord_user_id,
        )
    ]
    if safe_roles:
        target_conditions.append(
            and_(
                BadgeAssignment.target_type == "role",
                BadgeAssignment.target_id.in_(safe_roles),
            )
        )

    async with session_scope() as session:
        result = await session.scalars(
            select(BadgeAssignment.badge_type).where(
                BadgeAssignment.guild_id == guild_id,
                or_(*target_conditions),
            )
        )
        assigned = sorted(
            set(result.all()),
            key=lambda badge_type: list(BADGE_TYPES).index(badge_type)
            if badge_type in BADGE_TYPES
            else len(BADGE_TYPES),
        )
        preference = await session.scalar(
            select(MemberBadgePreference).where(
                MemberBadgePreference.guild_id == guild_id,
                MemberBadgePreference.discord_user_id == discord_user_id,
            )
        )
        hidden = sorted(
            set(preference.hidden_badge_types if preference else [])
            & set(assigned)
        )

    visible = build_visible_badges(assigned, hidden)
    return {
        "assigned_badges": build_visible_badges(assigned),
        "visible_badges": visible,
        "hidden_badge_types": hidden,
    }


async def get_visible_badges_for_member(
    guild_id: int,
    discord_user_id: int,
    role_ids: list[int] | set[int] | None = None,
) -> list[dict[str, str]]:
    state = await get_member_badge_state(guild_id, discord_user_id, role_ids)
    return state["visible_badges"]


async def set_member_hidden_badges(
    guild_id: int,
    discord_user_id: int,
    role_ids: list[int] | set[int] | None,
    hidden_badge_types: list[str],
) -> dict[str, Any]:
    unknown = sorted(set(hidden_badge_types) - set(BADGE_TYPES))
    if unknown:
        raise ValueError(f"Unknown badge type: {', '.join(unknown)}")

    state = await get_member_badge_state(guild_id, discord_user_id, role_ids)
    assigned = {badge["type"] for badge in state["assigned_badges"]}
    requested = sorted(set(hidden_badge_types) & assigned)
    async with session_scope() as session:
        preference = await session.scalar(
            select(MemberBadgePreference)
            .where(
                MemberBadgePreference.guild_id == guild_id,
                MemberBadgePreference.discord_user_id == discord_user_id,
            )
            .with_for_update()
        )
        if preference is None:
            preference = MemberBadgePreference(
                guild_id=guild_id,
                discord_user_id=discord_user_id,
                hidden_badge_types=requested,
            )
            session.add(preference)
        else:
            preference.hidden_badge_types = requested
        await session.commit()

    return await get_member_badge_state(guild_id, discord_user_id, role_ids)
