from __future__ import annotations

from typing import Optional
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import load_only

from database import session_scope
from models import AdminAuditLog, Challenge, ChallengeChannelConfig


def new_challenge(
    *,
    guild_id: int,
    created_by: int,
    title: str,
    location: str,
    description: Optional[str],
    banner_data: Optional[bytes],
    banner_content_type: Optional[str],
) -> Challenge:
    return Challenge(
        guild_id=guild_id,
        created_by=created_by,
        title=title,
        location=location,
        description=description,
        banner_data=banner_data,
        banner_content_type=banner_content_type,
    )


async def create_challenge(
    *,
    guild_id: int,
    created_by: int,
    title: str,
    location: str,
    description: Optional[str],
    banner_data: Optional[bytes],
    banner_content_type: Optional[str],
) -> Challenge:
    async with session_scope() as session:
        async with session.begin():
            challenge = new_challenge(
                guild_id=guild_id,
                created_by=created_by,
                title=title,
                location=location,
                description=description,
                banner_data=banner_data,
                banner_content_type=banner_content_type,
            )
            session.add(challenge)
            await session.flush()
            session.add(
                AdminAuditLog(
                    guild_id=guild_id,
                    actor_discord_id=created_by,
                    action="challenge_created",
                    target_type="challenge",
                    target_id=str(challenge.id),
                    details={"title": title, "location": location},
                )
            )
            return challenge


async def get_challenge_channel_id(guild_id: int) -> Optional[int]:
    async with session_scope() as session:
        config = await session.get(ChallengeChannelConfig, guild_id)
        return config.channel_id if config is not None else None


async def get_pending_challenges(*, limit: int = 20) -> list[Challenge]:
    async with session_scope() as session:
        results = await session.scalars(
            select(Challenge)
            .options(
                load_only(
                    Challenge.id,
                    Challenge.guild_id,
                    Challenge.created_by,
                    Challenge.title,
                    Challenge.location,
                    Challenge.description,
                    Challenge.banner_content_type,
                    Challenge.created_at,
                )
            )
            .where(Challenge.published_at.is_(None))
            .order_by(Challenge.created_at, Challenge.id)
            .limit(max(1, min(limit, 100)))
        )
        return list(results.all())


async def list_recent_challenges(guild_id: int, *, limit: int = 20) -> list[Challenge]:
    async with session_scope() as session:
        results = await session.scalars(
            select(Challenge)
            .options(
                load_only(
                    Challenge.id,
                    Challenge.guild_id,
                    Challenge.created_by,
                    Challenge.title,
                    Challenge.location,
                    Challenge.description,
                    Challenge.banner_content_type,
                    Challenge.discord_channel_id,
                    Challenge.discord_message_id,
                    Challenge.published_at,
                    Challenge.last_publish_error,
                    Challenge.created_at,
                )
            )
            .where(Challenge.guild_id == guild_id)
            .order_by(Challenge.created_at.desc(), Challenge.id.desc())
            .limit(max(1, min(limit, 100)))
        )
        return list(results.all())


async def get_challenge_banner(challenge_id: UUID) -> tuple[Optional[bytes], Optional[str]]:
    async with session_scope() as session:
        row = await session.execute(
            select(Challenge.banner_data, Challenge.banner_content_type).where(
                Challenge.id == challenge_id
            )
        )
        result = row.one_or_none()
        if result is None:
            return None, None
        data, content_type = result
        return data, content_type


async def mark_challenge_published(
    challenge_id: UUID,
    *,
    channel_id: int,
    message_id: int,
) -> bool:
    async with session_scope() as session:
        result = await session.execute(
            update(Challenge)
            .where(Challenge.id == challenge_id, Challenge.published_at.is_(None))
            .values(
                discord_channel_id=channel_id,
                discord_message_id=message_id,
                published_at=func.now(),
                last_publish_error=None,
            )
        )
        await session.commit()
        return result.rowcount == 1


async def mark_challenge_publish_failed(challenge_id: UUID, error: str) -> None:
    async with session_scope() as session:
        await session.execute(
            update(Challenge)
            .where(Challenge.id == challenge_id, Challenge.published_at.is_(None))
            .values(last_publish_error=error[:500])
        )
        await session.commit()
